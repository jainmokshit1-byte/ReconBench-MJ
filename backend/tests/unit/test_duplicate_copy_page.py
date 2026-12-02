"""A printed duplicate copy page must not double the invoice's goods lines.

Each scanned page is read on its own; a second page that repeats the same invoice
(same number, date, grand total and the same line set) is dropped, in any doubt it is
kept. Synthetic values only.
"""

from __future__ import annotations

from typing import Any

from reconbench_core.extraction.vision import (
    SentPage,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
    merge_page_readings,
)

PAGES = {1: SentPage(1), 2: SentPage(2), 3: SentPage(3)}
BOX = (100, 100, 120, 300)
ITEM = {
    "description": "Synthetic Widget A",
    "hsn_sac": "85369090",
    "quantity": "1",
    "rate": "1000.00",
    "amount": "1000.00",
}


def _field(name: str, text: str, page: int) -> VisionField:
    return VisionField(name, text, page, BOX)


def _line(page: int, **cells: str) -> VisionLine:
    return VisionLine(page, BOX, {**ITEM, **cells})


def _identity(page: int, *, grand: str | None = "1180.00", taxable: str | None = "1000.00"):
    fields = [_field("doc_no", "SYN-INV-0001", page), _field("doc_date", "05/08/2026", page)]
    if grand is not None:
        fields.append(_field("grand_total", grand, page))
    if taxable is not None:
        fields.append(_field("taxable_total", taxable, page))
    return fields


def _check(fields: list[VisionField], lines: list[VisionLine]) -> Any:
    reading = VisionReading("invoice", fields=tuple(fields), lines=tuple(lines))
    return check_reading(reading, pages=PAGES)


def test_exact_copy_page_lines_are_dropped() -> None:
    check = _check([*_identity(1), *_identity(2)], [_line(1), _line(2)])
    assert [line.page for line in check.lines] == [1]
    assert [line.index for line in check.lines] == [1]
    assert check.dropped["duplicate_copy_page"] == 1
    assert check.dropped["duplicate_copy_line"] == 1


def test_copy_page_dropped_through_the_page_merge() -> None:
    answers = [
        (
            page,
            {
                "doc_kind": "invoice",
                "fields": [
                    {"name": f.name, "text": f.text, "page": f.page, "box": list(BOX)}
                    for f in _identity(page)
                ],
                "lines": [{"page": page, "box": list(BOX), "cells": dict(ITEM)}],
            },
        )
        for page in (1, 2)
    ]
    merged = merge_page_readings(answers).answer
    assert len(merged["lines"]) == 2  # the merge itself keeps both
    reading = VisionReading(
        "invoice",
        fields=tuple(VisionField(f["name"], f["text"], f["page"], BOX) for f in merged["fields"]),
        lines=tuple(VisionLine(i["page"], BOX, i["cells"]) for i in merged["lines"]),
    )
    check = check_reading(reading, pages=PAGES)
    assert len(check.lines) == 1


def test_copy_page_dropped_when_no_totals_were_read() -> None:
    check = _check(
        [*_identity(1, grand=None, taxable=None), *_identity(2, grand=None, taxable=None)],
        [_line(1), _line(2)],
    )
    assert len(check.lines) == 1


def test_third_copy_page_dropped_too() -> None:
    check = _check([*_identity(1), *_identity(2), *_identity(3)], [_line(1), _line(2), _line(3)])
    assert [line.page for line in check.lines] == [1]
    assert check.dropped["duplicate_copy_page"] == 2


def test_continuation_page_with_other_lines_is_kept() -> None:
    other = {"description": "Synthetic Widget B", "amount": "500.00", "rate": "500.00"}
    check = _check(
        [*_identity(1, grand=None, taxable=None), _field("doc_no", "SYN-INV-0001", 2)],
        [_line(1), _line(2, **other)],
    )
    assert len(check.lines) == 2
    assert "duplicate_copy_page" not in check.dropped


def test_same_identity_but_one_number_differs_is_kept() -> None:
    check = _check(
        [*_identity(1), *_identity(2)],
        [_line(1), _line(2, amount="1001.00")],
    )
    assert len(check.lines) == 2

    check = _check([*_identity(1), *_identity(2)], [_line(1), _line(2, quantity="2")])
    assert len(check.lines) == 2


