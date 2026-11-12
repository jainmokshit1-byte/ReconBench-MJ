"""Permanent delete of a removed file and fresh re-upload (b21, D129).

Synthetic CSV documents only. Runs on a disposable PostgreSQL copy (``scratch_engine``).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import sqlalchemy as sa
from reconbench_app.authorization import ActorContext
from reconbench_app.db.metadata import metadata
from reconbench_app.ingestion import IngestionService
from reconbench_app.ledger_service import LedgerRebuildService
from reconbench_app.mapping_service import MappingService
from reconbench_app.purge import (
    _DELETE_ORDER,
    APPEND_ONLY,
    NULLED_REFERENCES,
    PLAN_REFERENCES,
    PURGE_TABLES,
    PurgeRefused,
)
from reconbench_app.reconciliation_service import ReconciliationService
from reconbench_app.storage import LocalObjectStore
from reconbench_app.vendor_resolution import VendorResolutionService
from reconbench_core.schema import UploadZone
from sqlalchemy.engine import Engine
from tests.integration.test_phase4_task_411_413 import (
    _create_queued_run,
    _grn_csv,
    _invoice_csv_rows,
    _po_csv,
    _Queue,
    _seed_workspace,
    _upload_csv,
    scratch_engine,
)

__all__ = ["scratch_engine"]

DOCUMENT = metadata.tables["document"]
VERSION = metadata.tables["document_version"]
SOURCE = metadata.tables["source_file"]
_GRN_MAP = {"PO Ref": "po_refs", "GRN No": "doc_no", "GRN Date": "doc_date"}
_INVOICE_MAP = {"PO Ref": "po_refs", "Invoice No": "doc_no", "Invoice Date": "doc_date"}


def _invoice_bytes(no: str) -> bytes:
    return _invoice_csv_rows(invoice_no=no, invoice_date=date(2026, 10, 15), po_no="PO-PURGE-1")


def _upload(
    ingestion: IngestionService,
    actor: ActorContext,
    batch_id: UUID,
    kind: str,
    content: bytes,
    job_base: int,
) -> UUID:
    zone = {"po": UploadZone.PO, "grn": UploadZone.GRN, "invoice": UploadZone.INVOICE}[kind]
    mapping = {"po": None, "grn": _GRN_MAP, "invoice": _INVOICE_MAP}[kind]
    return _upload_csv(
        ingestion,
        actor,
        batch_id,
        zone=zone,
        display_name=f"{kind}-{job_base}.csv",
        content=content,
        job_base=job_base,
        mapping=mapping,
    )


def _world(
    engine: Engine, tmp_path: Path, label: str
) -> tuple[ActorContext, IngestionService, UUID, dict[str, UUID]]:
    """A PO, its GRN and invoice, mapped, ledgered and reconciled once."""

    workspace_id, actor = _seed_workspace(engine, label)
    ingestion = IngestionService(engine, LocalObjectStore(tmp_path / label), _Queue())
    batch_id = UUID(str(ingestion.create_batch(actor, label=label)["id"]))
    files = {
        "po": _upload(
            ingestion, actor, batch_id, "po", _po_csv("PO-PURGE-1", date(2026, 10, 1)), 100
        ),
        "grn": _upload(
            ingestion,
            actor,
            batch_id,
            "grn",
            _grn_csv("GRN-PURGE-1", date(2026, 10, 10), "PO-PURGE-1"),
            200,
        ),
        "invoice": _upload(
            ingestion, actor, batch_id, "invoice", _invoice_bytes("INV-PURGE-1"), 300
        ),
    }
    _settle(engine, workspace_id, actor)
    return actor, ingestion, batch_id, files


def _settle(engine: Engine, workspace_id: UUID, actor: ActorContext) -> None:
    VendorResolutionService(engine).resolve_workspace(workspace_id)
    MappingService(engine).resolve_workspace(workspace_id)
    ledger = LedgerRebuildService(engine)
    ledger.drain_dirty_scopes(workspace_id, sweep=True)
    run_id = _create_queued_run(engine, workspace_id, actor.actor_id)
    ReconciliationService(engine, process_workers=1).evaluate_run(run_id)


def _documents_of(engine: Engine, file_id: UUID) -> set[UUID]:
    with engine.connect() as connection:
        return set(
            connection.scalars(
                sa.select(VERSION.c.document_id).where(VERSION.c.source_file_id == file_id)
            )
        )


def _ids_of(engine: Engine, file_id: UUID) -> set[UUID]:
    """The file, its documents, versions and lines: none of them may survive the purge."""

    line = metadata.tables["doc_line"]
    with engine.connect() as connection:
        versions = set(
            connection.scalars(sa.select(VERSION.c.id).where(VERSION.c.source_file_id == file_id))
        )
        lines = set(
            connection.scalars(sa.select(line.c.id).where(line.c.document_version_id.in_(versions)))
        )
    return {file_id} | _documents_of(engine, file_id) | versions | lines


def _leftovers(engine: Engine, ids: set[UUID]) -> dict[str, int]:
    """Every uuid / uuid[] column in the schema that still names one of ``ids``."""

    found: dict[str, int] = {}
    with engine.connect() as connection:
        columns = connection.execute(
            sa.text(
                "SELECT c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
                "JOIN information_schema.tables t ON t.table_name = c.table_name "
                "AND t.table_schema = c.table_schema AND t.table_type = 'BASE TABLE' "
                "WHERE c.table_schema = 'public' AND c.udt_name IN ('uuid', '_uuid') "
                "AND c.table_name NOT LIKE 'procrastinate%'"
            )
        ).all()
        for table, column, data_type in columns:
            op = (
                "&& CAST(:ids AS uuid[])" if data_type == "ARRAY" else "= ANY(CAST(:ids AS uuid[]))"
            )
            count = connection.scalar(
                sa.text(f'SELECT count(*) FROM "{table}" WHERE "{column}" {op}'),
                {"ids": sorted(ids)},
            )
            if count:
                found[f"{table}.{column}"] = int(count)
    return found


def _snapshot(engine: Engine, document_ids: set[UUID]) -> dict[str, Any]:
    """The rows of documents that must not change."""

    line = metadata.tables["doc_line"]
    evidence = metadata.tables["field_evidence"]
    with engine.connect() as connection:
        docs = connection.execute(
            sa.select(DOCUMENT).where(DOCUMENT.c.id.in_(document_ids)).order_by(DOCUMENT.c.id)
        ).all()
        versions = sorted(
            connection.scalars(
                sa.select(VERSION.c.id).where(VERSION.c.document_id.in_(document_ids))
            )
        )
        lines = connection.scalar(
            sa.select(sa.func.count()).where(line.c.document_version_id.in_(versions))
        )
        evidences = connection.scalar(
            sa.select(sa.func.count()).where(evidence.c.document_version_id.in_(versions))
        )
    return {"documents": docs, "versions": versions, "lines": lines, "evidence": evidences}


def _audit_chain_holds(engine: Engine, workspace_id: UUID) -> bool:
    with engine.connect() as connection:
        broken = connection.scalar(
            sa.text(
                """
                SELECT count(*) FROM (
                  SELECT row_hash, prev_hash,
                         lag(row_hash) OVER (ORDER BY seq) AS previous,
                         encode(sha256(convert_to(concat_ws('|',
                           COALESCE(prev_hash, ''), seq::text, workspace_id::text,
                           COALESCE(actor_id::text, ''), action, target_type,
                           COALESCE(target_id::text, ''), COALESCE(before_state::text, ''),
                           COALESCE(after_state::text, ''), COALESCE(reason, ''),
                           to_char(occurred_at AT TIME ZONE 'UTC',
                                   'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')), 'UTF8')), 'hex') AS recomputed
                  FROM audit_log WHERE workspace_id = :ws
                ) chain
                WHERE row_hash <> recomputed OR prev_hash IS DISTINCT FROM previous
                """
            ),
            {"ws": workspace_id},
        )
    return broken == 0


def test_deleted_invoice_is_gone_and_the_same_bytes_come_back_as_new(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    engine = scratch_engine
    actor, ingestion, batch_id, files = _world(engine, tmp_path, "purge-invoice")
    [old_invoice] = _documents_of(engine, files["invoice"])
    old_ids = _ids_of(engine, files["invoice"])
    others = _documents_of(engine, files["po"]) | _documents_of(engine, files["grn"])
    before = _snapshot(engine, others)
    old_key = f"{actor.workspace_id}/files/{files['invoice']}"
    assert (tmp_path / "purge-invoice" / old_key).exists()

    impact = ingestion.delete_impact(actor, files["invoice"])
    # Only the invoice's own cases go: nothing of another document, so no confirmation.
    assert impact["documents"] == 1 and impact["needs_confirmation"] is False

    ingestion.remove_file(actor, files["invoice"])

    assert set(_leftovers(engine, old_ids)) == {"audit_log.target_id"}  # audit is kept
    assert _snapshot(engine, others) == before
    assert not (tmp_path / "purge-invoice" / old_key).exists()
    assert _audit_chain_holds(engine, actor.workspace_id)

    again = _upload(ingestion, actor, batch_id, "invoice", _invoice_bytes("INV-PURGE-1"), 400)
    assert again != files["invoice"]
    [new_invoice] = _documents_of(engine, again)
    assert new_invoice != old_invoice
    with engine.connect() as connection:
        seqs = list(
            connection.scalars(sa.select(VERSION.c.seq).where(VERSION.c.document_id == new_invoice))
        )
    assert seqs == [1]
    # The PO ledger and the next run work on the fresh copy.
    _settle(engine, actor.workspace_id, actor)


def test_deleting_a_reconciled_po_needs_confirmation_and_clears_only_its_dependents(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    engine = scratch_engine
    actor, ingestion, _batch_id, files = _world(engine, tmp_path, "purge-po")
    [po] = _documents_of(engine, files["po"])
    [grn] = _documents_of(engine, files["grn"])
    [invoice] = _documents_of(engine, files["invoice"])
    case_current = metadata.tables["case_current"]
    with engine.connect() as connection:
        assert connection.scalar(
            sa.select(sa.func.count()).where(case_current.c.invoice_id == invoice)
        )

    impact = ingestion.delete_impact(actor, files["po"])
    assert impact["needs_confirmation"] is True
    assert {item["document_id"] for item in impact["affected_documents"]} == {
        str(grn),
        str(invoice),
    }

    with pytest.raises(PurgeRefused) as refused:
        ingestion.remove_file(actor, files["po"])
    assert refused.value.code == "DELETE_NEEDS_CONFIRMATION"
    with engine.connect() as connection:  # refused means nothing changed, not even the withdraw
        assert (
            connection.scalar(sa.select(DOCUMENT.c.withdrawn_at).where(DOCUMENT.c.id == po)) is None
        )
        assert (
            connection.scalar(sa.select(SOURCE.c.status).where(SOURCE.c.id == files["po"]))
            != "removed"
        )

    old_ids = _ids_of(engine, files["po"])
    before = _snapshot(engine, {grn, invoice})
    ingestion.remove_file(actor, files["po"], confirm_dependents=True)

    assert set(_leftovers(engine, old_ids)) == {"audit_log.target_id"}
    assert _snapshot(engine, {grn, invoice}) == before  # the documents themselves are untouched
    with engine.connect() as connection:
        # The invoice lost the cases that used the PO and waits for the next run.
        assert not connection.scalar(
            sa.select(sa.func.count()).where(case_current.c.invoice_id == invoice)
        )
    assert _audit_chain_holds(engine, actor.workspace_id)
    _settle(engine, actor.workspace_id, actor)


def test_history_stays_append_only_outside_the_purge_function(scratch_engine: Engine) -> None:
    engine = scratch_engine
    with engine.connect() as connection:
        version_id = connection.scalar(sa.select(VERSION.c.id).limit(1))
    assert version_id is not None
    for statement in (
        "DELETE FROM document_version WHERE id = :id",
        "UPDATE document_version SET seq = seq WHERE id = :id",
    ):
        with engine.begin() as connection, pytest.raises(sa.exc.DBAPIError, match="append-only"):
            connection.execute(
                sa.text("SET LOCAL reconbench.purge = 'on'")
            )  # the flag alone is not enough
            connection.execute(sa.text(statement), {"id": version_id})
    with engine.begin() as connection, pytest.raises(sa.exc.DBAPIError, match="not a purge table"):
        connection.execute(
            sa.text(
                "SELECT rb_purge_rows(gen_random_uuid(), 'audit_log', 'id', "
                "ARRAY[gen_random_uuid()])"
            )
        )
    with engine.begin() as connection, pytest.raises(sa.exc.DBAPIError, match="permission denied"):
        connection.execute(sa.text("SET LOCAL ROLE reconbench_report"))
        connection.execute(
            sa.text(
                "SELECT rb_purge_rows(gen_random_uuid(), 'doc_line', 'id', "
                "ARRAY[gen_random_uuid()])"
            )
        )


def test_the_application_role_can_purge(scratch_engine: Engine, tmp_path: Path) -> None:
    actor, _ingestion, _batch_id, files = _world(scratch_engine, tmp_path, "purge-app-role")
    old_ids = _ids_of(scratch_engine, files["invoice"])
    app_engine = sa.create_engine(
        scratch_engine.url, connect_args={"options": "-c role=reconbench_app"}
    )
    try:
        with (
            app_engine.begin() as connection,
            pytest.raises(sa.exc.DBAPIError, match="permission denied"),
        ):
            connection.execute(sa.text("DELETE FROM doc_line WHERE false"))
        app_ingestion = IngestionService(
            app_engine, LocalObjectStore(tmp_path / "purge-app-role"), _Queue()
        )
        app_ingestion.remove_file(actor, files["invoice"])
    finally:
        app_engine.dispose()
    assert set(_leftovers(scratch_engine, old_ids)) == {"audit_log.target_id"}


def test_every_reference_into_a_purged_table_is_handled(scratch_engine: Engine) -> None:
    handled = {(table, column) for table, column, _set in _DELETE_ORDER}
    handled |= {(table, column) for table, column, _set in NULLED_REFERENCES}
    handled |= PLAN_REFERENCES
    with scratch_engine.connect() as connection:
        references = connection.execute(
            sa.text(
                "SELECT c.conrelid::regclass::text, a.attname, c.confrelid::regclass::text "
                "FROM pg_constraint c JOIN pg_attribute a "
                "ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey) "
                "WHERE c.contype = 'f' AND c.confrelid::regclass::text = ANY(:tables)"
            ),
            {"tables": list(PURGE_TABLES)},
        ).all()
        allowed = connection.scalar(
            sa.text("SELECT prosrc FROM pg_proc WHERE proname = 'rb_purge_rows'")
        )
        trigger = connection.scalar(
            sa.text("SELECT prosrc FROM pg_proc WHERE proname = 'forbid_mutation'")
        )
    unhandled = sorted(
        (child, column, parent)
        for child, column, parent in references
        if (child, column) not in handled and column != "workspace_id"
    )
    assert unhandled == []
    assert allowed is not None and trigger is not None
    assert all(f"'{table}'" in allowed for table in PURGE_TABLES)
    assert all(f"'{table}'" in trigger for table in APPEND_ONLY)
    assert "'audit_log'" not in trigger and "'run_manifest'" not in trigger


def test_delete_waits_for_a_running_reconciliation(scratch_engine: Engine, tmp_path: Path) -> None:
    actor, ingestion, _batch_id, files = _world(scratch_engine, tmp_path, "purge-busy")
    _create_queued_run(scratch_engine, actor.workspace_id, actor.actor_id)
    with pytest.raises(PurgeRefused) as refused:
        ingestion.remove_file(actor, files["invoice"])
    assert refused.value.code == "RECONCILIATION_RUNNING"
    with scratch_engine.connect() as connection:  # nothing was withdrawn or deleted
        assert (
            connection.scalar(sa.select(SOURCE.c.status).where(SOURCE.c.id == files["invoice"]))
            != "removed"
        )
