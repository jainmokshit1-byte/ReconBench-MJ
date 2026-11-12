"""Permanent purge of removed files and everything derived from them (b21, D129).

The unit is a source file plus its archive children. The purge deletes:
- the versions read from those files (plus versions derived from them);
- the documents left with no version;
- every row that points at any of those.

Reconciliation cases that used a purged document, line or link are deleted whole. Their
invoices show as not reconciled until the next run. Audit rows, runs and run manifests (IDs
only) are kept.

Append-only rows are deleted through ``rb_purge_rows`` (migration 0038), the only path the
``forbid_mutation`` trigger lets a DELETE through. The caller owns the transaction. Stored
objects are deleted only after commit (:func:`delete_objects`).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from reconbench_app.db.metadata import metadata

LOGGER = logging.getLogger(__name__)

# Must match migration 0038. A test checks every FK into these tables is handled here.
APPEND_ONLY = (
    "document_version",
    "doc_line",
    "field_evidence",
    "document_identity",
    "link",
    "recon_case",
    "recon_line_result",
    "case_action",
    "ai_line_opinion",
    "consensus_decision",
    "reader_comparison",
)

# (table, column, plan set) in delete order: children before parents.
_DELETE_ORDER: tuple[tuple[str, str, str], ...] = (
    ("case_current", "case_id", "case_ids"),
    ("case_current", "invoice_id", "document_ids"),
    ("case_current", "latest_action_id", "case_action_ids"),
    ("ai_line_opinion", "recon_line_result_id", "line_result_ids"),
    ("ai_line_opinion", "invoice_line_id", "line_ids"),
    ("ai_line_opinion", "po_doc_line_id", "line_ids"),
    ("ai_line_opinion", "ai_call_id", "ai_call_ids"),
    ("ai_line_opinion", "ai_request_id", "ai_request_ids"),
    ("recon_line_result", "case_id", "case_ids"),
    ("case_action", "case_id", "case_ids"),
    ("recon_case", "id", "case_ids"),
    ("export_file", "id", "export_ids"),
    ("link_current", "current_link_id", "link_ids"),
    ("link_current", "from_document_id", "document_ids"),
    ("link_current", "to_document_id", "document_ids"),
    ("link", "id", "link_ids"),
    ("ledger_entry", "po_line_ledger_id", "po_line_ledger_ids"),
    ("ledger_entry", "source_document_id", "document_ids"),
    ("ledger_entry", "source_doc_line_id", "line_ids"),
    ("ledger_entry", "opening_balance_id", "opening_balance_ids"),
    ("po_line_ledger", "id", "po_line_ledger_ids"),
    ("opening_balance", "id", "opening_balance_ids"),
    ("field_evidence", "document_version_id", "version_ids"),
    ("field_evidence", "doc_line_id", "line_ids"),
    ("field_evidence", "ai_call_id", "ai_call_ids"),
    ("consensus_decision", "consensus_run_id", "consensus_run_ids"),
    ("consensus_decision", "document_version_id", "version_ids"),
    ("reader_comparison", "document_version_id", "version_ids"),
    ("reader_comparison", "ai_request_id", "ai_request_ids"),
    ("consensus_run", "id", "consensus_run_ids"),
    ("ai_call_log", "id", "ai_call_ids"),
    ("ai_request", "id", "ai_request_ids"),
    ("ai_cache", "id", "ai_cache_ids"),
    ("doc_line", "document_version_id", "version_ids"),
    ("document_identity", "document_version_id", "version_ids"),
    ("document_text", "document_version_id", "version_ids"),
    ("document_page_image", "document_version_id", "version_ids"),
    ("document_warning", "source_file_id", "file_ids"),
    ("document_warning", "document_id", "document_ids"),
    ("document_warning", "document_version_id", "version_ids"),
    ("processing_event", "source_file_id", "file_ids"),
    ("processing_event", "document_id", "document_ids"),
    ("processing_event", "document_version_id", "version_ids"),
    ("duplicate_hold", "source_file_id", "file_ids"),
    ("duplicate_hold", "duplicate_of_document_id", "document_ids"),
    ("link_resolution", "id", "link_resolution_ids"),
    ("dirty_scope", "scope_id", "document_ids"),
    ("document_version", "id", "version_ids"),
    ("document", "id", "document_ids"),
    ("source_file", "id", "file_ids"),
)
PURGE_TABLES = tuple(dict.fromkeys(table for table, _column, _set in _DELETE_ORDER))
# FK columns that are cleared instead of deleting the row (shared vendor data).
NULLED_REFERENCES = (("vendor_merge_suggestion", "ai_call_id", "ai_call_ids"),)
# FK columns build_plan follows to choose rows deleted by id, or that need no action:
# document.current_version_id is cleared first; ai_request.ai_cache_id is ON DELETE SET NULL.
PLAN_REFERENCES = frozenset(
    {
        ("source_file", "parent_file_id"),
        ("document_version", "source_file_id"),
        ("document_version", "document_id"),
        ("document_version", "derived_from_version_id"),
        ("document", "current_version_id"),
        ("opening_balance", "source_file_id"),
        ("opening_balance", "po_document_id"),
        ("link", "from_document_id"),
        ("link", "to_document_id"),
        ("link", "supersedes_link_id"),
        ("link", "ai_call_id"),
        ("link_resolution", "document_id"),
        ("po_line_ledger", "po_document_id"),
        ("po_line_ledger", "po_version_id"),
        ("po_line_ledger", "po_doc_line_id"),
        ("recon_case", "invoice_id"),
        ("recon_case", "duplicate_of_id"),
        ("recon_case", "invoice_version_id"),
        ("recon_line_result", "po_document_id"),
        ("recon_line_result", "po_doc_line_id"),
        ("recon_line_result", "invoice_line_id"),
        ("case_action", "invoice_id"),
        ("case_action", "link_id"),
        ("ai_call_log", "document_id"),
        ("ai_call_log", "document_version_id"),
        ("ai_call_log", "ai_request_id"),
        ("ai_request", "ai_cache_id"),
        ("consensus_run", "document_version_id"),
        ("consensus_run", "result_version_id"),
        ("consensus_run", "ai_request_id"),
        ("consensus_run", "ai_call_id"),
    }
)


class PurgeRefused(Exception):
    """The purge cannot run now, or needs the person's confirmation first."""

    def __init__(self, code: str, message: str, detail: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}


