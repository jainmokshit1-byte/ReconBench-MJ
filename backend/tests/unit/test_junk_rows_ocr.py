"""Group/subtotal rows and bank-footer rows are not item lines in the rules (OCR) reading.

The same decision as the AI reading (``extraction/junk_rows.py``). Synthetic values only.
"""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.extraction.extract import extract_document
from reconbench_core.extraction.junk_rows import JunkLine, junk_rows
from reconbench_core.extraction.layout import DocumentLayout, PageLayout, PageSource, Word
from reconbench_core.extraction.merge import merge_readings
from reconbench_core.extraction.vision import (
    SentPage,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
)
from reconbench_core.normalize import classify_line_type
from reconbench_core.schema import DocType, ReasonCode


def _row(y: int, *cells: tuple[int, str]) -> list[Word]:
    words: list[Word] = []
    for x, text in cells:
        x0 = x
        for part in text.split(" "):
            words.append(Word(part, x0, y, x0 + len(part) * 14, y + 26, 100))
            x0 += len(part) * 14 + 12
    return words


HEAD = [
    _row(100, (900, "TAX INVOICE")),
    _row(200, (150, "Synthetic Traders Pvt Ltd"), (1500, "Invoice No."), (1900, "Dated")),
    _row(250, (1500, "SYN-26-001"), (1900, "05/08/2026")),
    _row(
        700,
        (440, "Description of Goods"),
        (1300, "HSN/SAC"),
        (1550, "Quantity"),
        (1780, "Rate per"),
        (2070, "Amount"),
    ),
]
TAXES = [
    _row(1100, (440, "OUTPUT CGST"), (1780, "9 %"), (2070, "90.00")),
    _row(1160, (440, "OUTPUT SGST"), (1780, "9 %"), (2070, "90.00")),
    _row(1240, (440, "Total"), (1548, "2 Nos"), (2070, "1,180.00")),
]


def _item(y: int, text: str, qty: str, rate: str, amount: str) -> list[Word]:
    return _row(
        y, (440, text), (1300, "85369090"), (1548, qty), (1780, f"{rate} Nos"), (2070, amount)
    )


def _extract(*rows: list[Word]):  # type: ignore[no-untyped-def]
    flat = [*HEAD, *rows]
    page = PageLayout(1, 2480, 3505, tuple(w for row in flat for w in row), PageSource.OCR)
    extraction = extract_document(DocumentLayout((page,), 1), doc_type=DocType.INVOICE)
    assert extraction is not None
    return extraction


def _codes(extraction) -> set[str]:  # type: ignore[no-untyped-def]
    return {warning.code for warning in extraction.warnings}


def _descriptions(extraction) -> list[str]:  # type: ignore[no-untyped-def]
    return [str(line.description.value) for line in extraction.document.lines if line.description]


def test_case_a_group_row_left_out() -> None:
    group = _row(
        760, (440, "Computer Hardware Group Products"), (1300, "84714100"), (2070, "1,180.00")
    )
    extraction = _extract(
        group,
        _item(820, "Item Two", "1 Nos", "400.00", "400.00"),
        _item(880, "Item Three", "1 Nos", "600.00", "600.00"),
        *TAXES,
    )
    assert _descriptions(extraction) == ["Item Two", "Item Three"]
    assert "JUNK_ROW_LEFT_OUT" in _codes(extraction)


def test_case_a_kept_when_amount_is_not_a_total() -> None:
    group = _row(
        760, (440, "Computer Hardware Group Products"), (1300, "84714100"), (2070, "777.00")
    )
    extraction = _extract(
        group,
        _item(820, "Item Two", "1 Nos", "400.00", "400.00"),
        _item(880, "Item Three", "1 Nos", "600.00", "600.00"),
        *TAXES,
    )
    assert len(extraction.document.lines) == 3
    assert "JUNK_ROW_LEFT_OUT" not in _codes(extraction)


def _case_b() -> object:
    return _extract(
        _item(780, "Widget Alpha", "2 Nos", "500.00", "1,000.00"),
        _row(810, (440, "Round Off(P) Gross Total")),
        _row(840, (440, "Name EXAMPLE BANK - 0000"), (2070, "90.00")),
        *TAXES,
    )


def test_case_b_bank_row_left_out_and_item_typed_goods() -> None:
    extraction = _case_b()
    assert _descriptions(extraction) == ["Widget Alpha"]  # type: ignore[arg-type]
    assert "JUNK_ROW_LEFT_OUT" in _codes(extraction)  # type: ignore[arg-type]
    assert classify_line_type("Widget Alpha").value == "goods"


def test_bank_row_kept_when_no_tax_or_total_matches() -> None:
    extraction = _extract(
        _item(780, "Widget Alpha", "2 Nos", "500.00", "1,000.00"),
        _row(840, (440, "Name EXAMPLE BANK - 0000"), (2070, "55.00")),
        *TAXES,
    )
    assert len(extraction.document.lines) == 2


def test_tail_kept_when_line_does_not_close() -> None:
    extraction = _extract(
        _item(780, "Widget Alpha", "2 Nos", "500.00", "1,300.00"),
        _row(810, (440, "Round Off(P) Gross Total")),
        *TAXES,
    )
    assert _descriptions(extraction) == ["Widget Alpha Round Off(P) Gross Total"]


def test_merge_with_clean_ai_line_has_no_ocr_only_line() -> None:
    extraction = _case_b()
    box = (100, 100, 120, 300)
    fields = tuple(
        VisionField(name, text, 1, box)
        for name, text in (
            ("doc_no", "SYN-26-001"),
            ("doc_date", "05/08/2026"),
            ("grand_total", "1180.00"),
            ("taxable_total", "1000.00"),
        )
    )
    cells = {
        "description": "Widget Alpha",
        "hsn_sac": "85369090",
        "quantity": "2",
        "rate": "500.00",
        "amount": "1000.00",
    }
    reading = VisionReading("invoice", fields=fields, lines=(VisionLine(1, box, cells),))
    document = extraction.document  # type: ignore[attr-defined]
    check = check_reading(reading, pages={1: SentPage(1)}, ocr=document)
    merged = merge_readings(document, check)
    assert ReasonCode.AI_LINES_MISSING not in merged.document.reason_codes
    assert all(item.outcome != "ocr_only_line" for item in merged.cross_checks)
    assert len(merged.document.lines) == 1


def test_shared_decision_candidates_and_taxable_guard() -> None:
    items = [
        JunkLine(Decimal(2), Decimal(500), Decimal(1000), "85369090", "Widget"),
        JunkLine(None, None, Decimal(90), None, "Name EXAMPLE BANK - 0000"),
    ]
    assert junk_rows(items, tax_amounts=[Decimal(90)]) == {1: "bank"}
    # the 90 is needed to close the taxable total: it stays
    assert junk_rows(items, taxable=[Decimal(1090)], tax_amounts=[Decimal(90)]) == {}


def test_closes_accepts_a_gst_inclusive_rate() -> None:
    from decimal import Decimal

    from reconbench_core.extraction.junk_rows import closes

    assert closes(Decimal("2"), Decimal("1180.00"), Decimal("2000.00"))  # 18% inside the rate
    assert closes(Decimal("2"), Decimal("1000.00"), Decimal("2000.00"))
    assert not closes(Decimal("2"), Decimal("1300.00"), Decimal("2000.00"))
    assert not closes(None, Decimal("1000.00"), Decimal("1000.00"))
