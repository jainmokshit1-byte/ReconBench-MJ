"""A person's confirmed link survives "Read again with AI" and the relink (scratch database).

Kept apart from ``test_reread_ai.py``: the scratch-database fixture clones the test database
and refuses one with open sessions. Synthetic documents only; no provider is called.
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID, uuid4

import sqlalchemy as sa
from reconbench_app.db.metadata import metadata
from reconbench_app.ingestion import IngestionService
from reconbench_app.mapping_service import MappingService
from sqlalchemy.engine import Engine
from tests.integration.test_flow_three_way_match import _document_id, _match_and_run, _upload_set
from tests.integration.test_pd4d_verify_ai_values import _copy_version
from tests.integration.test_phase4_task_411_413 import scratch_engine

__all__ = ["scratch_engine"]

DOCUMENTS = metadata.tables["document"]
VERSIONS = metadata.tables["document_version"]


def _row(engine: Engine, table: sa.Table, row_id: UUID) -> dict:  # type: ignore[type-arg]
    with engine.connect() as connection:
        return dict(
            connection.execute(sa.select(table).where(table.c.id == row_id)).mappings().one()
        )


def _current(engine: Engine, document_id: UUID) -> UUID:
    with engine.connect() as connection:
        return connection.scalar(
            sa.select(DOCUMENTS.c.current_version_id).where(DOCUMENTS.c.id == document_id)
        )  # type: ignore[return-value]


def _add_version(engine: Engine, source_id: UUID, **changes: object) -> UUID:
    with engine.begin() as connection:
        row = dict(
            connection.execute(sa.select(VERSIONS).where(VERSIONS.c.id == source_id))
            .mappings()
            .one()
        )
        latest = connection.scalar(
            sa.select(sa.func.max(VERSIONS.c.seq)).where(
                VERSIONS.c.document_id == row["document_id"]
            )
        )
        new_version = uuid4()
        row.update(id=new_version, seq=int(latest) + 1, content_hash=uuid4().hex * 2, **changes)
        row.pop("created_at")
        connection.execute(sa.insert(VERSIONS).values(**row))
    return new_version


def test_a_persons_confirmed_link_survives_a_re_read_and_the_relink(
    scratch_engine: Engine, tmp_path: Path
) -> None:
    """The link belongs to the document, not to a version: a re-read leaves it alone."""

    actor, _ingestion, invoice_id, _queue = _upload_set(scratch_engine, tmp_path, "reread-link")
    # A scan as the app holds it: the rules (OCR) version, and the AI version made from it.
    _copy_version(scratch_engine, invoice_id, method="pdf_ocr", ai=False)
    base_id = _current(scratch_engine, invoice_id)
    ai_id = _add_version(
        scratch_engine,
        base_id,
        extraction_method="ai_first",
        reading_method="ai",
        derived_from_version_id=base_id,
    )
    with scratch_engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == invoice_id)
            .values(current_version_id=ai_id)
        )
    _match_and_run(scratch_engine, actor)
    mapping = MappingService(scratch_engine)
    [link] = [
        item
        for item in mapping.list_links(actor.workspace_id, source_document_id=invoice_id)
        if item["link_type"] == "inv_po"
    ]
    confirmed = mapping.edit_link(
        actor, link["id"], action="confirm", expected_version=link["version_no"]
    )
    assert confirmed is not None and confirmed["state"] == "confirmed"

    # What "Read again with AI" does to the document, then the new AI version and the relink.
    base = _row(scratch_engine, VERSIONS, base_id)
    with scratch_engine.begin() as connection:
        IngestionService._point_document_at_version(
            connection, actor.workspace_id, invoice_id, base
        )
    assert _current(scratch_engine, invoice_id) == base_id
    second_ai = _add_version(scratch_engine, ai_id, derived_from_version_id=base_id)
    with scratch_engine.begin() as connection:
        connection.execute(
            sa.update(DOCUMENTS)
            .where(DOCUMENTS.c.id == invoice_id)
            .values(current_version_id=second_ai)
        )
    mapping.resolve_workspace(actor.workspace_id)

    [after] = [
        item
        for item in mapping.list_links(actor.workspace_id, source_document_id=invoice_id)
        if item["link_type"] == "inv_po"
    ]
    assert after["state"] == "confirmed"  # a relink may write a new row; the decision stays
    assert after["to_document_id"] == _document_id(scratch_engine, actor, "po")