@dataclass
class PurgePlan:
    workspace_id: UUID
    file_ids: set[UUID] = field(default_factory=set)
    version_ids: set[UUID] = field(default_factory=set)
    document_ids: set[UUID] = field(default_factory=set)
    kept_document_ids: set[UUID] = field(default_factory=set)
    line_ids: set[UUID] = field(default_factory=set)
    ai_request_ids: set[UUID] = field(default_factory=set)
    ai_call_ids: set[UUID] = field(default_factory=set)
    ai_cache_ids: set[UUID] = field(default_factory=set)
    consensus_run_ids: set[UUID] = field(default_factory=set)
    link_resolution_ids: set[UUID] = field(default_factory=set)
    link_ids: set[UUID] = field(default_factory=set)
    case_ids: set[UUID] = field(default_factory=set)
    case_action_ids: set[UUID] = field(default_factory=set)
    line_result_ids: set[UUID] = field(default_factory=set)
    export_ids: set[UUID] = field(default_factory=set)
    po_line_ledger_ids: set[UUID] = field(default_factory=set)
    opening_balance_ids: set[UUID] = field(default_factory=set)
    # Documents outside the purge that lose reconciliation cases or links to it.
    affected_document_ids: set[UUID] = field(default_factory=set)
    object_keys: set[str] = field(default_factory=set)

    def needs_confirmation(self) -> bool:
        return bool(self.affected_document_ids or self.export_ids)

    def summary(self) -> dict[str, int]:
        return {
            "files": len(self.file_ids),
            "documents": len(self.document_ids),
            "versions": len(self.version_ids),
            "lines": len(self.line_ids),
            "ai_requests": len(self.ai_request_ids),
            "ai_cache_entries": len(self.ai_cache_ids),
            "links": len(self.link_ids),
            "reconciliation_cases": len(self.case_ids),
            "exports": len(self.export_ids),
            "other_documents_affected": len(self.affected_document_ids),
        }


def _t(name: str) -> sa.Table:
    return metadata.tables[name]


def _ids(connection: Connection, column: sa.ColumnElement[Any], *where: Any) -> set[UUID]:
    return {row[0] for row in connection.execute(sa.select(column).where(*where)) if row[0]}


