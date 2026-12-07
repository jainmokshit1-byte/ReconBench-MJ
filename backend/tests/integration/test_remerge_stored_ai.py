"""scripts/remerge_stored_ai.py on a disposable PostgreSQL 16 database.

A scanned invoice is read once through the stub provider (one request). The script then
re-merges it from the stored answer: dry run writes nothing, apply makes a new AI version
with no further provider request, and it refuses documents it must not touch. Synthetic
documents only; the crop reader is in-process.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

import pytest
import sqlalchemy as sa
from reconbench_app.ai import consensus as consensus_app
from reconbench_app.ai.consensus import ConsensusService, enqueue_consensus_run
from reconbench_app.db.metadata import metadata
from scripts import remerge_stored_ai as script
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
EVIDENCE = metadata.tables["field_evidence"]
REQUESTS = metadata.tables["ai_request"]
CACHE = metadata.tables["ai_cache"]
RUNS = metadata.tables["consensus_run"]
DECISIONS = metadata.tables["consensus_decision"]
AUDIT = metadata.tables["audit_log"]
PAGES = metadata.tables["document_page_image"]


@pytest.fixture(autouse=True)
def _crops_read_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def reread(_pages: Any, needs: Any, *, languages: Any, round_no: int) -> dict[str, str]:
        del languages, round_no
        return {need.key.text(): "" for need in needs}

    monkeypatch.setattr(consensus_app, "reread_vision_crops_isolated", reread)


def _read_once(engine: Engine, keys: Any, world: World) -> UUID:
    """Upload a scan, let the stub provider answer (one request), make the AI version."""

    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="scan-remerge.pdf")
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
    [run_id] = run_ids
    service = ConsensusService(
        engine,
        enqueue_followup=lambda _c, _w, _d, _f, _t: None,
        append_ai_version=world.service.append_ai_version,
    )
    assert service._process(world.workspace_id, run_id) == "succeeded"
    return document_id


def _state(engine: Engine, world: World, document_id: UUID) -> dict[str, Any]:
    """What a dry run must leave alone."""

    with engine.connect() as connection:
        document = (
            connection.execute(sa.select(DOCUMENTS).where(DOCUMENTS.c.id == document_id))
            .mappings()
            .one()
        )

        def count(table: sa.Table) -> int:
            return int(
                connection.scalar(
                    sa.select(sa.func.count())
                    .select_from(table)
                    .where(table.c.workspace_id == world.workspace_id)
                )
                or 0
            )

        return {
            "current": document["current_version_id"],
            "reading_state": document["reading_state"],
            "version": document["version"],
            "versions": count(VERSIONS),
            "evidence": count(EVIDENCE),
            "requests": count(REQUESTS),
            "decisions": count(DECISIONS),
            "audit": count(AUDIT),
            "runs": [
                (row.status, row.result_version_id)
                for row in connection.execute(
                    sa.select(RUNS.c.status, RUNS.c.result_version_id).where(
                        RUNS.c.workspace_id == world.workspace_id
                    )
                )
            ],
            "page_bytes": int(
                connection.scalar(
                    sa.select(sa.func.count())
                    .select_from(PAGES)
                    .where(PAGES.c.image.is_not(None), PAGES.c.workspace_id == world.workspace_id)
                )
                or 0
            ),
        }


def _run(
    engine: Engine, world: World, document_id: UUID, *, apply: bool
) -> tuple[dict[str, Any], list[str]]:
    followups: list[str] = []
    summary = script.remerge(
        engine,
        workspace_id=world.workspace_id,
        document_id=document_id,
        ingestion=world.service,
        enqueue_followup=lambda _c, _w, _d, _f, doc_type: followups.append(doc_type),
        apply=apply,
    )
    return summary, followups


def test_dry_run_writes_nothing(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    before = _state(engine, world, document_id)

    summary, followups = _run(engine, world, document_id, apply=False)

    assert "refused" not in summary, summary
    assert summary["applied"] is False
    assert summary["provider_calls"] == 0
    assert summary["version_seq_after"] == summary["version_seq_before"] + 1
    assert followups == ["invoice"]  # it ran the follow-up path, inside the rolled-back tx
    assert _state(engine, world, document_id) == before


def test_apply_makes_a_new_ai_version_from_the_stored_answer_with_no_provider_call(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    before = _state(engine, world, document_id)
    assert before["requests"] == 1

    summary, followups = _run(engine, world, document_id, apply=True)

    assert "refused" not in summary, summary
    assert summary["applied"] is True and summary["provider_calls"] == 0
    after = _state(engine, world, document_id)
    assert after["requests"] == before["requests"]  # no new provider request
    assert after["current"] != before["current"]
    assert after["reading_state"] == "ready"
    assert after["versions"] == before["versions"] + 1
    assert followups == ["invoice"]
    with engine.connect() as connection:
        new = (
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == after["current"]))
            .mappings()
            .one()
        )
        old = (
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == before["current"]))
            .mappings()
            .one()
        )
        run = connection.execute(
            sa.select(RUNS.c.status, RUNS.c.result_version_id).where(
                RUNS.c.workspace_id == world.workspace_id
            )
        ).one()
        decisions = connection.scalar(
            sa.select(sa.func.count())
            .select_from(DECISIONS)
            .where(DECISIONS.c.workspace_id == world.workspace_id)
        )
        audit = (
            connection.execute(
                sa.select(AUDIT.c.action, AUDIT.c.before_state, AUDIT.c.after_state).where(
                    AUDIT.c.target_id == document_id,
                    AUDIT.c.action == script.AUDIT_ACTION,
                )
            )
            .mappings()
            .all()
        )
    assert new["extraction_method"] == "ai_first" and new["created_by"] is None
    # Same rules version underneath, as a fresh reading makes it; the old AI version stays.
    assert new["derived_from_version_id"] == old["derived_from_version_id"]
    assert new["seq"] == old["seq"] + 1
    assert (run.status, run.result_version_id) == ("succeeded", new["id"])
    assert decisions and decisions > 0
    assert len(audit) == 1 and audit[0]["after_state"]["provider_calls"] == 0
    # Running it again works the same way (it derives from the rules version).
    again, _ = _run(engine, world, document_id, apply=False)
    assert "refused" not in again, again


def test_refuses_without_a_stored_answer(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    with engine.begin() as connection:
        connection.execute(sa.delete(CACHE))  # as a purge does
    before = _state(engine, world, document_id)

    summary, _ = _run(engine, world, document_id, apply=True)

    assert summary["refused"] is True and "stored answer" in summary["reason"]
    assert _state(engine, world, document_id) == before


def test_refuses_a_withdrawn_document(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(withdrawn_at=sa.func.now(), current_version_id=None)
        )
    before = _state(engine, world, document_id)

    summary, _ = _run(engine, world, document_id, apply=True)

    assert summary["refused"] is True and "withdrawn" in summary["reason"]
    assert _state(engine, world, document_id) == before


@pytest.mark.parametrize("state", ["waiting", "failed"])
def test_refuses_a_document_that_is_not_ready(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any, state: str
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(
                reading_state=state,
                reading_failure_code="synthetic" if state == "failed" else None,
            )
        )
    summary, _ = _run(engine, world, document_id, apply=True)
    assert summary["refused"] is True and "not ready" in summary["reason"]


def test_refuses_person_edits_because_no_carry_over_path_exists(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    with engine.begin() as connection:
        current = connection.scalar(
            sa.select(DOCUMENTS.c.current_version_id).where(DOCUMENTS.c.id == document_id)
        )
        row = (
            connection.execute(
                sa.select(EVIDENCE).where(
                    EVIDENCE.c.document_version_id == current, EVIDENCE.c.field_name == "doc_no"
                )
            )
            .mappings()
            .first()
        )
        assert row is not None
        marked = dict(row)
        marked.update(
            id=uuid4(),
            verification="user",
            verified_by=str(world.user_id),
        )
        marked.pop("created_at")
        connection.execute(sa.insert(EVIDENCE).values(**marked))
    before = _state(engine, world, document_id)

    summary, followups = _run(engine, world, document_id, apply=True)

    assert summary["refused"] is True and "person edits" in summary["reason"]
    assert followups == []
    assert _state(engine, world, document_id) == before


def test_refuses_a_person_made_current_version(
    engine: Engine, keys: Any, make_world: Any, forget_ai_values: Any
) -> None:
    world = make_world()
    forget_ai_values(world.workspace_id)
    document_id = _read_once(engine, keys, world)
    with engine.begin() as connection:
        current = connection.scalar(
            sa.select(DOCUMENTS.c.current_version_id).where(DOCUMENTS.c.id == document_id)
        )
        row = dict(
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == current)).mappings().one()
        )
        new_version = uuid4()
        row.update(
            id=new_version,
            seq=row["seq"] + 1,
            created_by=world.user_id,
            derived_from_version_id=current,
            content_hash="f" * 64,
        )
        row.pop("created_at")
        connection.execute(sa.insert(VERSIONS).values(**row))
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(current_version_id=new_version)
        )
    summary, _ = _run(engine, world, document_id, apply=True)
    assert summary["refused"] is True and "not a system-made AI version" in summary["reason"]
