"""D-017: a failed AI reading falls back to its rules reading at once, no click needed.

Synthetic documents only. The D-011 flow (``failed`` until a person picks Retry or Read
with rules) is covered with ``reading_state.RULES_FALLBACK`` off in
test_pd2f_waiting_for_reading.py; here it is on, as in the app.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from reconbench_app import reading_state
from reconbench_app.ai import ledger
from reconbench_app.db.metadata import metadata
from sqlalchemy.engine import Connection, Engine
from tests.integration.test_ai_vision import _prepare, engine, keys, make_world
from tests.integration.test_pd2c_pd2d_reading import _company_server, _upload
from tests.integration.test_pd2f_waiting_for_reading import _reading, _used_by_mapping
from tests.support.scan_images import scanned_invoice_pdf

__all__ = ["engine", "keys", "make_world"]

DOCUMENTS = metadata.tables["document"]
DIRTY = metadata.tables["dirty_scope"]


def _hook(monkeypatch: Any) -> list[tuple[UUID, UUID]]:
    calls: list[tuple[UUID, UUID]] = []

    def record(_connection: Connection, workspace_id: UUID, document_id: UUID) -> None:
        calls.append((workspace_id, document_id))

    monkeypatch.setattr(reading_state, "_fallback_hook", record)
    return calls


def _record_queue(world: Any, monkeypatch: Any) -> list[str]:
    tasks: list[str] = []

    def enqueue(task_name: str, *, file_id: UUID, connection: Connection) -> int:
        del file_id, connection
        tasks.append(task_name)
        return 1

    monkeypatch.setattr(world.queue, "enqueue", enqueue)
    return tasks


def test_pages_that_cannot_be_made_fall_back_to_rules_and_count(
    engine: Engine, make_world: Any, monkeypatch: Any
) -> None:
    from reconbench_app import ingestion as ingestion_module

    world = make_world()
    calls = _hook(monkeypatch)  # after the app registered the real hook
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="d017-pages.pdf")
    assert document_id not in _used_by_mapping(engine, world)  # waits while AI may read it
    monkeypatch.setattr(ingestion_module, "vision_pages_isolated", lambda *a, **k: None)

    assert _prepare(world) == ["failed"]  # the page job reports its own failure

    assert _reading(engine, document_id) == (reading_state.READY, None)
    assert document_id in _used_by_mapping(engine, world)
    assert calls == [(world.workspace_id, document_id)]


def test_a_stalled_reading_falls_back_to_rules(
    engine: Engine, make_world: Any, monkeypatch: Any
) -> None:
    world = make_world()
    calls = _hook(monkeypatch)  # after the app registered the real hook
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="d017-stall.pdf")
    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(updated_at=datetime.now(UTC) - timedelta(hours=3))
        )
    ledger.sweep_requests(engine, now=datetime.now(UTC), queue_timeout_seconds=3600)

    assert _reading(engine, document_id) == (reading_state.READY, None)
    assert calls == [(world.workspace_id, document_id)]


def test_the_sweep_lets_a_reading_that_failed_earlier_fall_back(
    engine: Engine, make_world: Any, monkeypatch: Any
) -> None:
    world = make_world()
    calls = _hook(monkeypatch)  # after the app registered the real hook
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="d017-old.pdf")
    with engine.begin() as connection:  # failed under D-011, before this rule
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(reading_state="failed", reading_failure_code="AI_READING_STALLED")
        )
        assert reading_state.fall_back_failed(connection) >= 1

    assert _reading(engine, document_id) == (reading_state.READY, None)
    assert (world.workspace_id, document_id) in calls


def test_the_follow_up_queues_what_read_with_rules_queued(
    engine: Engine, make_world: Any, monkeypatch: Any
) -> None:
    world = make_world()
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="d017-follow.pdf")
    with engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == document_id)
            .values(reading_state="ready", reading_failure_code=None)
        )
    tasks = _record_queue(world, monkeypatch)

    assert world.service.follow_up_rules_fallback(world.workspace_id, document_id) is True

    assert tasks == ["resolve_vendors"]  # vendor resolution, which queues mapping
    with engine.connect() as connection:
        dirty = connection.execute(
            sa.select(DIRTY.c.reason).where(
                DIRTY.c.workspace_id == world.workspace_id,
                DIRTY.c.scope_kind == "invoice",
                DIRTY.c.scope_id == document_id,
                DIRTY.c.processed_at.is_(None),
            )
        ).scalar_one()
    assert "D-017" in dirty


def test_the_follow_up_does_nothing_for_a_document_still_waiting(
    engine: Engine, make_world: Any, monkeypatch: Any
) -> None:
    world = make_world()
    _company_server(engine, world, capable=True, scanned="ai")
    [document_id] = _upload(world, scanned_invoice_pdf(), name="d017-wait.pdf")
    tasks = _record_queue(world, monkeypatch)

    assert world.service.follow_up_rules_fallback(world.workspace_id, document_id) is False
    assert tasks == []