def build_plan(connection: Connection, workspace_id: UUID, file_id: UUID) -> PurgePlan:
    """Work out every row the purge of ``file_id`` deletes. Reads only."""

    plan = PurgePlan(workspace_id=workspace_id)
    ws = workspace_id
    source, version = _t("source_file"), _t("document_version")

    frontier = {file_id}
    while frontier:
        plan.file_ids |= frontier
        frontier = (
            _ids(
                connection,
                source.c.id,
                source.c.workspace_id == ws,
                source.c.parent_file_id.in_(frontier),
            )
            - plan.file_ids
        )

    consensus = _t("consensus_run")
    frontier = _ids(
        connection,
        version.c.id,
        version.c.workspace_id == ws,
        version.c.source_file_id.in_(plan.file_ids),
    )
    while frontier:
        plan.version_ids |= frontier
        derived = _ids(
            connection,
            version.c.id,
            version.c.workspace_id == ws,
            version.c.derived_from_version_id.in_(frontier),
        )
        results = _ids(
            connection,
            consensus.c.result_version_id,
            consensus.c.workspace_id == ws,
            consensus.c.document_version_id.in_(frontier),
        )
        frontier = (derived | results) - plan.version_ids

    touched = _ids(
        connection,
        version.c.document_id,
        version.c.workspace_id == ws,
        version.c.id.in_(plan.version_ids),
    )
    plan.kept_document_ids = _ids(
        connection,
        version.c.document_id,
        version.c.workspace_id == ws,
        version.c.document_id.in_(touched),
        version.c.id.not_in(plan.version_ids),
    )
    plan.document_ids = touched - plan.kept_document_ids
    plan.line_ids = _ids(
        connection,
        _t("doc_line").c.id,
        _t("doc_line").c.workspace_id == ws,
        _t("doc_line").c.document_version_id.in_(plan.version_ids),
    )

    resolution = _t("link_resolution")
    plan.link_resolution_ids = _ids(
        connection,
        resolution.c.id,
        resolution.c.workspace_id == ws,
        resolution.c.document_id.in_(plan.document_ids),
    )
    request, call = _t("ai_request"), _t("ai_call_log")
    plan.ai_request_ids = _ids(
        connection,
        request.c.id,
        request.c.workspace_id == ws,
        request.c.subject_id.in_(plan.version_ids | plan.link_resolution_ids),
    )
    plan.ai_call_ids = _ids(
        connection,
        call.c.id,
        call.c.workspace_id == ws,
        sa.or_(
            call.c.document_id.in_(plan.document_ids),
            call.c.document_version_id.in_(plan.version_ids),
            call.c.ai_request_id.in_(plan.ai_request_ids),
        ),
    )
    plan.consensus_run_ids = _ids(
        connection,
        consensus.c.id,
        consensus.c.workspace_id == ws,
        sa.or_(
            consensus.c.document_version_id.in_(plan.version_ids),
            consensus.c.result_version_id.in_(plan.version_ids),
            consensus.c.ai_request_id.in_(plan.ai_request_ids),
            consensus.c.ai_call_id.in_(plan.ai_call_ids),
        ),
    )
    cache = _t("ai_cache")
    used = connection.execute(
        sa.select(request.c.ai_cache_id, request.c.cache_key).where(
            request.c.workspace_id == ws, request.c.id.in_(plan.ai_request_ids)
        )
    ).all()
    hashes = _ids(
        connection,
        version.c.content_hash,
        version.c.workspace_id == ws,
        version.c.id.in_(plan.version_ids),
    )
    plan.ai_cache_ids = _ids(
        connection,
        cache.c.id,
        cache.c.workspace_id == ws,
        sa.or_(
            cache.c.id.in_({row.ai_cache_id for row in used if row.ai_cache_id}),
            cache.c.cache_key.in_({row.cache_key for row in used if row.cache_key}),
            cache.c.document_hash.in_(hashes),
        ),
    )

    link = _t("link")
    frontier = _ids(
        connection,
        link.c.id,
        link.c.workspace_id == ws,
        sa.or_(
            link.c.from_document_id.in_(plan.document_ids),
            link.c.to_document_id.in_(plan.document_ids),
            link.c.ai_call_id.in_(plan.ai_call_ids),
        ),
    )
    while frontier:
        plan.link_ids |= frontier
        frontier = (
            _ids(
                connection,
                link.c.id,
                link.c.workspace_id == ws,
                link.c.supersedes_link_id.in_(frontier),
            )
            - plan.link_ids
        )

    case, result, action = _t("recon_case"), _t("recon_line_result"), _t("case_action")
    plan.case_ids = _ids(
        connection,
        case.c.id,
        case.c.workspace_id == ws,
        sa.or_(
            case.c.invoice_id.in_(plan.document_ids),
            case.c.duplicate_of_id.in_(plan.document_ids),
            case.c.invoice_version_id.in_(plan.version_ids),
        ),
    )
    plan.case_ids |= _ids(
        connection,
        result.c.case_id,
        result.c.workspace_id == ws,
        sa.or_(
            result.c.po_document_id.in_(plan.document_ids),
            result.c.po_doc_line_id.in_(plan.line_ids),
            result.c.invoice_line_id.in_(plan.line_ids),
            result.c.grn_document_ids.overlap(
                sa.cast(list(plan.document_ids), result.c.grn_document_ids.type)
            )
            if plan.document_ids
            else sa.false(),
        ),
    )
    plan.case_ids |= _ids(
        connection,
        action.c.case_id,
        action.c.workspace_id == ws,
        sa.or_(action.c.link_id.in_(plan.link_ids), action.c.invoice_id.in_(plan.document_ids)),
    )
    # A case whose invoice loses a link was computed on that link, even when it kept no line
    # results (an unlinked or header-only case), so it goes too.
    plan.case_ids |= _ids(
        connection,
        case.c.id,
        case.c.workspace_id == ws,
        case.c.invoice_id.in_(
            sa.select(link.c.from_document_id).where(
                link.c.workspace_id == ws, link.c.id.in_(plan.link_ids)
            )
        ),
    )
    # A case also keeps ids inside its stored checks (a duplicate or link check names the other
    # document), with no foreign key. Any case that names a deleted document, version, line or
    # link would show a reference to nothing, so it goes too. Run manifests keep ids only and stay.
    needles = plan.document_ids | plan.version_ids | plan.line_ids | plan.link_ids
    if needles:
        pattern = "(" + "|".join(sorted(str(item) for item in needles)) + ")"
        for column in (case.c.checks, case.c.inputs, case.c.link_summary, case.c.po_seqs):
            plan.case_ids |= _ids(
                connection,
                case.c.id,
                case.c.workspace_id == ws,
                sa.cast(column, sa.Text).op("~")(pattern),
            )
        plan.case_ids |= _ids(
            connection,
            result.c.case_id,
            result.c.workspace_id == ws,
            sa.cast(result.c.checks, sa.Text).op("~")(pattern),
        )
    plan.case_action_ids = _ids(
        connection, action.c.id, action.c.workspace_id == ws, action.c.case_id.in_(plan.case_ids)
    )
    plan.line_result_ids = _ids(
        connection, result.c.id, result.c.workspace_id == ws, result.c.case_id.in_(plan.case_ids)
    )
    # A line-opinion request (H2) is shared by many invoices, so the request stays; but its cached
    # answer holds the deleted lines' values, so the cache row goes.
    opinion = _t("ai_line_opinion")
    opinion_requests = _ids(
        connection,
        opinion.c.ai_request_id,
        opinion.c.workspace_id == ws,
        sa.or_(
            opinion.c.recon_line_result_id.in_(plan.line_result_ids),
            opinion.c.invoice_line_id.in_(plan.line_ids),
            opinion.c.po_doc_line_id.in_(plan.line_ids),
        ),
    )
    shared = connection.execute(
        sa.select(request.c.ai_cache_id, request.c.cache_key).where(
            request.c.workspace_id == ws,
            request.c.id.in_(opinion_requests - plan.ai_request_ids),
        )
    ).all()
    plan.ai_cache_ids |= _ids(
        connection,
        cache.c.id,
        cache.c.workspace_id == ws,
        sa.or_(
            cache.c.id.in_({row.ai_cache_id for row in shared if row.ai_cache_id}),
            cache.c.cache_key.in_({row.cache_key for row in shared if row.cache_key}),
        ),
    )
    runs = _ids(connection, case.c.run_id, case.c.workspace_id == ws, case.c.id.in_(plan.case_ids))
    export = _t("export_file")
    plan.export_ids = _ids(
        connection,
        export.c.id,
        export.c.workspace_id == ws,
        sa.or_(
            export.c.run_id.in_(runs),
            export.c.included_run_ids.overlap(sa.cast(list(runs), export.c.included_run_ids.type))
            if runs
            else sa.false(),
        ),
    )

    ledger, opening = _t("po_line_ledger"), _t("opening_balance")
    plan.po_line_ledger_ids = _ids(
        connection,
        ledger.c.id,
        ledger.c.workspace_id == ws,
        sa.or_(
            ledger.c.po_document_id.in_(plan.document_ids),
            ledger.c.po_version_id.in_(plan.version_ids),
            ledger.c.po_doc_line_id.in_(plan.line_ids),
        ),
    )
    plan.opening_balance_ids = _ids(
        connection,
        opening.c.id,
        opening.c.workspace_id == ws,
        sa.or_(
            opening.c.source_file_id.in_(plan.file_ids),
            opening.c.po_document_id.in_(plan.document_ids),
        ),
    )

    # A document is affected when it loses a reconciliation case or one of its own (outgoing)
    # links. A PO that only loses an incoming link from a deleted invoice is not: the drain the
    # remove queues rebuilds its ledger, and nothing a person decided on it goes.
    plan.affected_document_ids = (
        _ids(connection, case.c.invoice_id, case.c.workspace_id == ws, case.c.id.in_(plan.case_ids))
        | _ids(
            connection,
            link.c.from_document_id,
            link.c.workspace_id == ws,
            link.c.id.in_(plan.link_ids),
        )
    ) - plan.document_ids

    plan.object_keys = {
        str(key)
        for key in connection.scalars(
            sa.select(source.c.object_key).where(
                source.c.workspace_id == ws, source.c.id.in_(plan.file_ids)
            )
        )
        if key
    } | {
        str(key)
        for key in connection.scalars(
            sa.select(export.c.object_key).where(
                export.c.workspace_id == ws, export.c.id.in_(plan.export_ids)
            )
        )
        if key
    }
    return plan


