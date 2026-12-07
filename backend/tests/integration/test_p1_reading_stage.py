"""The reading stage the API sends, on a disposable PostgreSQL 16 database.

A scanned invoice whose AI reading is queued or running must never look finished: its
file keeps status ``parsed`` (the rules read it) but its ``stage`` says the reading is
still to come. Synthetic documents only; the company server is an in-process mock.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import httpx
import pytest
from reconbench_app import reading_state
from reconbench_app.ai import consensus as consensus_app
from reconbench_app.ai.consensus import ConsensusService, enqueue_consensus_run
from sqlalchemy.engine import Connection, Engine
from tests.integration.test_ai_vision import (
    World,
    _prepare,
    engine,
    forget_ai_values,
    keys,
    make_world,
)
from tests.integration.test_pd2c_pd2d_reading import _company_server, _upload
from tests.integration.test_pd2f_waiting_for_reading import _answer, _failed_scan, _runner
from tests.support.scan_images import scanned_invoice_pdf
from tests.support.vision_fixtures import recorded_response, synthetic_invoice_pdf

__all__ = ["engine", "forget_ai_values", "keys", "make_world"]

FINAL = {"ready", "needs_review"}


@pytest.fixture(autouse=True)
def _d011_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    # These tests cover the D-011 flow (a failed reading waits for Retry or Read with
    # rules); since D-017 a failure falls back to rules at once unless this is off.
    monkeypatch.setattr(reading_state, "RULES_FALLBACK", False)


def _file(world: World, name: str) -> dict[str, Any]:
    response = world.client.get("/api/v1/files")
    assert response.status_code == 200, response.text
    [row] = [row for row in response.json() if row["display_name"] == name]
    return dict(row)


def _document_stage(world: World, document_id: UUID) -> tuple[str | None, str | None]:
    """The stage in the documents list and on the document page (they must agree)."""

    listed = world.client.get("/api/v1/documents").json()
    [row] = [row for row in listed if row["id"] == str(document_id)]
    details = world.client.get(f"/api/v1/documents/{document_id}").json()
    assert details["document"]["stage"] == row["stage"]
    assert details["document"]["stage_since"] == row["stage_since"]
    return row["stage"], row["stage_since"]


def test_a_scan_is_never_shown_finished_while_its_ai_reading_is_pending(
    engine: Engine,
    keys: Any,
    make_world: Any,
    monkeypatch: pytest.MonkeyPatch,
    forget_ai_values: Any,
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="scan-stage.pdf")
    _upload(world, synthetic_invoice_pdf(), name="digital-stage.pdf")

    # The rules read both files; only the digital one is finished.
    scan = _file(world, "scan-stage.pdf")
    assert (scan["status"], scan["stage"]) == ("parsed", "waiting_for_ai")
    assert scan["stage_since"] is not None
    digital = _file(world, "digital-stage.pdf")
    assert digital["status"] == "parsed" and digital["stage"] in FINAL
    assert digital["stage_since"] is None
    stage, since = _document_stage(world, document_id)
    assert stage == "waiting_for_ai" and since is not None

    # Queued for the provider: still waiting.
    assert _prepare(world) == ["queued"]
    [request_id] = world.ai_queue.request_ids
    assert _file(world, "scan-stage.pdf")["stage"] == "waiting_for_ai"

    run_ids: list[UUID] = []

    def enqueue(
        connection: Connection,
        workspace_id: UUID,
        version_id: UUID,
        ai_request_id: UUID,
        ai_call_id: UUID,
    ) -> bool:
        return enqueue_consensus_run(
            connection,
            workspace_id=workspace_id,
            document_version_id=version_id,
            ai_request_id=ai_request_id,
            ai_call_id=ai_call_id,
            defer_job=lambda _connection, _workspace_id, run_id: run_ids.append(run_id),
        )

    answer = _answer(json.dumps(recorded_response()))
    during_call: list[str | None] = []

    def server(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            # What a person's screen would show while the provider is answering.
            during_call.append(_file(world, "scan-stage.pdf")["stage"])
        return answer(request)

    result = _runner(engine, keys[0], server, consensus=enqueue).run(request_id)
    assert (result.state, result.apply_outcome) == ("succeeded", "applied"), result
    assert during_call and set(during_call) == {"reading_with_ai"}

    # The answer is in but its version is not current yet: still reading.
    stage, since = _document_stage(world, document_id)
    assert stage == "reading_with_ai" and since is not None

    monkeypatch.setattr(
        consensus_app,
        "reread_vision_crops_isolated",
        lambda _pages, needs, *, languages, round_no: {need.key.text(): "" for need in needs},
    )
    service = ConsensusService(
        engine,
        enqueue_followup=lambda _c, _w, _d, _f, _t: None,
        append_ai_version=world.service.append_ai_version,
    )
    [consensus_run_id] = run_ids
    assert service._process(world.workspace_id, consensus_run_id) == "succeeded"

    # The AI version is current: a final stage, and a value read by AI needs a person.
    scan = _file(world, "scan-stage.pdf")
    assert (scan["stage"], scan["stage_since"]) == ("needs_review", None)
    assert _document_stage(world, document_id) == ("needs_review", None)


def test_a_failed_reading_shows_ai_failed(engine: Engine, keys: Any, make_world: Any) -> None:
    world = make_world()
    document_id = _failed_scan(engine, keys, world)
    scan = _file(world, "scan-wait.pdf")
    assert (scan["status"], scan["stage"]) == ("parsed", "ai_failed")
    assert _document_stage(world, document_id)[0] == "ai_failed"


def test_with_the_switch_on_rules_a_scan_is_final_at_once(engine: Engine, make_world: Any) -> None:
    world = make_world()
    _company_server(engine, world, capable=True, scanned="rules")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="scan-rules-stage.pdf")
    assert _file(world, "scan-rules-stage.pdf")["stage"] in FINAL
    assert _document_stage(world, document_id)[0] in FINAL
