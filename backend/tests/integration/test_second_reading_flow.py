"""Second reading (D-013) end to end on a disposable PostgreSQL 16 database.

When the AI version of a scanned invoice is made, the anchor values only the AI read
are read once more by OCR in their printed area, and the outcome is stored on the AI
version. Synthetic documents; the company server and the crop reader are in-process.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from reconbench_app.ai import consensus as consensus_app
from reconbench_app.ai.consensus import ConsensusService, enqueue_consensus_run
from reconbench_app.db.metadata import metadata
from reconbench_core.extraction.merge import (
    CROSS_CHECK_KEY,
    SECOND_READING_FIELDS,
    SECOND_READING_KEY,
)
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
from tests.integration.test_pd2f_waiting_for_reading import _answer, _runner
from tests.support.scan_images import scanned_invoice_pdf
from tests.support.vision_fixtures import recorded_response

__all__ = ["engine", "forget_ai_values", "keys", "make_world"]

DOCUMENTS = metadata.tables["document"]
VERSIONS = metadata.tables["document_version"]


def _read_with_ai(
    engine: Engine,
    keys: Any,
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    crop_text: Any,
) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """Upload a scan, let the stub provider answer, and return the AI version's
    cross-checks and the values each crop re-read was asked for."""

    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="scan-second.pdf")
    assert _prepare(world) == ["queued"]
    [request_id] = world.ai_queue.request_ids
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

    runner = _runner(engine, keys[0], _answer(json.dumps(recorded_response())), consensus=enqueue)
    assert runner.run(request_id).state == "succeeded"
    load_rules_reading = consensus_app.document_from_rows

    def ocr_missed_two_values(*rows: Any) -> Any:
        # The rules (OCR) reading missed the invoice number and the grand total.
        document = load_rules_reading(*rows)
        header = document.header.model_copy(update={"doc_no": None, "grand_total": None})
        return document.model_copy(update={"header": header})

    monkeypatch.setattr(consensus_app, "document_from_rows", ocr_missed_two_values)
    asked: list[list[str]] = []

    def reread(_pages: Any, needs: Any, *, languages: Any, round_no: int) -> dict[str, str]:
        del languages, round_no
        asked.append([need.key.text() for need in needs])
        return {need.key.text(): crop_text(need) for need in needs}

    monkeypatch.setattr(consensus_app, "reread_vision_crops_isolated", reread)
    service = ConsensusService(
        engine,
        enqueue_followup=lambda _c, _w, _d, _f, _t: None,
        append_ai_version=world.service.append_ai_version,
    )
    [run_id] = run_ids
    assert service._process(world.workspace_id, run_id) == "succeeded"
    with engine.connect() as connection:
        extras = connection.scalar(
            sa.select(VERSIONS.c.extras)
            .select_from(DOCUMENTS.join(VERSIONS, VERSIONS.c.id == DOCUMENTS.c.current_version_id))
            .where(DOCUMENTS.c.id == document_id)
        )
    return list(extras["header"][CROSS_CHECK_KEY]), asked


def _as_printed(need: Any) -> str:
    value = need.value
    if isinstance(value, tuple):
        return " ".join(str(item) for item in value)
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _anchors_only_the_ai_read(crosses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    wanted = {f"header:{name}" for name in SECOND_READING_FIELDS}
    return [item for item in crosses if item["field"] in wanted and item["outcome"] == "ai_only"]


def test_an_anchor_only_the_ai_read_is_read_again_and_the_outcome_is_stored(
    engine: Engine,
    keys: Any,
    make_world: Any,
    monkeypatch: pytest.MonkeyPatch,
    forget_ai_values: Any,
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    crosses, asked = _read_with_ai(engine, keys, world, monkeypatch, _as_printed)

    ai_only = _anchors_only_the_ai_read(crosses)
    recorded = [item for item in crosses if SECOND_READING_KEY in item]
    # Only anchors the OCR did not read get a second reading, and each one that was
    # asked for has its outcome on the stored AI version.
    assert {item["field"] for item in recorded} == {"header:doc_no", "header:grand_total"}
    assert {item["field"] for item in recorded} <= {item["field"] for item in ai_only}
    assert asked and set(asked[0]) == {item["field"] for item in recorded}
    assert {item[SECOND_READING_KEY] for item in recorded} == {"agree"}


def test_a_re_read_that_finds_nothing_is_stored_as_such(
    engine: Engine,
    keys: Any,
    make_world: Any,
    monkeypatch: pytest.MonkeyPatch,
    forget_ai_values: Any,
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    crosses, _asked = _read_with_ai(engine, keys, world, monkeypatch, lambda _need: "")

    recorded = [item for item in crosses if SECOND_READING_KEY in item]
    assert recorded
    assert {item[SECOND_READING_KEY] for item in recorded} == {"empty"}
