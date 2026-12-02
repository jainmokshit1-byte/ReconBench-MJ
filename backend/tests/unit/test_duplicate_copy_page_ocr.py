"""A printed duplicate copy page does not double the lines of the rules (OCR) reading.

The same decision as the AI reading (``extraction/copy_pages.py``). Synthetic values only.
"""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.extraction.extract import extract_document
from reconbench_core.extraction.layout import DocumentLayout, PageLayout, PageSource, Word
from reconbench_core.extraction.merge import merge_readings
from reconbench_core.extraction.vision import (
    SentPage,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
)
from reconbench_core.schema import DocType, ReasonCode


def _row(y: int, *cells: tuple[int, str]) -> list[Word]:
    words: list[Word] = []
    for x, text in cells:
        x0 = x
        for part in text.split(" "):
            words.append(Word(part, x0, y, x0 + len(part) * 14, y + 26, 100))
            x0 += len(part) * 14 + 12
    return words


def _page_rows(
    *, number: str = "SYN-26-001", qty: str = "2 Nos", amount: str = "1,000.00"
) -> list[list[Word]]:
    return [
        _row(100, (900, "TAX INVOICE")),
        _row(200, (150, "Synthetic Traders Pvt Ltd"), (1500, "Invoice No."), (1900, "Dated")),
        _row(250, (1500, number), (1900, "05/08/2026")),
        _row(
            700,
            (150, "Sl"),
            (440, "Description of Goods"),
            (1300, "HSN/SAC"),
            (1550, "Quantity"),
            (1780, "Rate per"),
            (2070, "Amount"),
        ),
        _row(
            780,
            (150, "1"),
            (440, "Junction Box"),
            (1300, "85369090"),
            (1548, qty),
            (1780, "500.00 Nos"),
            (2070, amount),
        ),
        _row(860, (440, "OUTPUT CGST"), (1780, "9 %"), (2070, "90.00")),
        _row(920, (440, "OUTPUT SGST"), (1780, "9 %"), (2070, "90.00")),
        _row(1000, (440, "Total"), (1548, "2 Nos"), (2070, "1,180.00")),
    ]


def _layout(*pages: list[list[Word]]) -> DocumentLayout:
    built = tuple(
        PageLayout(number, 2480, 3505, tuple(w for row in rows for w in row), PageSource.OCR)
        for number, rows in enumerate(pages, start=1)
    )
    return DocumentLayout(built, len(built))


def _extract(*pages: list[list[Word]]):  # type: ignore[no-untyped-def]
    extraction = extract_document(_layout(*pages), doc_type=DocType.INVOICE)
    assert extraction is not None
    return extraction


def test_one_page_has_one_line() -> None:
    assert len(_extract(_page_rows()).document.lines) == 1


def test_exact_copy_page_gives_one_line_and_a_warning() -> None:
    extraction = _extract(_page_rows(), _page_rows())
    assert len(extraction.document.lines) == 1
    assert [line.line_no for line in extraction.document.lines] == [1]
    assert "DUPLICATE_COPY_PAGE" in {warning.code for warning in extraction.warnings}


def test_copy_with_a_different_amount_is_kept() -> None:
    extraction = _extract(_page_rows(), _page_rows(amount="1,001.00"))
    assert len(extraction.document.lines) == 2
    assert "DUPLICATE_COPY_PAGE" not in {warning.code for warning in extraction.warnings}


def test_same_lines_under_another_document_number_are_kept() -> None:
    extraction = _extract(_page_rows(), _page_rows(number="SYN-26-009"))
    assert len(extraction.document.lines) == 2


def test_merge_with_the_ai_reading_has_no_missing_lines_flag() -> None:
    extraction = _extract(_page_rows(), _page_rows())
    box = (100, 100, 120, 300)
    fields = tuple(
        VisionField(name, text, page, box)
        for page in (1, 2)
        for name, text in (
            ("doc_no", "SYN-26-001"),
            ("doc_date", "05/08/2026"),
            ("grand_total", "1180.00"),
            ("taxable_total", "1000.00"),
        )
    )
    cells = {
        "description": "Junction Box",
        "hsn_sac": "85369090",
        "quantity": "2",
        "rate": "500.00",
        "amount": "1000.00",
    }
    reading = VisionReading(
        "invoice",
        fields=fields,
        lines=(VisionLine(1, box, cells), VisionLine(2, box, cells)),
    )
    check = check_reading(reading, pages={1: SentPage(1), 2: SentPage(2)}, ocr=extraction.document)
    assert len(check.lines) == 1
    merged = merge_readings(extraction.document, check)
    assert ReasonCode.AI_LINES_MISSING not in merged.document.reason_codes
    assert all(item.outcome != "ocr_only_line" for item in merged.cross_checks)
    assert len(merged.document.lines) == 1
    assert merged.document.lines[0].amount is not None
    assert Decimal(str(merged.document.lines[0].amount.value)) == Decimal("1000.00")
