"""b21 / D129 verification: deleting any document, linked to others, on a reconciled workspace.

Synthetic CSV documents only. Runs on a disposable PostgreSQL copy (``scratch_engine``).
"""

from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from reconbench_app import purge
from reconbench_app.authorization import ActorContext
from reconbench_app.db.ids import new_id
from reconbench_app.db.metadata import metadata
from reconbench_app.ingestion import IngestionService
from reconbench_app.ledger_service import LedgerRebuildService
from reconbench_app.mapping_service import MappingService
from reconbench_app.reconciliation_service import ReconciliationService
from reconbench_app.storage import LocalObjectStore
from reconbench_app.vendor_resolution import VendorResolutionService
from sqlalchemy.engine import Engine
from tests.integration.test_pd_ledger_scopes import _full_recompute_state, _stored_state
from tests.integration.test_phase4_task_411_413 import (
    _business_results,
    _create_queued_run,
    _grn_csv,
    _invoice_csv_rows,
    _po_csv,
    _Queue,
    _seed_workspace,
    scratch_engine,
)
from tests.integration.test_purge_file import (
    _audit_chain_holds,
    _documents_of,
    _ids_of,
    _leftovers,
    _snapshot,
    _upload,
)

__all__ = ["scratch_engine"]

SOURCE = metadata.tables["source_file"]
VERSION = metadata.tables["document_version"]
PO_NO = "PO-VER-1"
FILES: dict[str, tuple[str, bytes]] = {
    "po": ("po", _po_csv(PO_NO, date(2026, 10, 1))),
    "grn1": ("grn", _grn_csv("GRN-VER-1", date(2026, 10, 10), PO_NO)),
    "grn2": ("grn", _grn_csv("GRN-VER-2", date(2026, 10, 12), PO_NO)),
    "inv1": (
        "invoice",
        _invoice_csv_rows(invoice_no="INV-VER-1", invoice_date=date(2026, 10, 15), po_no=PO_NO),
    ),
    "inv2": (
        "invoice",
        _invoice_csv_rows(invoice_no="INV-VER-2", invoice_date=date(2026, 10, 16), po_no=PO_NO),
    ),
}
_ORDER = ("po", "grn1", "grn2", "inv1", "inv2")


class _PurgeQueue(_Queue):
    """The fake queue plus the object-delete retry job."""

    def __init__(self) -> None:
        super().__init__()
        self.retried: list[str] = []
        self.drains = 0

    def enqueue_pending_recomputes(self, *, workspace_id: UUID, connection: sa.Connection) -> int:
        self.drains += 1
        return super().enqueue_pending_recomputes(workspace_id=workspace_id, connection=connection)

    def enqueue_purge_objects(self, *, object_keys: list[str], connection: sa.Connection) -> int:
        assert connection.in_transaction()
        self.retried += object_keys
        return len(self.retried)


def _build(
    engine: Engine,
    tmp_path: Path,
    label: str,
    include: tuple[str, ...] = _ORDER,
    *,
    store: LocalObjectStore | None = None,
    queue: _PurgeQueue | None = None,
) -> tuple[ActorContext, IngestionService, UUID, dict[str, UUID]]:
    workspace_id, actor = _seed_workspace(engine, label)
    ingestion = IngestionService(
        engine, store or LocalObjectStore(tmp_path / label), queue or _PurgeQueue()
    )
    batch_id = UUID(str(ingestion.create_batch(actor, label=label)["id"]))
    files: dict[str, UUID] = {}
    for index, name in enumerate(_ORDER):
        if name in include:
            kind, content = FILES[name]
            files[name] = _upload(ingestion, actor, batch_id, kind, content, 100 + index * 10)
    del workspace_id
    return actor, ingestion, batch_id, files


def _reconcile(engine: Engine, actor: ActorContext) -> dict[str, tuple[Any, ...]]:
    """Map, rebuild ledgers and run one reconciliation; the business result per invoice."""

    VendorResolutionService(engine).resolve_workspace(actor.workspace_id)
    MappingService(engine).resolve_workspace(actor.workspace_id)
    ledger = LedgerRebuildService(engine)
    while ledger.drain_dirty_scopes(actor.workspace_id, sweep=True)["processed"]:
        pass
    run_id = _create_queued_run(engine, actor.workspace_id, actor.actor_id)
    ReconciliationService(engine, process_workers=1).evaluate_run(run_id)
    return _business_results(engine, actor.workspace_id, run_id)


