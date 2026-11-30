"""The invoice total is not the tax total, the pre-tax total or the tax words.

Synthetic values only. Patterns seen on scanned Tally invoices: the "Total" row of the
HSN/SAC tax summary (tax only), "Tax Amount (in words)" read as the invoice total in
words, a number word torn by OCR ("Fo ur Thousand"), the big total printed a line below
its "Total" label, and a pre-tax "Total" row taken as the grand total.
"""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.extraction.extract import extract_document
from reconbench_core.extraction.layout import DocumentLayout, PageLayout, PageSource, Word
from reconbench_core.extraction.values import amount_in_words
from reconbench_core.extraction.verify import (
    DocumentNumbers,
    LineNumbers,
    Num,
    Status,
    solve_document,
)
from reconbench_core.schema import DocType

D = Decimal
SLABS = (D("5"), D("12"), D("18"), D("28"))


def _row(y: int, *cells: tuple[int, str]) -> list[Word]:
    words: list[Word] = []
    for x, text in cells:
        x0 = x
        for part in text.split(" "):
            words.append(Word(part, x0, y, x0 + len(part) * 14, y + 26, 100))
            x0 += len(part) * 14 + 12
    return words


def _layout(rows: list[list[Word]]) -> DocumentLayout:
    words = tuple(w for row in rows for w in row)
    return DocumentLayout((PageLayout(1, 2480, 3505, words, PageSource.OCR),), 1)


def _grand(rows: list[list[Word]]) -> tuple[Decimal | None, Status]:
    extraction = extract_document(_layout(rows), doc_type=DocType.INVOICE)
    assert extraction is not None
    value = extraction.document.header.grand_total
    status = extraction.checks["grand_total"].status
    return (None if value is None else Decimal(str(value.value))), status


def _top() -> list[list[Word]]:
    return [
        _row(100, (900, "TAX INVOICE")),
        _row(200, (150, "Synthetic Traders Pvt Ltd"), (1500, "Invoice No."), (1900, "Dated")),
        _row(250, (1500, "SYN-26-001"), (1900, "05/08/2026")),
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
            (1548, "2 Nos"),
            (1780, "500.00 Nos"),
            (2070, "1,000.00"),
        ),
    ]


def _tax_rows() -> list[list[Word]]:
    return [
        _row(860, (440, "OUTPUT CGST"), (1780, "9 %"), (2070, "90.00")),
        _row(920, (440, "OUTPUT SGST"), (1780, "9 %"), (2070, "90.00")),
    ]


def _hsn_summary(tax_words: str) -> list[list[Word]]:
    return [
        _row(1500, (150, "HSN/SAC"), (700, "Taxable"), (1100, "CGST"), (1500, "SGST/UTGST")),
        _row(1550, (150, "85369090"), (700, "1,000.00"), (1100, "90.00"), (1500, "90.00")),
        _row(
            1600,
            (150, "Total"),
            (700, "1,000.00"),
            (1100, "90.00"),
            (1500, "90.00"),
            (1900, "180.00"),
        ),
        _row(1700, (150, "Tax Amount (in words) :"), (700, tax_words)),
    ]


def test_total_printed_a_line_below_its_label_is_read() -> None:
    rows = _top() + _tax_rows()
    rows += [
        _row(1000, (440, "Total"), (1548, "2 Nos")),
        _row(1030, (1990, "₹"), (2070, "1,180.00")),
    ]
    assert _grand(rows)[0] == D("1180.00")


def test_tax_amount_in_words_is_not_the_invoice_total() -> None:
    rows = _top() + _tax_rows()
    rows += [
        _row(1000, (440, "Total"), (1548, "2 Nos"), (2070, "1,180.00")),
        _row(1400, (150, "Amount Chargeable (in words)")),
        _row(1450, (150, "INR One Thousand One Hundred Eighty Only")),
    ]
    rows += _hsn_summary("INR One Hundred Eighty Only")
    value, status = _grand(rows)
    assert value == D("1180.00")
    assert status in {Status.CONFIRMED, Status.CORRECTED}