def test_same_lines_but_no_doc_no_on_the_later_page_is_kept() -> None:
    fields = [*_identity(1), _field("grand_total", "1180.00", 2)]
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def test_different_doc_no_is_kept() -> None:
    fields = [*_identity(1), _field("doc_no", "SYN-INV-0002", 2)]
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def test_different_grand_total_is_kept() -> None:
    fields = [*_identity(1), *_identity(2, grand="2360.00")]
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def test_contradicting_hsn_or_description_is_kept() -> None:
    fields = [*_identity(1), *_identity(2)]
    assert len(_check(fields, [_line(1), _line(2, hsn_sac="84713010")]).lines) == 2
    assert len(_check(fields, [_line(1), _line(2, description="Other Gadget")]).lines) == 2


def test_real_repeated_line_proved_by_taxable_total_is_kept() -> None:
    # Two identical rows that are both real: taxable total is the sum of BOTH.
    fields = [
        *_identity(1, grand="2360.00", taxable="2000.00"),
        _field("doc_no", "SYN-INV-0001", 2),
    ]
    fields.append(_field("grand_total", "2360.00", 2))
    fields.append(_field("doc_date", "05/08/2026", 2))
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def test_real_repeated_line_proved_by_grand_total_only_is_kept() -> None:
    fields = [
        *_identity(1, grand="2360.00", taxable=None),
        *_identity(2, grand="2360.00", taxable=None),
    ]
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def test_single_page_with_repeated_rows_unchanged() -> None:
    check = _check(_identity(1, grand="2360.00", taxable="2000.00"), [_line(1), _line(1)])
    assert len(check.lines) == 2
    assert [line.index for line in check.lines] == [1, 2]


def test_two_identical_rows_on_each_page_dropped_as_a_set() -> None:
    check = _check(
        [
            *_identity(1, grand="2360.00", taxable="2000.00"),
            *_identity(2, grand="2360.00", taxable="2000.00"),
        ],
        [_line(1), _line(1), _line(2), _line(2)],
    )
    assert [line.page for line in check.lines] == [1, 1]
    assert [line.index for line in check.lines] == [1, 2]


def test_lines_without_amount_or_rate_are_never_treated_as_copies() -> None:
    cells = {"description": "Synthetic Widget A", "quantity": "1"}
    reading = VisionReading(
        "invoice",
        fields=(*_identity(1, grand=None, taxable=None), *_identity(2, grand=None, taxable=None)),
        lines=(VisionLine(1, BOX, cells), VisionLine(2, BOX, cells)),
    )
    assert len(check_reading(reading, pages=PAGES).lines) == 2


def test_copy_dropped_when_one_taxable_reading_is_a_misplaced_grand_total() -> None:
    # The reader also put the grand total under the taxable label on one page.
    fields = [*_identity(1), *_identity(2), _field("taxable_total", "1180.00", 2)]
    check = _check(fields, [_line(1), _line(2)])
    assert [line.page for line in check.lines] == [1]
    assert check.dropped["duplicate_copy_page"] == 1


def test_repeated_line_kept_when_any_taxable_reading_reaches_twice_the_lines() -> None:
    # One taxable reading closes to page 1's lines, another proves both rows are real.
    fields = [*_identity(1, grand=None), *_identity(2, grand=None, taxable="2000.00")]
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def test_repeated_line_kept_when_grand_total_reaches_twice_the_lines() -> None:
    # Taxable closes to page 1, but the grand total covers both rows.
    fields = [*_identity(1, grand="2360.00"), *_identity(2, grand="2360.00")]
    check = _check(fields, [_line(1), _line(2)])
    assert len(check.lines) == 2


def _helper(grand: tuple[str, ...]) -> set[int]:
    from decimal import Decimal

    from reconbench_core.extraction.copy_pages import CopyLine, copy_pages

    lines = [
        CopyLine(page, Decimal("1"), Decimal("1000.00"), Decimal("1000.00")) for page in (1, 2)
    ]
    identity = {page: {"doc_no": frozenset({"SYNINV0001"})} for page in (1, 2)}
    return copy_pages(lines, identity, grand={Decimal(value) for value in grand})


def test_copy_dropped_with_tax_amounts_among_the_grand_total_candidates() -> None:
    # The rules reader offers tax amounts as grand-total candidates next to the total.
    assert _helper(("180.00", "1180.00", "90.00")) == {2}


def test_copy_kept_when_no_grand_total_candidate_covers_the_lines() -> None:
    assert _helper(("180.00", "90.00")) == set()


def test_copy_kept_when_a_grand_total_candidate_reaches_twice_the_lines() -> None:
    assert _helper(("1180.00", "2360.00")) == set()