def _drain(engine: Engine, actor: ActorContext) -> None:
    """What the drain job queued by a delete does; on live it runs before any later mapping job."""

    ledger = LedgerRebuildService(engine)
    while ledger.drain_dirty_scopes(actor.workspace_id, sweep=True)["processed"]:
        pass


def _delete(
    ingestion: IngestionService, engine: Engine, actor: ActorContext, file_id: UUID, kind: str
) -> None:
    queue = ingestion.queue
    drains = queue.drains  # type: ignore[attr-defined]
    ingestion.remove_file(actor, file_id, confirm_dependents=True)
    if kind != "po":  # a PO's own ledger is deleted with it; the others must be rebuilt
        assert queue.drains == drains + 1, "no ledger drain was queued"  # type: ignore[attr-defined]
    _drain(engine, actor)


def _jsonb_leftovers(engine: Engine, ids: set[UUID]) -> dict[str, int]:
    """Every jsonb column (but the audit log) that still mentions one of ``ids`` as text."""

    pattern = "(" + "|".join(sorted(str(item) for item in ids)) + ")"
    found: dict[str, int] = {}
    with engine.connect() as connection:
        columns = connection.execute(
            sa.text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND data_type = 'jsonb' "
                "AND table_name NOT LIKE 'procrastinate%' AND table_name <> 'audit_log'"
            )
        ).all()
        for table, column in columns:
            count = connection.scalar(
                sa.text(f'SELECT count(*) FROM "{table}" WHERE "{column}"::text ~ :p'),
                {"p": pattern},
            )
            if count:
                found[f"{table}.{column}"] = int(count)
    return found


def _count(engine: Engine, table: str, workspace_id: UUID) -> int:
    with engine.connect() as connection:
        return int(
            connection.scalar(
                sa.text(f'SELECT count(*) FROM "{table}" WHERE workspace_id = :ws'),
                {"ws": workspace_id},
            )
            or 0
        )


@pytest.mark.parametrize("gone", ["inv1", "grn1", "po"])
def test_after_a_delete_reconciliation_equals_never_having_had_the_document(
    scratch_engine: Engine, tmp_path: Path, gone: str
) -> None:
    """Delete one document of a reconciled PO + 2 GRN + 2 invoices; compare with a clean build."""

    engine = scratch_engine
    actor, ingestion, _batch, files = _build(engine, tmp_path, f"verify-{gone}")
    before = _reconcile(engine, actor)
    assert set(before) == {"INV-VER-1", "INV-VER-2"}
    old_ids = _ids_of(engine, files[gone])
    others = set().union(*(_documents_of(engine, f) for name, f in files.items() if name != gone))
    untouched = _snapshot(engine, others)

    _delete(ingestion, engine, actor, files[gone], FILES[gone][0])

    assert set(_leftovers(engine, old_ids)) == {"audit_log.target_id"}
    # Run manifests keep ids only (replayability); no case, check or evidence may name them.
    assert set(_jsonb_leftovers(engine, old_ids)) <= {"run_manifest.items"}
    assert _snapshot(engine, others) == untouched  # the other documents are byte-identical
    assert _audit_chain_holds(engine, actor.workspace_id)
    after = _reconcile(engine, actor)
    ledger = LedgerRebuildService(engine)
    while ledger.drain_dirty_scopes(actor.workspace_id, sweep=True)["processed"]:
        pass
    assert _stored_state(engine, actor.workspace_id) == _full_recompute_state(
        engine, actor.workspace_id
    )

    clean_actor, _i, _b, _f = _build(
        engine, tmp_path, f"clean-{gone}", tuple(n for n in _ORDER if n != gone)
    )
    clean = _reconcile(engine, clean_actor)
    assert after == clean, f"deleting {gone} did not equal never having had it"
    # Hard zero: nothing is Matched on the strength of a document that no longer exists.
    if gone == "po":
        assert all(row[0] != "matched" for row in after.values()), after


