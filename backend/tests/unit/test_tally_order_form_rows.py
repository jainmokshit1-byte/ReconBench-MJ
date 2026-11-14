"""Tally order and receipt forms: "rate/unit" tokens, debit-signed amounts, description spill.

Synthetic values only. Before the fix such rows kept the quantity of a description number,
no rate, and a negative amount, so no line matched its truth.
"""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.extraction.extract import extract_document
from reconbench_core.extraction.layout import DocumentLayout, PageLayout, PageSource, Word
from reconbench_core.extraction.table import Col, extract_tables
from reconbench_core.schema import DocType

D = Decimal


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
    page = PageLayout(1, 2480, 3505, words, PageSource.TEXT_LAYER)
    return DocumentLayout((page,), 1)


def _heading() -> list[Word]:
    return _row(
        700,
        (150, "Sl"),
        (440, "Description of Goods"),
        (1550, "Quantity"),
        (1780, "Rate per"),
        (2070, "Amount"),
    )


def _item(y: int, description: str, quantity: str, rate: str, amount: str) -> list[Word]:
    return _row(
        y,
        (150, "1"),
        (440, description),
        (1548, quantity),
        (1780, rate),
        (2070, amount),
    )


def _body() -> list[list[Word]]:
    return [
        _row(100, (900, "PURCHASE ORDER")),
        _row(200, (150, "Synthetic Traders Pvt Ltd"), (1500, "Voucher No."), (1900, "Dated")),
        _row(250, (1500, "PO-SYN-9"), (1900, "05/08/2026")),
        _heading(),
        # The description is long enough to run into the wide quantity band.
        _item(
            780,
            "Cable Tray Model 5500 Heavy Duty Galvanised Perforated Size 1200 mm Plain",
            "2.00 Nos",
            "1,250.00/Nos",
            "-2,500.00",
        ),
        _item(860, "Junction Box 150 Weatherproof", "3.00 Nos", "400.00/Nos", "-1,200.00"),
    ]


def test_rate_printed_with_its_unit_is_read() -> None:
    result = extract_tables(_layout(_body()).pages)
    assert len(result.items) == 2
    assert [item.numbers(Col.RATE)[-1].value for item in result.items] == [
        D("1250.00"),
        D("400.00"),
    ]


def test_numbers_inside_a_long_description_are_not_the_quantity() -> None:
    result = extract_tables(_layout(_body()).pages)
    first = result.items[0]
    assert first.first_number(Col.QTY) is not None
    assert first.first_number(Col.QTY).value == D("2.00")  # type: ignore[union-attr]
    assert "1200" in " ".join(first.description_rows)


def test_debit_signed_amounts_are_stored_as_magnitudes_when_arithmetic_closes() -> None:
    extraction = extract_document(_layout(_body()), doc_type=DocType.PO)
    assert extraction is not None
    lines = extraction.document.lines
    assert [line.quantity.value for line in lines if line.quantity] == [D("2.00"), D("3.00")]
    assert [line.rate.value for line in lines if line.rate] == [D("1250.00"), D("400.00")]
    assert [line.amount.value for line in lines if line.amount] == [D("2500.00"), D("1200.00")]


def test_negative_amount_that_does_not_close_stays_negative() -> None:
    rows = _body()
    rows[-1] = _item(860, "Junction Box 150 Weatherproof", "3.00 Nos", "400.00/Nos", "-1,300.00")
    extraction = extract_document(_layout(rows), doc_type=DocType.PO)
    assert extraction is not None
    amounts = [line.amount.value for line in extraction.document.lines if line.amount]
    assert all(value < 0 for value in amounts)


def test_positive_invoice_amounts_are_untouched() -> None:
    rows = _body()
    rows[-2:] = [
        _item(780, "Cable Tray Model 5500", "2.00 Nos", "1,250.00", "2,500.00"),
        _item(860, "Junction Box 150", "3.00 Nos", "400.00", "1,200.00"),
    ]
    extraction = extract_document(_layout(rows), doc_type=DocType.INVOICE)
    assert extraction is not None
    amounts = [line.amount.value for line in extraction.document.lines if line.amount]
    assert amounts == [D("2500.00"), D("1200.00")]


def test_negative_amounts_on_an_invoice_are_not_flipped() -> None:
    extraction = extract_document(_layout(_body()), doc_type=DocType.INVOICE)
    assert extraction is not None
    amounts = [line.amount.value for line in extraction.document.lines if line.amount]
    assert all(value < 0 for value in amounts)
