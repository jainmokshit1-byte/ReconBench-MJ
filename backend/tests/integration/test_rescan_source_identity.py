"""A re-parse of the same stored file after a parser change is a new version, not a copy.

Same file bytes + same source locator + same page images = the same source document, even
when the content fingerprint moved (a junk line left out by the new parser).
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from reconbench_app.db.ids import new_id
from reconbench_app.db.metadata import metadata
from reconbench_app.document_identity import content_fingerprint
from reconbench_app.ingestion import PARSER_VERSION, IngestionService
from reconbench_app.storage import LocalObjectStore
from reconbench_core.parsers.types import PageImageHash
from reconbench_core.schema import (
    DocLine,
    DocType,
    Document,
    ExtractionMethod,
    FieldEvidence,
    FieldOrigin,
    FieldSource,
    FieldValue,
    FieldVerification,
    InvoiceHeader,
)
from sqlalchemy.engine import Engine
from tests.integration.test_ingestion import _FakeQueue, _seed_workspace, ingestion_engine

__all__ = ["ingestion_engine"]

AMOUNTS_V1 = ("100.00", "50.00", "5.00")
_LOCATOR = "layout"
_HASHES = (PageImageHash(page=1, value="0123456789abcdef"),)


def _value(value: Any) -> FieldValue[Any]:
    return FieldValue(
        value=value,
        confidence=Decimal("0.80"),
        source=FieldSource.RULE,
        evidence=FieldEvidence(page=1, snippet="synthetic identity value"),
        origin=FieldOrigin.OCR,
        verification=FieldVerification.NONE,
    )


def _invoice(amounts: tuple[str, ...]) -> Document:
    total = sum((Decimal(item) for item in amounts), Decimal("0"))
    return Document(
        header=InvoiceHeader(
            doc_type=DocType.INVOICE,
            doc_no=_value("INV-SYN-ID-001"),
            doc_date=_value(date(2026, 4, 1)),
            vendor_name=_value("Synthetic Identity Supplier"),
            grand_total=_value(total),
        ),
        lines=tuple(
            DocLine(
                line_no=index,
                description=_value(f"Synthetic item {index}"),
                quantity=_value(Decimal("1")),
                rate=_value(Decimal(amount)),
                amount=_value(Decimal(amount)),
            )
            for index, amount in enumerate(amounts, start=1)
        ),
        source_locator=_LOCATOR,
        needs_verification=True,
    )


class _Harness:
    """One synthetic workspace; each ``add_file`` is a stored source file."""

    def __init__(self, engine: Engine, tmp_path: Path) -> None:
        self.engine = engine
        self.workspace_id, self.user_id = _seed_workspace(engine)
        self.service = IngestionService(
            engine, LocalObjectStore(tmp_path / "objects"), _FakeQueue()
        )
        self.file_id, self.file_sha = self.add_file("synthetic-identity")

    def add_file(self, label: str) -> tuple[UUID, str]:
        file_id = new_id()
        file_sha = hashlib.sha256(f"{label}-{file_id}".encode()).hexdigest()
        with self.engine.begin() as connection:
            connection.execute(
                sa.insert(metadata.tables["source_file"]).values(
                    id=file_id,
                    workspace_id=self.workspace_id,
                    sha256=file_sha,
                    display_name=f"{label}.pdf",
                    zone="invoice",
                    zone_uploaded="invoice",
                    format="pdf",
                    status="parsed",
                    size_bytes=128,
                    object_key=f"synthetic/{file_id}",
                    uploaded_by=self.user_id,
                )
            )
        return file_id, file_sha

    def upsert(
        self,
        amounts: tuple[str, ...],
        *,
        file: tuple[UUID, str] | None = None,
    ) -> tuple[str, UUID, UUID | None]:
        file_id, file_sha = file or (self.file_id, self.file_sha)
        with self.engine.begin() as connection:
            return self.service._upsert_document(
                connection,
                workspace_id=self.workspace_id,
                batch_id=None,
                file_id=file_id,
                actor_id=self.user_id,
                document=_invoice(amounts),
                file_sha=file_sha,
                page_hashes=_HASHES,
                job_id=None,
                parser_version=PARSER_VERSION,
                layout_signature="a" * 64,
                extraction_method=ExtractionMethod.PDF_OCR,
                uom_aliases={},
                charge_keywords=(),
            )

    def documents(self) -> list[Any]:
        table = metadata.tables["document"]
        with self.engine.connect() as connection:
            return list(
                connection.execute(
                    sa.select(table.c.id, table.c.withdrawn_at).where(
                        table.c.workspace_id == self.workspace_id
                    )
                ).all()
            )

    def version_count(self, document_id: UUID) -> int:
        table = metadata.tables["document_version"]
        with self.engine.connect() as connection:
            return int(
                connection.scalar(
                    sa.select(sa.func.count()).where(table.c.document_id == document_id)
                )
                or 0
            )


def test_reparse_with_a_line_left_out_is_a_version_of_the_same_document(
    ingestion_engine: Engine, tmp_path: Path
) -> None:
    harness = _Harness(ingestion_engine, tmp_path)
    first = harness.upsert(("100.00", "50.00", "5.00"))
    assert first[0] == "new"
    # The new parser leaves out the junk third line: the content fingerprint changes.
    second = harness.upsert(("100.00", "50.00"))
    assert second[0] not in {"new", "held"}
    assert second[1] == first[1]
    docs = harness.documents()
    assert len(docs) == 1 and docs[0].withdrawn_at is None
    assert harness.version_count(first[1]) == 2


def test_the_active_candidate_gets_the_version_when_another_is_withdrawn(
    ingestion_engine: Engine, tmp_path: Path
) -> None:
    harness = _Harness(ingestion_engine, tmp_path)
    first = harness.upsert(AMOUNTS_V1)
    withdrawn_id, withdrawn_version = new_id(), new_id()
    with ingestion_engine.begin() as connection:
        connection.execute(
            sa.insert(metadata.tables["document"]).values(
                id=withdrawn_id,
                workspace_id=harness.workspace_id,
                doc_type="invoice",
                natural_key=hashlib.sha256(withdrawn_id.bytes).hexdigest(),
                doc_no="INV-SYN-ID-001",
                withdrawn_at=datetime(2026, 11, 1, tzinfo=UTC),
            )
        )
        connection.execute(
            sa.insert(metadata.tables["document_version"]).values(
                id=withdrawn_version,
                workspace_id=harness.workspace_id,
                document_id=withdrawn_id,
                seq=1,
                content_hash=hashlib.sha256(b"withdrawn").hexdigest(),
                extraction_method="pdf_ocr",
                reading_method="rules",
                needs_verification=True,
                source_file_id=harness.file_id,
                parser_version=PARSER_VERSION,
                created_by=harness.user_id,
            )
        )
        connection.execute(
            sa.insert(metadata.tables["document_identity"]).values(
                workspace_id=harness.workspace_id,
                document_version_id=withdrawn_version,
                source_sha256=harness.file_sha,
                source_locator=_LOCATOR,
                page_hashes=[item.value for item in _HASHES],
                content_fingerprint=content_fingerprint(_invoice(AMOUNTS_V1)),
            )
        )
    # Same content again: the exact match finds both the live and the withdrawn document.
    second = harness.upsert(AMOUNTS_V1)
    assert second[0] not in {"new", "held"}
    assert second[1] == first[1]
    assert len([row for row in harness.documents() if row.withdrawn_at is None]) == 1


def test_active_document_of_the_file_beats_a_withdrawn_exact_match(
    ingestion_engine: Engine, tmp_path: Path
) -> None:
    harness = _Harness(ingestion_engine, tmp_path)
    amounts_b = ("100.00", "50.00")
    first = harness.upsert(AMOUNTS_V1)  # document A, active, fingerprint fA
    withdrawn_id, withdrawn_version = new_id(), new_id()
    with ingestion_engine.begin() as connection:
        connection.execute(
            sa.insert(metadata.tables["document"]).values(
                id=withdrawn_id,
                workspace_id=harness.workspace_id,
                doc_type="invoice",
                natural_key=hashlib.sha256(withdrawn_id.bytes).hexdigest(),
                doc_no="INV-SYN-ID-001",
                withdrawn_at=datetime(2026, 11, 1, tzinfo=UTC),
            )
        )
        connection.execute(
            sa.insert(metadata.tables["document_version"]).values(
                id=withdrawn_version,
                workspace_id=harness.workspace_id,
                document_id=withdrawn_id,
                seq=1,
                content_hash=hashlib.sha256(b"withdrawn-b").hexdigest(),
                extraction_method="pdf_ocr",
                reading_method="rules",
                needs_verification=True,
                source_file_id=harness.file_id,
                parser_version=PARSER_VERSION,
                created_by=harness.user_id,
            )
        )
        connection.execute(
            sa.insert(metadata.tables["document_identity"]).values(
                workspace_id=harness.workspace_id,
                document_version_id=withdrawn_version,
                source_sha256=harness.file_sha,
                source_locator=_LOCATOR,
                page_hashes=[item.value for item in _HASHES],
                content_fingerprint=content_fingerprint(_invoice(amounts_b)),
            )
        )
    # Re-parse gives fingerprint fB: the exact match finds only withdrawn B.
    second = harness.upsert(amounts_b)
    assert second[0] not in {"new", "held"}
    assert second[1] == first[1]
    by_id = {row.id: row.withdrawn_at for row in harness.documents()}
    assert by_id[first[1]] is None
    assert by_id[withdrawn_id] is not None
    assert harness.version_count(first[1]) == 2


def test_a_different_file_is_not_matched_by_the_source_rule(
    ingestion_engine: Engine, tmp_path: Path
) -> None:
    harness = _Harness(ingestion_engine, tmp_path)
    first = harness.upsert(("100.00", "50.00", "5.00"))
    other = harness.add_file("another-file")
    # Other bytes and changed content: the source rule must not claim it. The duplicate
    # gate or a new document decides, as before.
    second = harness.upsert(("100.00", "50.00"), file=other)
    assert second[0] == "held" or second[1] != first[1]
    assert harness.version_count(first[1]) == 1