def check_can_purge(connection: Connection, plan: PurgePlan) -> None:
    """Refuse while work that writes to these rows is in flight."""

    ws = plan.workspace_id
    source, request, run = _t("source_file"), _t("ai_request"), _t("recon_run")
    if connection.scalar(
        sa.select(sa.func.count()).where(
            source.c.workspace_id == ws,
            source.c.id.in_(plan.file_ids),
            source.c.status == "parsing",
        )
    ):
        raise PurgeRefused("FILE_BUSY", "The file is being read. Try again when it has finished.")
    if connection.scalar(
        sa.select(sa.func.count()).where(
            request.c.workspace_id == ws,
            request.c.id.in_(plan.ai_request_ids),
            request.c.request_state.in_(("reserved", "sending")),
        )
    ):
        raise PurgeRefused(
            "AI_READING_BUSY", "The AI reader is working on this file. Try again shortly."
        )
    if connection.scalar(
        sa.select(sa.func.count()).where(
            run.c.workspace_id == ws, run.c.status.in_(("queued", "running"))
        )
    ):
        raise PurgeRefused(
            "RECONCILIATION_RUNNING",
            "A reconciliation run is in progress. Delete the file when it has finished.",
        )
    document = _t("document")
    if connection.scalar(
        sa.select(sa.func.count()).where(
            document.c.workspace_id == ws,
            document.c.id.in_(plan.kept_document_ids),
            document.c.current_version_id.in_(plan.version_ids),
        )
    ):
        # Only when another live file's version derives from this one: never re-point blindly.
        raise PurgeRefused(
            "DOCUMENT_SHARED",
            "Another file's copy of this document was built from this file. "
            "Remove that file first.",
        )


