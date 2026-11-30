"""One-off backfill for D-016: verify, as a system check, the AI values of documents read
before the rule existed, where the OCR reading of the same file read the same value.

New AI readings get this automatically (``ai/consensus.py``). Dry run by default: counts
only, nothing written. ``--apply`` writes one ``system_check`` evidence row per value, the
same row the automatic step writes. Afterwards run a new Reconciliation so mapping and
cases see the verified values. Prints counts only, never values.

    uv run --project backend python scripts/auto_verify_agreeing.py [--workspace UUID] [--apply]
"""

from __future__ import annotations

import argparse
from uuid import UUID

import sqlalchemy as sa
from reconbench_app.db.ids import new_id
from reconbench_app.db.metadata import metadata
from reconbench_app.ingestion import (
    _LINKER_OWNED_FIELDS,
    _NUMBER_FIELDS,
    _ai_values,
    _latest_evidence,
    _merge_key,
    auto_verify_agreeing_ai_values,
)
from reconbench_core.extraction.merge import CROSS_CHECK_KEY
from reconbench_core.extraction.values import has_lookalike
from reconbench_core.schema import FieldVerification


def undo_unproven(
    connection: sa.Connection, workspace_id: UUID, document_id: UUID
) -> int:
    """Supersede earlier D-016 system checks the merge verdict does not back (review fix:
    values were once compared by equal line numbers). Evidence is append-only, so a newer
    ``none`` row is written; the value stays as read."""

    document = metadata.tables["document"]
    version_table = metadata.tables["document_version"]
    line_table = metadata.tables["doc_line"]
    evidence_table = metadata.tables["field_evidence"]
    version_id = connection.scalar(
        sa.select(document.c.current_version_id).where(
            document.c.workspace_id == workspace_id, document.c.id == document_id
        )
    )
    if version_id is None:
        return 0
    version = (
        connection.execute(
            sa.select(version_table).where(version_table.c.id == version_id)
        )
        .mappings()
        .one()
    )
    lines = (
        connection.execute(
            sa.select(line_table.c.id, line_table.c.line_no).where(
                line_table.c.document_version_id == version_id
            )
        )
        .mappings()
        .all()
    )
    ids = [row["id"] for row in lines]
    evidences = (
        connection.execute(
            sa.select(*evidence_table.c).where(
                evidence_table.c.workspace_id == workspace_id,
                sa.or_(
                    evidence_table.c.document_version_id == version_id,
                    evidence_table.c.doc_line_id.in_(ids) if ids else sa.false(),
                ),
            )
        )
        .mappings()
        .all()
    )
    header = (
        ((version["extras"] or {}).get("header") or {}) if version["extras"] else {}
    )
    agreed = {
        str(entry.get("field"))
        for entry in header.get(CROSS_CHECK_KEY, ())
        if isinstance(entry, dict) and entry.get("outcome") == "agree"
    }
    latest = _latest_evidence(evidences)
    undone = 0
    for item in _ai_values(
        connection,
        workspace_id,
        document_id=document_id,
        version=version,
        lines=lines,
        evidences=evidences,
    ):
        owner = (
            (version_id, None) if item["line_id"] is None else (None, item["line_id"])
        )
        row = latest[(*owner, item["field_name"])]
        if (
            row["verification"] != FieldVerification.SYSTEM_CHECK.value
            or row["verified_by"]
        ):
            continue
        backed = (
            _merge_key(item) in agreed
            and item["field_name"] not in _LINKER_OWNED_FIELDS
            and not (
                item["field_name"] in _NUMBER_FIELDS
                and has_lookalike(str(item["value_text"] or ""))
            )
        )
        if backed:
            continue
        copy = dict(row)
        copy.update(
            id=new_id(),
            verification=FieldVerification.NONE.value,
            verified_by=None,
            verified_at=None,
        )
        copy.pop("created_at", None)
        connection.execute(sa.insert(evidence_table).values(**copy))
        undone += 1
    return undone


from reconbench_app.settings import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", type=UUID, default=None)
    parser.add_argument(
        "--apply", action="store_true", help="write; without it a dry run"
    )
    arguments = parser.parse_args(argv)

    document = metadata.tables["document"]
    engine = sa.create_engine(Settings().database_url, pool_pre_ping=True)
    query = sa.select(document.c.workspace_id, document.c.id).where(
        document.c.withdrawn_at.is_(None), document.c.current_version_id.is_not(None)
    )
    if arguments.workspace is not None:
        query = query.where(document.c.workspace_id == arguments.workspace)
    documents = values = undone = 0
    with engine.connect() as connection:
        targets = connection.execute(query).all()
    for workspace_id, document_id in targets:
        with engine.begin() as connection:
            undone += undo_unproven(connection, workspace_id, document_id)
            count = auto_verify_agreeing_ai_values(
                connection, workspace_id, document_id
            )
            if not arguments.apply:
                connection.rollback()
        documents += bool(count)
        values += count
    mode = "applied" if arguments.apply else "dry run (nothing written)"
    print(
        f"D-016 backfill, {mode}: {undone} earlier check(s) without the merge's agreement "
        f"undone; {values} value(s) on {documents} document(s) verified."
    )
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
