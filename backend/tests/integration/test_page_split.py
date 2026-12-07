"""A bundle PDF is split into documents only after a person answers (accuracy plan AC-3, D-9).

Synthetic data only: the PDF reader is replaced by a fake that returns documents
built from synthetic CSV/XML records, so no OCR and no real document is involved.
"""

from __future__ import annotations

from reconbench_core.extraction.pages import split_pages
from reconbench_core.parsers import parse
from reconbench_core.parsers.types import (
    ParserHints,
)
from reconbench_core.schema import DocType, Document, FileFormat
from tests.integration.test_ingestion import (
    _PO_CSV,
    ingestion_engine,  # noqa: F401 - shared module fixture
)


def _document(content: bytes, doc_type: DocType, file_format: FileFormat) -> Document:
    result = parse(content, ParserHints(file_format=file_format, doc_type=doc_type))
    assert result.success and len(result.documents) == 1
    return result.documents[0]


def _marked(document: Document, pages: list[int], index: int, state: str) -> Document:
    marker = {"pages": pages, "group": index, "groups": 3, "state": state}
    header = document.header.model_copy(
        update={"extras": {**document.header.extras, "page_split": marker}}
    )
    return document.model_copy(
        update={
            "header": header,
            "needs_verification": state != "confirmed" or document.needs_verification,
            "source_locator": f"layout:p{pages[0]}-{pages[-1]}",
        }
    )


def test_split_pages_helper_reads_the_marker() -> None:
    document = _marked(_document(_PO_CSV, DocType.PO, FileFormat.CSV), [4, 5], 2, "confirmed")
    assert split_pages(document) == (4, 5)