def describe_affected(connection: Connection, plan: PurgePlan) -> list[dict[str, Any]]:
    document = _t("document")
    rows = connection.execute(
        sa.select(document.c.id, document.c.doc_type, document.c.doc_no)
        .where(
            document.c.workspace_id == plan.workspace_id,
            document.c.id.in_(plan.affected_document_ids),
        )
        .order_by(document.c.doc_type, document.c.doc_no)
    ).mappings()
    return [
        {"document_id": str(row["id"]), "doc_type": str(row["doc_type"]), "doc_no": row["doc_no"]}
        for row in rows
    ]


def execute_plan(connection: Connection, plan: PurgePlan) -> dict[str, int]:
    """Delete every row in ``plan`` inside the caller's transaction; return rows per table."""

    ws = plan.workspace_id
    for table, column, set_name in NULLED_REFERENCES:
        ids = getattr(plan, set_name)
        if ids:
            target = _t(table)
            connection.execute(
                sa.update(target)
                .where(target.c.workspace_id == ws, target.c[column].in_(ids))
                .values({column: None})
            )
    if plan.export_ids:
        # A repeated export request must not be answered with the deleted export.
        idempotency = _t("idempotency_key")
        connection.execute(
            sa.delete(idempotency).where(
                idempotency.c.workspace_id == ws,
                idempotency.c.resource_type == "exports",
                idempotency.c.resource_id.in_(plan.export_ids),
            )
        )
    document = _t("document")
    if plan.document_ids:
        # document.current_version_id and document_version.document_id point at each other.
        connection.execute(
            sa.update(document)
            .where(document.c.workspace_id == ws, document.c.id.in_(plan.document_ids))
            .values(current_version_id=None)
        )
    deleted: dict[str, int] = {}
    for table, column, set_name in _DELETE_ORDER:
        ids = getattr(plan, set_name)
        if not ids:
            continue
        count = int(
            connection.scalar(
                sa.text("SELECT rb_purge_rows(:ws, :table, :column, CAST(:ids AS uuid[]))"),
                {"ws": ws, "table": table, "column": column, "ids": sorted(ids)},
            )
            or 0
        )
        if count:
            deleted[table] = deleted.get(table, 0) + count
    return deleted


