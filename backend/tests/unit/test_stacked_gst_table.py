"""Stacked GST headings shift the column bands: an item is still read from its own arithmetic."""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.extraction.layout import Word
from reconbench_core.extraction.table import Col, _arithmetic_columns

D = Decimal


def _word(text: str, x: int) -> Word:
    return Word(text, x, 1000, x + len(text) * 14, 1026, 96)


def _row(**columns: list[tuple[str, int]]) -> dict[Col, list[Word]]:
    return {Col(name): [_word(t, x) for t, x in words] for name, words in columns.items()}


def test_quantity_times_price_equal_to_an_amount_makes_the_row_an_item() -> None:
    # Unit price, amount, discount, taxable, CGST %, CGST, SGST %, SGST, IGST %, IGST, total.
    by_col = _row(
        quantity=[("3", 1400)],
        rate=[("417.00", 1500), ("1,251.00", 1700), ("9", 2300), ("112.59", 2400)],
        total_incl=[("1,251.00", 2100), ("9", 2620), ("112.59", 2700), ("0", 2950)],
        amount=[("0.00", 3100), ("1,476.18", 3400)],
    )

    columns = _arithmetic_columns(by_col)

    assert columns is not None
    assert [w.text for w in columns[Col.RATE]] == ["417.00"]
    assert [w.text for w in columns[Col.AMOUNT]] == ["1,251.00"]
    assert [w.text for w in columns[Col.TAX]] == ["112.59", "112.59"]
    assert [w.text for w in columns[Col.TOTAL_INCL]] == ["1,476.18"]


def test_numbers_that_do_not_multiply_out_are_never_an_item() -> None:
    by_col = _row(
        quantity=[("3", 1400)],
        rate=[("417.00", 1500), ("1,250.00", 1700)],
        total_incl=[("1,475.00", 3400)],
    )

    assert _arithmetic_columns(by_col) is None


def test_two_quantities_or_none_are_never_guessed() -> None:
    assert _arithmetic_columns(_row(rate=[("417.00", 1500), ("1,251.00", 1700)])) is None
    assert (
        _arithmetic_columns(
            _row(quantity=[("3", 1400), ("2", 1420)], rate=[("417.00", 1500), ("1,251.00", 1700)])
        )
        is None
    )
