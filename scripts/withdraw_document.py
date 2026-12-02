"""One-off repair: withdraw ONE duplicate invoice whose source file has another active document.

Withdraws the document the way a removed source file does (``IngestionService._settle_documents``
with no live version): no current version, ``withdrawn_at`` set, ``version`` + 1, a ``gated``
processing event, and the copies held against it released. Dry run by default: everything runs
in one transaction that is rolled back; ``--apply`` commits it. Prints ids only, never content.

Refuses (exit 1) when the document is missing, already withdrawn, not an invoice, or when no
other ACTIVE document shares a source file with it.

    uv run --project backend python scripts/withdraw_document.py \
        --workspace-id UUID --document-id UUID --reason "text" [--actor-id UUID] [--apply]

Needs RB_DATABASE_URL. Afterwards run a new Reconciliation (the follow-up jobs are not queued
from here).
"""

from __future__ import annotations

import argparse
import os
from uuid import UUID

import sqlalchemy as sa
from reconbench_app.db.metadata import metadata
from reconbench_app.duplicates import release_held_copies
from reconbench_app.ingestion import _event


class WithdrawRefused(Exception):
    """The document must not be withdrawn by this script."""


def withdraw_document(
    connection: sa.Connection,
    *,
    workspace_id: UUID,
    document_id: UUID,
    actor_id: UUID | None,
    reason: str,
) -> dict[str, object]:
    """Withdraw the document inside the caller's transaction; returns ids and counts."""

    document = metadata.tables["document"]
    version = metadata.tables["document_version"]
    row = (
        connection.execute(
            sa.select(document)
            .where(
                document.c.workspace_id == workspace_id, document.c.id == document_id
            )
            .with_for_update()
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise WithdrawRefused("document not found in this workspace")
    if row["withdrawn_at"] is not None:
        raise WithdrawRefused("document is already withdrawn")
    if row["doc_type"] != "invoice":
        raise WithdrawRefused("document is not an invoice")
    source_files = {
        file_id
        for file_id in connection.scalars(
            sa.select(version.c.source_file_id).where(
                version.c.workspace_id == workspace_id,
                version.c.document_id == document_id,
                version.c.source_file_id.is_not(None),
            )
        )
    }
    other_active = (
        connection.scalar(
            sa.select(sa.func.count(sa.distinct(document.c.id)))
            .select_from(document.join(version, version.c.document_id == document.c.id))
            .where(
                document.c.workspace_id == workspace_id,
                document.c.id != document_id,
                document.c.withdrawn_at.is_(None),
                version.c.source_file_id.in_(source_files)
                if source_files
                else sa.false(),
            )
        )
        or 0
    )
    if not other_active:
        raise WithdrawRefused(
            "no other active document shares a source file with this one; not a duplicate"
        )
    current_version_id = row["current_version_id"]
    event_file_id = (
        connection.scalar(
            sa.select(version.c.source_file_id).where(
                version.c.id == current_version_id
            )
        )
        if current_version_id is not None
        else None
    )
    if event_file_id is None:
        event_file_id = min(source_files, key=str)
    connection.execute(
        sa.update(document)
        .where(document.c.id == document_id, document.c.workspace_id == workspace_id)
        .values(
            current_version_id=None,
            withdrawn_at=sa.func.now(),
            withdrawn_by=actor_id,
            updated_at=sa.func.now(),
            input_seq=document.c.input_seq + (1 if row["doc_type"] == "po" else 0),
            version=document.c.version + 1,
        )
    )
    _event(
        connection,
        workspace_id=workspace_id,
        file_id=event_file_id,
        document_id=document_id,
        document_version_id=current_version_id,
        stage="gated",
        outcome="warn",
        detail={
            "document_withdrawn": True,
            "current_version_id": None,
            "withdrawn_by_script": "withdraw_document",
            "reason": reason,
        },
    )
    released = release_held_copies(
        connection, workspace_id=workspace_id, removed_document_ids=[document_id]
    )
    return {
        "document_id": document_id,
        "source_files": len(source_files),
        "other_active_documents": int(other_active),
        "released_copies": [str(item[0]) for item in released],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace-id", type=UUID, required=True)
    parser.add_argument("--document-id", type=UUID, required=True)
    parser.add_argument("--actor-id", type=UUID, default=None)
    parser.add_argument(
        "--reason", required=True, help="why it is withdrawn (stored in the event)"
    )
    parser.add_argument(
        "--apply", action="store_true", help="write; without it a dry run"
    )
    arguments = parser.parse_args(argv)
    if not arguments.reason.strip():
        parser.error("--reason must not be empty")

    url = os.environ.get("RB_DATABASE_URL")
    if not url:
        parser.error("RB_DATABASE_URL is required")
    engine = sa.create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            try:
                result = withdraw_document(
                    connection,
                    workspace_id=arguments.workspace_id,
                    document_id=arguments.document_id,
                    actor_id=arguments.actor_id,
                    reason=arguments.reason.strip(),
                )
            except WithdrawRefused as refusal:
                connection.rollback()
                print(f"refused: {refusal}")
                return 1
            if arguments.apply:
                connection.commit()
            else:
                connection.rollback()
    finally:
        engine.dispose()
    mode = "applied" if arguments.apply else "dry run (nothing written)"
    print(f"withdraw document {result['document_id']}, {mode}:")
    print(f"  source files: {result['source_files']}")
    print(f"  other active documents on them: {result['other_active_documents']}")
    print(f"  held copies released: {result['released_copies']}")
    print(
        "Follow-up (not queued from here): run a new Reconciliation; released copies, if any, "
        "need a vendor/link re-read."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