def delete_objects(
    delete: Callable[[str], None], keys: Iterable[str], *, attempts: int = 3
) -> list[str]:
    """Delete stored objects after commit; return the keys that still failed."""

    failed: list[str] = []
    for key in sorted(keys):
        for attempt in range(1, attempts + 1):
            try:
                delete(key)
                break
            except Exception:  # noqa: BLE001 - any store error is retried, then reported
                if attempt == attempts:
                    LOGGER.warning("object delete failed", extra={"object_key": key})
                    failed.append(key)
    return failed


def _cli(argv: list[str] | None = None) -> int:
    """Purge files removed before b21. Dry run unless ``--apply``."""

    from reconbench_app.api.application import create_engine_and_store
    from reconbench_app.settings import Settings
    from reconbench_app.storage import S3ObjectStore

    parser = argparse.ArgumentParser(prog="python -m reconbench_app.purge")
    parser.add_argument("--workspace", type=UUID, required=True)
    parser.add_argument("--actor", type=UUID, required=True, help="app_user id for the audit row")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)

    settings = Settings()  # BaseSettings loads required values from env.
    engine, s3_client = create_engine_and_store(settings)
    store = S3ObjectStore(s3_client, settings.s3_bucket)
    source = _t("source_file")
    with engine.connect() as connection:
        removed = list(
            connection.scalars(
                sa.select(source.c.id).where(
                    source.c.workspace_id == args.workspace,
                    source.c.status == "removed",
                    source.c.parent_file_id.is_(None),
                )
            )
        )
    print(f"removed files to purge: {len(removed)}")
    leftover: list[str] = []
    for file_id in removed:
        with engine.begin() as connection:
            plan = build_plan(connection, args.workspace, file_id)
            print(file_id, plan.summary())
            if not args.apply:
                continue
            check_can_purge(connection, plan)
            deleted = execute_plan(connection, plan)
            _audit_cli_purge(connection, plan, deleted, args.actor)
        leftover += delete_objects(store.delete, plan.object_keys)
    if leftover:
        # The rows are already gone, so these keys exist nowhere else: keep this output.
        print(f"objects still to delete: {len(leftover)}")
        for key in leftover:
            print(f"  {key}")
    return 1 if leftover else 0


def _audit_cli_purge(
    connection: Connection, plan: PurgePlan, deleted: dict[str, int], actor_id: UUID
) -> None:
    from reconbench_app.audit import write_audit_event
    from reconbench_app.authorization import P0_EFFECTIVE_ROLE, ActorContext

    actor = ActorContext(plan.workspace_id, actor_id, P0_EFFECTIVE_ROLE)
    write_audit_event(
        connection,
        actor,
        action="file.purge",
        target_type="file",
        target_id=min(plan.file_ids),
        after_state=audit_state(plan, deleted),
        reason="removed before b21",
    )


def audit_state(plan: PurgePlan, deleted: dict[str, int]) -> dict[str, Any]:
    """IDs and counts only: never values read from the documents."""

    return {
        "file_ids": sorted(str(item) for item in plan.file_ids),
        "document_ids": sorted(str(item) for item in plan.document_ids),
        "affected_document_ids": sorted(str(item) for item in plan.affected_document_ids),
        "rows_deleted": deleted,
    }


if __name__ == "__main__":
    raise SystemExit(_cli())