@pytest.mark.parametrize("name", ["inv1", "grn1", "po"])
def test_the_same_bytes_uploaded_again_give_new_rows_and_the_same_results_as_a_late_upload(
    scratch_engine: Engine, tmp_path: Path, name: str
) -> None:
    engine = scratch_engine
    actor, ingestion, batch_id, files = _build(engine, tmp_path, f"again-{name}")
    _reconcile(engine, actor)
    [old_document] = _documents_of(engine, files[name])
    _delete(ingestion, engine, actor, files[name], FILES[name][0])

    kind, content = FILES[name]
    index = _ORDER.index(name)
    new_file = _upload(ingestion, actor, batch_id, kind, content, 400 + index * 10)

    assert new_file != files[name]
    [new_document] = _documents_of(engine, new_file)
    assert new_document != old_document
    with engine.connect() as connection:
        seqs = list(
            connection.scalars(
                sa.select(VERSION.c.seq).where(VERSION.c.document_id == new_document)
            )
        )
    assert seqs == [1]
    after = _reconcile(engine, actor)

    # Control: the same sequence with no delete (build without it, reconcile, upload it late).
    # A late GRN on a reconciled PO is "link inferred" by the engine itself, so a delete and
    # re-upload must give exactly what that late upload gives, no more and no less.
    control_actor, control_ingestion, control_batch, _ = _build(
        engine, tmp_path, f"control-{name}", tuple(n for n in _ORDER if n != name)
    )
    _reconcile(engine, control_actor)
    _upload(control_ingestion, control_actor, control_batch, kind, content, 400 + index * 10)
    assert after == _reconcile(engine, control_actor)


