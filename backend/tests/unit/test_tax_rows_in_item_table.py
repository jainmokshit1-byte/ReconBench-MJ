"""Tax rows printed inside the item table ("Input CGST @ 9%  9 %  2,565.00") are tax, not items."""

from __future__ import annotations

from decimal import Decimal

import pytest
from reconbench_core.extraction.extract import extract_document
from reconbench_core.extraction.layout import DocumentLayout, PageLayout, PageSource, Word
from reconbench_core.extraction.table import extract_tables
from reconbench_core.schema import DocType

D = Decimal
HEAD_Y = 700


def _row(y: int, *cells: tuple[int, str]) -> list[Word]:
    words: list[Word] = []
    for x, text in cells:
        x0 = x
        for part in text.split(" "):
            words.append(Word(part, x0, y, x0 + len(part) * 14, y + 26, 96))
            x0 += len(part) * 14 + 12
    return words


def _page(number: int, rows: list[list[Word]]) -> PageLayout:
    words = tuple(w for row in rows for w in row)
    return PageLayout(number, 2480, 3505, words, PageSource.OCR)


def _heading(y: int = HEAD_Y) -> list[Word]:
    return _row(
        y,
        (100, "Sl"),
        (250, "Description of Goods"),
        (1200, "Quantity"),
        (1550, "Rate"),
        (1850, "per"),
        (2100, "Amount"),
    )


def _item() -> list[Word]:
    return _row(
        780,
        (100, "1"),
        (250, "Laptop Stand Model X"),
        (1200, "1 NOS"),
        (1550, "28,500.00"),
        (1850, "NOS"),
        (2100, "28,500.00"),
    )


def _tax(y: int, label: str, rate: str = "9", amount: str = "2,565.00") -> list[Word]:
    return _row(y, (250, label), (1550, rate), (1850, "%"), (2100, amount))


def _total(y: int = 1120) -> list[Word]:
    return _row(y, (250, "Total"), (1200, "1 NOS"), (2100, "INR 33,630.00"))


def _layout(pages: list[list[list[Word]]]) -> DocumentLayout:
    return DocumentLayout(tuple(_page(i + 1, rows) for i, rows in enumerate(pages)), len(pages))


def _head_rows() -> list[list[Word]]:
    return [
        _row(100, (1000, "PURCHASE ORDER")),
        _row(200, (100, "Synthetic Traders Pvt Ltd"), (1500, "Voucher No."), (1900, "Dated")),
        _row(250, (1500, "PO-SYN-7"), (1900, "05/08/2026")),
    ]


def _check(layout: DocumentLayout, *, cgst: str = "", sgst: str = "", igst: str = "") -> None:
    extraction = extract_document(layout, doc_type=DocType.PO)
    assert extraction is not None
    document = extraction.document
    header = document.header
    assert len(document.lines) == 1
    assert header.taxable_total.value == D("28500.00")
    assert header.grand_total.value == D("33630.00")
    if igst:
        assert header.igst.value == D(igst)
    else:
        assert header.cgst.value == D(cgst)
        assert header.sgst.value == D(sgst)
    review = header.extras.get("review_fields", [])
    assert not {"taxable_total", "grand_total", "cgst", "sgst", "igst", "line 1"} & set(review)
    for value in (header.taxable_total, header.grand_total):
        assert value.confidence >= D("0.98")


def test_input_tax_rows_are_summary_not_items() -> None:
    rows = [
        *_head_rows(),
        _heading(),
        _item(),
        _row(860, (2100, "28,500.00")),
        _tax(940, "Input CGST @ 9%"),
        _tax(1020, "Input SGST @ 9%"),
        _total(),
    ]
    assert len(extract_tables([_page(1, rows)]).items) == 1
    _check(_layout([rows]), cgst="2565.00", sgst="2565.00")


@pytest.mark.parametrize("label", ["Input CGST", "Output CGST @ 9%", "Output Tax - CGST 9%"])
def test_label_variants(label: str) -> None:
    rows = [
        *_head_rows(),
        _heading(),
        _item(),
        _row(860, (2100, "28,500.00")),
        _tax(940, label),
        _tax(1020, label.replace("CGST", "SGST")),
        _total(),
    ]
    assert len(extract_tables([_page(1, rows)]).items) == 1
    _check(_layout([rows]), cgst="2565.00", sgst="2565.00")


def test_tax_rows_spread_over_two_pages() -> None:
    page1 = [
        *_head_rows(),
        _heading(),
        _item(),
        _row(860, (2100, "28,500.00")),
        _tax(940, "Output Tax - CGST 9%"),
    ]
    page2 = [_heading(), _tax(800, "Output Tax - SGST 9%"), _total(900)]
    layout = _layout([page1, page2])
    assert len(extract_tables(layout.pages).items) == 1
    _check(layout, cgst="2565.00", sgst="2565.00")


def test_igst_variant() -> None:
    rows = [
        *_head_rows(),
        _heading(),
        _item(),
        _row(860, (2100, "28,500.00")),
        _tax(940, "Input IGST @ 18%", "18", "5,130.00"),
        _total(),
    ]
    assert len(extract_tables([_page(1, rows)]).items) == 1
    _check(_layout([rows]), igst="5130.00")


def test_item_mentioning_tax_with_quantity_stays_an_item() -> None:
    rows = [
        _heading(),
        _row(
            780,
            (100, "1"),
            (250, "Tax software licence"),
            (1200, "2 NOS"),
            (1550, "500.00"),
            (1850, "NOS"),
            (2100, "1,000.00"),
        ),
        _row(1120, (250, "Total"), (1200, "2 NOS"), (2100, "1,000.00")),
    ]
    assert len(extract_tables([_page(1, rows)]).items) == 1


def test_a_right_aligned_tax_label_spilling_into_the_quantity_column_is_still_tax() -> None:
    # Seen on a real Tally scan: "Input CGST @ 9%" ends under Quantity and the "9" of
    # "9 %" sits in the rate column, so only "Input" is in the description column.
    def spilled(y: int, tax: str) -> list[Word]:
        return _row(
            y,
            (900, "Input"),
            (1100, f"{tax} @"),
            (1260, "9%"),
            (1880, "9)"),
            (1950, "%"),
            (2100, "2,565.00"),
        )

    layout = _layout(
        [
            [
                *_head_rows(),
                _heading(),
                _item(),
                spilled(940, "CGST"),
                spilled(1020, "SGST"),
                _total(),
            ]
        ]
    )

    assert len(extract_tables(layout.pages).items) == 1
    _check(layout, cgst="2565.00", sgst="2565.00")
