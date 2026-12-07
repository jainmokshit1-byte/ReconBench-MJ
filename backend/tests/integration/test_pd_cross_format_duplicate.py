"""Disposable-database tests: the same PO/GRN read from another file is held, not doubled."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from reconbench_app.authorization import ActorContext
from reconbench_app.db.ids import new_id
from reconbench_app.db.metadata import metadata
from reconbench_app.ingestion import IngestionService
from reconbench_app.mapping_service import MappingService
from reconbench_app.reading_state import POSSIBLE_DUPLICATE
from reconbench_core.schema import (
    DocLine,
    DocType,
    Document,
    ExtractionMethod,
    FieldEvidence,
    FieldSource,
    FieldValue,
    GRNHeader,
    POHeader,
    UploadZone,
)
from sqlalchemy.engine import Engine
from tests.integration.test_pd_no_duplicates import _po, _setup
from tests.integration.test_phase4_task_411_413 import (
    _GSTIN,
    _VENDOR_NAME,
    _grn_csv,
    _upload_csv,
    scratch_engine,
)

__all__ = ["scratch_engine"]

_OTHER_GSTIN = "29ZZZCZ0008Z1ZP"


def _value(value: Any) -> FieldValue[Any]:
    return FieldValue(
        value=value,
        confidence=Decimal("0.90"),
        source=FieldSource.RULE,
        evidence=FieldEvidence(page=1, snippet="synthetic"),
    )


def _scanned(doc_type: DocType, number: str, *, gstin: str, name: str) -> Document:
    common: dict[str, Any] = {
        "doc_no": _value(number),
        "doc_date": _value(date(2026, 9, 1)),
        "vendor_name": _value(name),
        "vendor_gstin": _value(gstin),
        "grand_total": _value(Decimal("400.00")),
    }
    header = POHeader(**common) if doc_type is DocType.PO else GRNHeader(**common)
    return Document(
        header=header,
        lines=(
            DocLine(
                line_no=1,
                description=_value("Precision Widget PW-100"),
                quantity=_value(Decimal("4")),
                rate=_value(Decimal("100")),
                amount=_value(Decimal("400")),
            ),
        ),
        source_locator="pdf:synthetic:pages:1",
        needs_verification=True,
    )


def _read_scan(
    engine: Engine,
    service: IngestionService,
    actor: ActorContext,
    name: str,
    document: Document,
) -> tuple[str, UUID, UUID]:
    """Store a source file row and run the same upsert a PDF parse would."""

    sha = hashlib.sha256(name.encode()).hexdigest()
    source = metadata.tables["source_file"]
    with engine.begin() as connection:
        known = connection.scalar(
            sa.select(source.c.id).where(
                source.c.workspace_id == actor.workspace_id, source.c.sha256 == sha
            )
        )
        file_id = known or new_id()
        if known is None:
            connection.execute(
                sa.insert(source).values(
                    id=file_id,
                    workspace_id=actor.workspace_id,
                    sha256=sha,
                    display_name=name,
                    zone="po",
                    zone_uploaded="po",
                    format="pdf",
                    status="parsed",
                    size_bytes=128,
                    object_key=f"synthetic/{file_id}",
                    uploaded_by=actor.actor_id,
                )
            )
        outcome, document_id, _version = service._upsert_document(
            connection,
            workspace_id=actor.workspace_id,
            batch_id=None,
            file_id=file_id,
            actor_id=actor.actor_id,
            document=document,
            file_sha=sha,
            job_id=None,
            parser_version="synthetic",
            layout_signature="a" * 64,
            extraction_method=ExtractionMethod.PDF_TEXT,
            uom_aliases={},
            charge_keywords=(),
        )
    return outcome, document_id, file_id


def _open_warnings(engine: Engine, document_id: UUID) -> list[Any]:
    warning = metadata.tables["document_warning"]
    with engine.connect() as connection:
        return list(
            connection.execute(
                sa.select(warning.c.message, warning.c.level, warning.c.detail).where(
                    warning.c.document_id == document_id,
                    warning.c.code == POSSIBLE_DUPLICATE,
                    warning.c.resolved_at.is_(None),
                )
            )
        )


def _usable_ids(engine: Engine, workspace_id: UUID) -> set[UUID]:
    """The documents linking and the PO ledger load (mapping's current-document load)."""

    with engine.connect() as connection:
        rows = MappingService(engine)._load_current(connection, workspace_id)[0]
    return {UUID(str(row["document_id"])) for row in rows}


def _document_of(engine: Engine, file_id: UUID) -> UUID:
    version = metadata.tables["document_version"]
    with engine.connect() as connection:
        return UUID(
            str(
                connection.scalar(
                    sa.select(version.c.document_id).where(version.c.source_file_id == file_id)
                )
            )
        )


def _first_po(engine: Engine, tmp_path: Any, label: str) -> tuple[Any, ...]:
    actor, ingestion, batch_id = _setup(engine, label, tmp_path)
    file_id = _upload_csv(
        ingestion,
        actor,
        batch_id,
        zone=UploadZone.PO,
        display_name="tally-po.csv",
        content=_po("PO-X-1", date(2026, 9, 1)),
        job_base=100,
    )
    return actor, ingestion, file_id, _document_of(engine, file_id)


def test_scanned_copy_of_an_imported_po_is_held_and_warned(
    scratch_engine: Engine, tmp_path: Any
) -> None:
    engine = scratch_engine
    actor, ingestion, _file_id, first = _first_po(engine, tmp_path, "xf-hold")
    outcome, second, _scan = _read_scan(
        engine,
        ingestion,
        actor,
        "scan-po.pdf",
        _scanned(DocType.PO, "PO-X-1", gstin=_GSTIN, name=_VENDOR_NAME),
    )
    assert outcome == "new" and second != first
    warnings = _open_warnings(engine, second)
    assert len(warnings) == 1 and warnings[0].level == "warning"
    assert "PO-X-1" in warnings[0].message and "tally-po.csv" in warnings[0].message
    assert _open_warnings(engine, first) == []
    # Neither linking nor the PO ledger sees the second copy.
    assert _usable_ids(engine, actor.workspace_id) == {first}
    # Read again from the same file: still one document and one warning.
    again = _read_scan(
        engine,
        ingestion,
        actor,
        "scan-po.pdf",
        _scanned(DocType.PO, "PO-X-1", gstin=_GSTIN, name=_VENDOR_NAME),
    )
    assert len(_open_warnings(engine, again[1])) <= 1


def test_removing_the_older_copy_releases_the_held_one(
    scratch_engine: Engine, tmp_path: Any
) -> None:
    engine = scratch_engine
    actor, ingestion, first_file, first = _first_po(engine, tmp_path, "xf-older")
    _outcome, second, _scan = _read_scan(
        engine,
        ingestion,
        actor,
        "scan-po.pdf",
        _scanned(DocType.PO, "PO-X-1", gstin=_GSTIN, name=_VENDOR_NAME),
    )
    assert _usable_ids(engine, actor.workspace_id) == {first}
    ingestion.remove_file(actor, first_file)
    assert _open_warnings(engine, second) == []
    assert _usable_ids(engine, actor.workspace_id) == {second}


def test_removing_the_newer_copy_leaves_the_older_one_in_use(
    scratch_engine: Engine, tmp_path: Any
) -> None:
    engine = scratch_engine
    actor, ingestion, _first_file, first = _first_po(engine, tmp_path, "xf-newer")
    _outcome, second, scan_file = _read_scan(
        engine,
        ingestion,
        actor,
        "scan-po.pdf",
        _scanned(DocType.PO, "PO-X-1", gstin=_GSTIN, name=_VENDOR_NAME),
    )
    ingestion.remove_file(actor, scan_file)
    assert _open_warnings(engine, first) == []
    assert _usable_ids(engine, actor.workspace_id) == {first}
    assert second not in _usable_ids(engine, actor.workspace_id)


def test_same_number_from_another_supplier_is_not_held(
    scratch_engine: Engine, tmp_path: Any
) -> None:
    engine = scratch_engine
    actor, ingestion, _file_id, first = _first_po(engine, tmp_path, "xf-vendor")
    outcome, second, _scan = _read_scan(
        engine,
        ingestion,
        actor,
        "scan-other.pdf",
        _scanned(DocType.PO, "PO-X-1", gstin=_OTHER_GSTIN, name="Synthetic Other Traders"),
    )
    assert outcome == "new"
    assert _open_warnings(engine, second) == []
    assert _usable_ids(engine, actor.workspace_id) == {first, second}


def test_scanned_grn_repeating_an_imported_grn_is_held(
    scratch_engine: Engine, tmp_path: Any
) -> None:
    engine = scratch_engine
    actor, ingestion, batch_id = _setup(engine, "xf-grn", tmp_path)
    file_id = _upload_csv(
        ingestion,
        actor,
        batch_id,
        zone=UploadZone.GRN,
        display_name="tally-grn.csv",
        content=_grn_csv("GRN-X-1", date(2026, 9, 2), "PO-X-1"),
        job_base=100,
        mapping={"PO Ref": "po_refs", "GRN No": "doc_no", "GRN Date": "doc_date"},
    )
    first = _document_of(engine, file_id)
    _outcome, second, _scan = _read_scan(
        engine,
        ingestion,
        actor,
        "scan-grn.pdf",
        _scanned(DocType.GRN, "GRN-X-1", gstin=_GSTIN, name=_VENDOR_NAME),
    )
    assert len(_open_warnings(engine, second)) == 1
    assert second not in _usable_ids(engine, actor.workspace_id)
    assert first in _usable_ids(engine, actor.workspace_id)