def test_tax_total_of_the_hsn_summary_is_not_taken_as_the_total() -> None:
    # Item table total missing and the invoice words torn: nothing prints the total.
    rows = _top() + [_row(830, (2070, "1,000.00"))] + _tax_rows()
    rows += [_row(1450, (150, "INR Fo ur Thousand One Hundred Eighty Only"))]
    rows += _hsn_summary("INR One Hundred Eighty Only")
    value, status = _grand(rows)
    assert value != D("180.00")
    assert status not in {Status.CONFIRMED, Status.CORRECTED}


def test_tax_total_row_label_is_not_a_grand_total_label() -> None:
    rows = _top() + _tax_rows()
    rows += [
        _row(1000, (440, "Total before Tax"), (2070, "1,000.00")),
        _row(1060, (440, "Tax Total"), (2070, "180.00")),
        _row(1120, (440, "Invoice Total"), (2070, "1,180.00")),
    ]
    assert _grand(rows)[0] == D("1180.00")


def test_amount_chargeable_row_carries_the_total() -> None:
    rows = _top() + _tax_rows()
    rows += [_row(1000, (150, "Amount Chargeable"), (2070, "1,180.00"))]
    assert _grand(rows)[0] == D("1180.00")


def test_torn_number_word_before_a_scale_is_not_read() -> None:
    assert amount_in_words("INR Fo ur Thousand Nine Hundred Fifty Six Only") is None
    assert amount_in_words("INR Four Thousand Nine Hundred Fifty Six Only") == D("4956.00")
    assert amount_in_words("INR Thousand Only") == D("1000.00")


def test_rupees_and_paise_words_are_split_at_the_rupee_word() -> None:
    text = (
        "Invoice value in Words: ELEVEN THOUSAND FOUR HUNDRED THIRTY FOUR RUPEES FORTY EIGHT PAISE"
    )
    assert amount_in_words(text) == D("11434.48")
    assert amount_in_words("One Hundred Rupees and Fifty Paise Only") == D("100.50")
    assert amount_in_words("Indian Rupees Ten Thousand Only") == D("10000.00")


def _doc(
    grand: str, *, taxable: str, cgst: str = "", sgst: str = "", igst: str = ""
) -> DocumentNumbers:
    return DocumentNumbers(
        taxable=Num(D(taxable)),
        cgst=Num(D(cgst) if cgst else None),
        sgst=Num(D(sgst) if sgst else None),
        igst=Num(D(igst) if igst else None),
        grand_total=Num(D(grand)),
        grand_candidates=[D(grand)],
        gst_rates=SLABS,
    )


def test_unconfirmed_tax_total_is_replaced_by_taxable_plus_taxes() -> None:
    doc = _doc("180.00", taxable="1000.00", cgst="90.00", sgst="90.00")
    solve_document(doc, [])
    assert doc.grand_total.value == D("1180.00")
    assert doc.grand_total.status == Status.DERIVED


def test_unconfirmed_pre_tax_total_is_replaced_when_an_igst_slab_is_read() -> None:
    doc = _doc("1000.00", taxable="1000.00", igst="180.00")
    solve_document(doc, [])
    assert doc.grand_total.value == D("1180.00")
    assert doc.grand_total.status == Status.DERIVED


def test_total_equal_to_taxable_stays_when_taxes_are_not_a_slab() -> None:
    # Tax-inclusive prices: the taxes printed are part of the total, not on top of it.
    doc = _doc("1180.00", taxable="1180.00", cgst="90.00", sgst="90.00")
    solve_document(doc, [])
    assert doc.grand_total.value == D("1180.00")


def test_total_confirmed_by_the_arithmetic_is_never_replaced() -> None:
    doc = _doc("1180.00", taxable="1000.00", cgst="90.00", sgst="90.00")
    solve_document(doc, [LineNumbers(Num(D("2")), Num(D("500")), Num(D("1000")))])
    assert doc.grand_total.value == D("1180.00")
    assert doc.grand_total.verified


def test_total_confirmed_by_the_words_is_never_replaced() -> None:
    doc = _doc("1000.00", taxable="1000.00", igst="180.00")
    doc.words_totals = [D("1000.00")]
    solve_document(doc, [])
    assert doc.grand_total.value == D("1000.00")
