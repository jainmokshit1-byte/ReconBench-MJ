"""A pen mark read as a short word beside the heading must not open a column.

Synthetic values only. Before the fix an "at" read at middling confidence right of
"Amount" made an extra column; right-aligned amounts reach past its left edge, fell
into it, and the table lost every amount.
"""

from __future__ import annotations

from reconbench_core.extraction.layout import PageLayout, PageSource, Word
from reconbench_core.extraction.table import Col, extract_tables


def _row(y: int, *cells: tuple[int, str, int]) -> list[Word]:
    words: list[Word] = []
    for x, text, conf in cells:
        x0 = x
        for part in text.split(" "):
            words.append(Word(part, x0, y, x0 + len(part) * 14, y + 26, conf))
            x0 += len(part) * 14 + 12
    return words


def _page(mark_conf: int) -> PageLayout:
    rows = [
        _row(
            700,
            (150, "Sl", 95),
            (440, "Description of Goods", 95),
            (1550, "Quantity", 95),
            (1780, "Rate", 95),
            (2070, "Amount", 95),
            (2300, "at", mark_conf),
        ),
        # Right-aligned amounts end at x 2318, past the mark's column edge.
        _row(
            800,
            (150, "1", 95),
            (440, "Synthetic cable box", 95),
            (1560, "2", 95),
            (1780, "100.00", 95),
            (2206, "200.00", 95),
        ),
        _row(
            860,
            (150, "2", 95),
            (440, "Synthetic face plate", 95),
            (1560, "4", 95),
            (1780, "50.00", 95),
            (2206, "200.00", 95),
        ),
    ]
    words = tuple(w for row in rows for w in row)
    return PageLayout(1, 2480, 3505, words, PageSource.OCR)


def _amounts(mark_conf: int) -> list[str]:
    result = extract_tables([_page(mark_conf)])
    return [w.text for item in result.items for w in item.values.get(Col.AMOUNT, [])]


def test_middling_confidence_mark_does_not_steal_the_amount_column() -> None:
    assert _amounts(54) == ["200.00", "200.00"]


def test_clearly_read_amounts_still_found_without_a_mark() -> None:
    assert _amounts(0) == ["200.00", "200.00"]


def test_value_rs_heading_is_the_amount_column() -> None:
    from reconbench_core.extraction.table import _classify

    assert _classify("Value (Rs)") == Col.AMOUNT
    assert _classify("Value") == Col.AMOUNT