def test_no_extracted_value_of_a_deleted_workspace_survives_except_vendor_master(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    """Search every text, jsonb and bytea column for the numbers and descriptions we uploaded."""

    engine = scratch_engine
    actor, ingestion, _batch, files = _build(engine, tmp_path, "grep-all")
    _reconcile(engine, actor)
    for name in _ORDER:
        ingestion.remove_file(actor, files[name], confirm_dependents=True)
    markers = ["INV-VER-1", "INV-VER-2", "GRN-VER-1", "GRN-VER-2", PO_NO, "Precision Widget"]
    hits: dict[str, int] = {}
    with engine.connect() as connection:
        columns = connection.execute(
            sa.text(
                "SELECT c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
                "JOIN information_schema.tables t ON t.table_name = c.table_name "
                "AND t.table_schema = c.table_schema AND t.table_type = 'BASE TABLE' "
                "WHERE c.table_schema = 'public' AND c.table_name NOT LIKE 'procrastinate%' "
                "AND c.data_type IN ('text', 'character varying', 'jsonb', 'bytea', 'ARRAY')"
            )
        ).all()
        for table, column, data_type in columns:
            if not _has_workspace(connection, table):
                continue
            text = (
                f"convert_from(\"{column}\", 'UTF8')"
                if data_type == "bytea"
                else f'"{column}"::text'
            )
            for marker in markers:
                count = connection.scalar(
                    sa.text(
                        f'SELECT count(*) FROM "{table}" WHERE workspace_id = :ws '
                        f"AND {text} LIKE :p"
                    ),
                    {"ws": actor.workspace_id, "p": f"%{marker}%"},
                )
                if count:
                    hits[f"{table}.{column}"] = hits.get(f"{table}.{column}", 0) + int(count)
    assert hits == {}, f"extracted values still in the database: {hits}"


def _has_workspace(connection: sa.Connection, table: str) -> bool:
    return bool(
        connection.scalar(
            sa.text(
                "SELECT count(*) FROM information_schema.columns WHERE table_name = :t "
                "AND column_name = 'workspace_id'"
            ),
            {"t": table},
        )
    )


def test_a_failure_anywhere_in_the_delete_rolls_everything_back_and_keeps_the_stored_file(
    scratch_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine = scratch_engine
    actor, ingestion, _batch, files = _build(engine, tmp_path, "rollback")
    _reconcile(engine, actor)
    tables = (*purge.PURGE_TABLES, "audit_log", "recon_run", "run_manifest")
    before = {table: _count(engine, table, actor.workspace_id) for table in tables}
    keys = {name: f"{actor.workspace_id}/files/{file_id}" for name, file_id in files.items()}
    original = purge.execute_plan

    def delete_then_fail(connection: sa.Connection, plan: purge.PurgePlan) -> dict[str, int]:
        original(connection, plan)  # every row is gone inside the transaction ...
        raise RuntimeError("synthetic failure after the deletes")  # ... and then it fails

    monkeypatch.setattr(purge, "execute_plan", delete_then_fail)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        ingestion.remove_file(actor, files["po"], confirm_dependents=True)
    monkeypatch.undo()

    assert {table: _count(engine, table, actor.workspace_id) for table in tables} == before
    with engine.connect() as connection:  # not even the withdraw survived
        assert (
            connection.scalar(sa.select(SOURCE.c.status).where(SOURCE.c.id == files["po"]))
            != "removed"
        )
    assert (
        tmp_path / "rollback" / keys["po"]
    ).exists()  # the stored file is only deleted after commit
    assert _audit_chain_holds(engine, actor.workspace_id)

    ingestion.remove_file(actor, files["po"], confirm_dependents=True)  # and it works afterwards
    assert not (tmp_path / "rollback" / keys["po"]).exists()


class _FlakyStore(LocalObjectStore):
    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.failing = True
        self.attempts: list[str] = []

    def delete(self, key: str) -> None:
        self.attempts.append(key)
        if self.failing:
            raise OSError("synthetic object store outage")
        super().delete(key)


def test_a_failed_object_delete_is_retried_and_queued_after_the_rows_are_gone(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    engine = scratch_engine
    store = _FlakyStore(tmp_path / "flaky")
    queue = _PurgeQueue()
    actor, ingestion, _batch, files = _build(
        engine, tmp_path, "flaky", ("po", "inv1"), store=store, queue=queue
    )
    key = f"{actor.workspace_id}/files/{files['inv1']}"
    ingestion.remove_file(actor, files["inv1"])

    assert _documents_of(engine, files["inv1"]) == set()  # the rows are gone ...
    assert store.attempts == [key] * 3  # ... the store was tried three times ...
    assert queue.retried == [key]  # ... and the retry job holds the key
    assert (tmp_path / "flaky" / key).exists()

    store.failing = False
    assert purge.delete_objects(store.delete, queue.retried) == []  # the job's second chance
    assert not (tmp_path / "flaky" / key).exists()


def test_a_removed_copy_from_before_b21_is_purged_without_touching_the_new_upload(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    """Legacy row: status removed, bytes under the old sha256 key. Re-upload purges, stores anew."""

    engine = scratch_engine
    actor, ingestion, batch_id, files = _build(engine, tmp_path, "legacy", ("po", "grn1"))
    kind, content = FILES["grn1"]
    [old_document] = _documents_of(engine, files["grn1"])
    sha = SOURCE.c.sha256
    with engine.begin() as connection:
        digest = connection.scalar(sa.select(sha).where(SOURCE.c.id == files["grn1"]))
        legacy_key = f"{actor.workspace_id}/sha256/{digest}"
        new_style = tmp_path / "legacy" / f"{actor.workspace_id}/files/{files['grn1']}"
        legacy_path = tmp_path / "legacy" / legacy_key
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(new_style, legacy_path)  # how the old code stored it
        connection.execute(
            sa.update(SOURCE)
            .where(SOURCE.c.id == files["grn1"])
            .values(status="removed", removed_at=sa.func.now(), object_key=legacy_key)
        )
        connection.execute(
            sa.text(
                "UPDATE document SET withdrawn_at = now(), current_version_id = NULL WHERE id = :d"
            ),
            {"d": old_document},
        )

    again = _upload(ingestion, actor, batch_id, kind, content, 500)

    assert again != files["grn1"]
    assert not legacy_path.exists()  # the old bytes are deleted
    assert (tmp_path / "legacy" / f"{actor.workspace_id}/files/{again}").exists()
    with engine.connect() as connection:
        assert connection.scalar(sa.select(SOURCE.c.id).where(SOURCE.c.id == files["grn1"])) is None
    assert old_document not in _documents_of(engine, again)


def _run_task(engine: Engine, name: str, *args: str) -> None:
    """Run a registered worker task the way the worker would, with the real engine."""

    from types import SimpleNamespace

    from reconbench_app.jobs import register_ingestion_tasks
    from reconbench_app.settings import Settings

    settings = Settings(
        database_url="postgresql+psycopg://postgres:unused@127.0.0.1:5432/unused",
        s3_bucket="unused",
        s3_endpoint_url="http://127.0.0.1:9000",
        s3_region="us-east-1",
        s3_api_access_key="fake-key",  # type: ignore[call-arg]
        s3_api_secret_key="fake-secret",  # type: ignore[call-arg]
        public_base_url="http://localhost:5173",
    )
    _app, queue = register_ingestion_tasks(settings, engine, s3_client=None)
    queue.tasks[name].func(SimpleNamespace(job=SimpleNamespace(id=1, attempts=1)), *args)


def test_jobs_queued_for_deleted_rows_finish_without_error(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    engine = scratch_engine
    actor, ingestion, _batch, files = _build(engine, tmp_path, "stale-jobs")
    _reconcile(engine, actor)
    [po_document] = _documents_of(engine, files["po"])
    with engine.connect() as connection:
        version = connection.scalar(
            sa.select(VERSION.c.id).where(VERSION.c.document_id == po_document)
        )
    ingestion.remove_file(actor, files["po"], confirm_dependents=True)

    ingestion.parse_file(files["po"], job_id=900)
    ingestion.ingest_file(files["po"], job_id=901)
    assert ingestion.prepare_vision_pages(actor.workspace_id, version) is not None
    _run_task(engine, "recompute_po", str(actor.workspace_id), str(po_document))
    VendorResolutionService(engine).resolve_workspace(actor.workspace_id)
    MappingService(engine).resolve_workspace(actor.workspace_id)


def test_deleting_an_export_also_forgets_its_idempotency_record_and_the_workbook(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    engine = scratch_engine
    actor, ingestion, _batch, files = _build(engine, tmp_path, "exports", ("po", "grn1", "inv1"))
    _reconcile(engine, actor)
    export_id = new_id()
    key = f"{actor.workspace_id}/exports/{export_id}.xlsx"
    store_path = tmp_path / "exports" / key
    store_path.parent.mkdir(parents=True, exist_ok=True)
    store_path.write_bytes(b"synthetic workbook")
    with engine.begin() as connection:
        run_id = connection.scalar(
            sa.text("SELECT run_id FROM recon_case WHERE workspace_id = :ws LIMIT 1"),
            {"ws": actor.workspace_id},
        )
        connection.execute(
            sa.text(
                "INSERT INTO export_file (id, workspace_id, run_id, filter, filter_hash, scope, "
                "as_of, requested_by, status, object_key, expires_at) VALUES (:id, :ws, :run, "
                "'{}'::jsonb, '"
                + "a" * 64
                + "', 'all', now(), :user, 'ready', :key, now() + interval '1 day')"
            ),
            {
                "id": export_id,
                "ws": actor.workspace_id,
                "run": run_id,
                "user": actor.actor_id,
                "key": key,
            },
        )
        connection.execute(
            sa.text(
                "INSERT INTO idempotency_key (id, workspace_id, user_id, idem_key, endpoint, "
                "request_hash, resource_type, resource_id, response_status, expires_at) VALUES "
                "(:id, :ws, :user, 'k1', 'POST /api/v1/exports', :h, 'exports', :rid, 202, "
                "now() + interval '1 day')"
            ),
            {
                "id": new_id(),
                "ws": actor.workspace_id,
                "user": actor.actor_id,
                "rid": export_id,
                "h": "e" * 64,
            },
        )

    impact = ingestion.delete_impact(actor, files["inv1"])
    assert impact["exports"] == 1 and impact["needs_confirmation"] is True
    ingestion.remove_file(actor, files["inv1"], confirm_dependents=True)

    assert _count(engine, "export_file", actor.workspace_id) == 0
    assert _count(engine, "idempotency_key", actor.workspace_id) == 0
    assert not store_path.exists()
    assert set(_leftovers(engine, {export_id})) == set()


def test_a_shared_line_opinion_keeps_its_request_but_loses_the_cached_answer(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    """An H2 request covers many invoices: the request stays, its cached answer goes."""

    engine = scratch_engine
    actor, ingestion, _batch, files = _build(engine, tmp_path, "opinions")
    _reconcile(engine, actor)
    ws = actor.workspace_id
    request_id, cache_id, call_id = new_id(), new_id(), new_id()
    with engine.begin() as connection:
        run_id = connection.scalar(
            sa.text("SELECT run_id FROM recon_case WHERE workspace_id = :ws LIMIT 1"), {"ws": ws}
        )
        rows = connection.execute(
            sa.text(
                "SELECT r.id AS result_id, r.invoice_line_id, r.po_doc_line_id, d.doc_no "
                "FROM recon_line_result r JOIN recon_case c ON c.id = r.case_id "
                "JOIN document d ON d.id = c.invoice_id "
                "WHERE r.workspace_id = :ws AND r.invoice_line_id IS NOT NULL "
                "AND r.po_doc_line_id IS NOT NULL ORDER BY d.doc_no"
            ),
            {"ws": ws},
        ).all()
        assert {row.doc_no for row in rows} == {"INV-VER-1", "INV-VER-2"}, rows
        connection.execute(
            sa.text(
                "INSERT INTO ai_cache (id, workspace_id, cache_key, hook, model, prompt_version, "
                "response) VALUES (:id, :ws, '" + "c" * 64 + "', 'h2_item', 'm', 'p', "
                '\'{"pairs": "values of both invoices"}\'::jsonb)'
            ),
            {"id": cache_id, "ws": ws},
        )
        connection.execute(
            sa.text(
                "INSERT INTO ai_request (id, workspace_id, call_kind, hook, mode, subject_type, "
                "subject_id, subject_version, run_id, operation_key, settings_version, "
                "consent_fingerprint, provider, model, prompt_version, schema_version, "
                "redaction_version, request_key, cache_key, ai_cache_id, request_state, "
                "skip_code, finished_at) VALUES (:id, :ws, 'hook', 'h2_item', 'ai_assisted', "
                "'recon_line_batch', :run, 'v1', :run, 'h2_item:run', 1, :fp, 'gemini', 'm', "
                "'p', 's', 'r', :rk, :ck, :cache, 'skipped', 'synthetic', now())"
            ),
            {
                "id": request_id,
                "ws": ws,
                "run": run_id,
                "cache": cache_id,
                "fp": "f" * 64,
                "rk": "d" * 64,
                "ck": "c" * 64,
            },
        )
        connection.execute(
            sa.text(
                "INSERT INTO ai_call_log (id, workspace_id, run_id, hook, provider, model, "
                "prompt_version, input_hash, outcome, redacted, ai_request_id) VALUES (:id, :ws, "
                ":run, 'h2_item', 'gemini', 'm', 'p', :ih, 'ok', true, :req)"
            ),
            {"id": call_id, "ws": ws, "run": run_id, "req": request_id, "ih": "b" * 64},
        )
        for row in rows:
            connection.execute(
                sa.text(
                    "INSERT INTO ai_line_opinion (id, workspace_id, run_id, recon_line_result_id, "
                    "invoice_line_id, po_doc_line_id, ai_request_id, ai_call_id, opinion, reason, "
                    "model, prompt_version) VALUES (:id, :ws, :run, :res, :inv, :po, :req, :call, "
                    "'same', 'synthetic', 'm', 'p')"
                ),
                {
                    "id": new_id(),
                    "ws": ws,
                    "run": run_id,
                    "res": row.result_id,
                    "inv": row.invoice_line_id,
                    "po": row.po_doc_line_id,
                    "req": request_id,
                    "call": call_id,
                },
            )

    ingestion.remove_file(actor, files["inv1"], confirm_dependents=True)

    with engine.connect() as connection:
        assert (
            connection.scalar(
                sa.text("SELECT count(*) FROM ai_cache WHERE id = :c"), {"c": cache_id}
            )
            == 0
        )
        assert (
            connection.scalar(
                sa.text("SELECT count(*) FROM ai_request WHERE id = :r"), {"r": request_id}
            )
            == 1
        )
        remaining = connection.scalar(
            sa.text("SELECT count(*) FROM ai_line_opinion WHERE ai_request_id = :r"),
            {"r": request_id},
        )
        cached_pointer = connection.scalar(
            sa.text("SELECT ai_cache_id FROM ai_request WHERE id = :r"), {"r": request_id}
        )
    assert cached_pointer is None
    # INV-VER-2 is a suspected duplicate of the deleted INV-VER-1, so its case (and opinion) went
    # too; the request itself, which other invoices may share, stays.
    assert remaining == 0


class _FakeS3:
    """Records delete_object calls; fails while ``failing``."""

    def __init__(self) -> None:
        self.failing = True
        self.deleted: list[str] = []

    def delete_object(self, *, Bucket: str, Key: str) -> None:  # noqa: N803 - boto3 naming
        if self.failing:
            raise OSError("synthetic S3 outage")
        self.deleted.append(Key)


def test_the_object_delete_retry_job_is_queued_with_its_keys_and_retries_until_it_works(
    scratch_engine: Engine,
) -> None:
    """Real queue table: the job holds the key list, fails while S3 is down, then deletes."""

    from types import SimpleNamespace

    from reconbench_app.jobs import register_ingestion_tasks
    from reconbench_app.settings import Settings

    settings = Settings(
        database_url="postgresql+psycopg://postgres:unused@127.0.0.1:5432/unused",
        s3_bucket="synthetic-bucket",
        s3_endpoint_url="http://127.0.0.1:9000",
        s3_region="us-east-1",
        s3_api_access_key="fake-key",  # type: ignore[call-arg]
        s3_api_secret_key="fake-secret",  # type: ignore[call-arg]
        public_base_url="http://localhost:5173",
    )
    s3 = _FakeS3()
    _app, queue = register_ingestion_tasks(settings, scratch_engine, s3_client=s3)
    keys = ["ws/files/one", "ws/files/two"]
    with scratch_engine.begin() as connection:
        queue.enqueue_purge_objects(object_keys=keys, connection=connection)
        args = connection.scalar(
            sa.text(
                "SELECT args FROM procrastinate_jobs WHERE task_name = 'reconbench.purge_objects' "
                "ORDER BY id DESC LIMIT 1"
            )
        )
    assert args == {"object_keys": keys}

    job = SimpleNamespace(job=SimpleNamespace(id=1, attempts=1))
    with pytest.raises(OSError, match="could not be deleted"):  # procrastinate retries this
        queue.tasks["purge_objects"].func(job, keys)
    s3.failing = False
    queue.tasks["purge_objects"].func(job, keys)  # the retry succeeds
    assert s3.deleted == keys


def test_delete_and_re_upload_against_a_real_s3_store(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    """Needs RB_TEST_S3_ENDPOINT (a throwaway MinIO). Real put, delete and re-put of the bytes."""

    import os

    from reconbench_app.storage import S3ObjectStore

    endpoint = os.environ.get("RB_TEST_S3_ENDPOINT", "").strip()
    if not endpoint:
        pytest.skip("RB_TEST_S3_ENDPOINT is required for the real S3 check")
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name="us-east-1",
        aws_access_key_id="testaccesskey",
        aws_secret_access_key="testsecretkey123",
    )
    bucket = f"purge-{new_id().hex[:12]}"
    client.create_bucket(Bucket=bucket)
    store = S3ObjectStore(client, bucket)
    actor, ingestion, batch_id, files = _build(
        scratch_engine,
        tmp_path,
        "s3real",
        ("po", "inv1"),
        store=store,  # type: ignore[arg-type]
    )
    old_key = f"{actor.workspace_id}/files/{files['inv1']}"

    def keys() -> set[str]:
        return {o["Key"] for o in client.list_objects_v2(Bucket=bucket).get("Contents", [])}

    assert old_key in keys()
    ingestion.remove_file(actor, files["inv1"], confirm_dependents=True)
    assert old_key not in keys()  # really gone from the store, not marked
    assert client.list_object_versions(Bucket=bucket).get("DeleteMarkers", []) == []

    kind, content = FILES["inv1"]
    again = _upload(ingestion, actor, batch_id, kind, content, 600)
    new_key = f"{actor.workspace_id}/files/{again}"
    assert new_key in keys() and new_key != old_key
    assert client.get_object(Bucket=bucket, Key=new_key)["Body"].read() == content
