"""Conflicting totals are settled by tax math before the page rule.

When the vision reader gives a total (taxable, CGST, SGST, IGST, grand) more than one
value, the invoice's own arithmetic picks the set that balances: taxable + taxes = grand,
helped by the lines' amounts and by the supplier/buyer states. The same solver the rules
reader uses (``solve_document``) decides. If it has no clear winner, or two sets tie, the
old page rule applies unchanged. A value kept out of a conflict still carries
``page_conflict``. Synthetic values only.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from reconbench_core.extraction.vision import (
    SentPage,
    VisionField,
    VisionLine,
    VisionPageKind,
    VisionReading,
    check_reading,
)
from reconbench_core.normalize.gstin import calculate_gstin_checksum

PAGES = {1: SentPage(1), 2: SentPage(2), 3: SentPage(3)}
BOX = (100, 100, 120, 300)


def _gstin(body: str) -> str:
    return body + calculate_gstin_checksum(body)


SUPPLIER = _gstin("27ZZZFZ0011Z1Z")
BUYER_SAME_STATE = _gstin("27ZZCCC0001W1Z")
BUYER_OTHER_STATE = _gstin("29ZZCCC0001W1Z")


def _field(name: str, text: str, page: int = 1) -> VisionField:
    return VisionField(name, text, page, BOX)


def _check(*fields: VisionField, lines: tuple[VisionLine, ...] = ()) -> Any:
    return check_reading(VisionReading("invoice", fields=fields, lines=lines), pages=PAGES)


def _kept(check: Any, name: str) -> list[tuple[Any, int, tuple[str, ...]]]:
    return [
        (item.value, item.page, item.check_failed) for item in check.fields if item.name == name
    ]


def _values(check: Any, name: str) -> list[Any]:
    return [value for value, _page, _marks in _kept(check, name)]


def _parties(buyer: str) -> tuple[VisionField, ...]:
    return (_field("supplier_gstin", SUPPLIER), _field("buyer_gstin", buyer))


def _line(amount: str) -> VisionLine:
    return VisionLine(1, (200, 50, 220, 900), {"description": "Item", "amount": amount})


def test_a_same_page_taxable_conflict_is_settled_by_the_tax_math() -> None:
    check = _check(
        _field("taxable_total", "1,000.00"),
        _field("taxable_total", "1,180.00"),
        _field("cgst_total", "90.00"),
        _field("sgst_total", "90.00"),
        _field("grand_total", "1,180.00"),
    )
    assert _values(check, "taxable_total") == [Decimal("1000.00")]
    assert all("page_conflict" in marks for _v, _p, marks in _kept(check, "taxable_total"))


def test_grand_total_read_as_the_tax_total_is_corrected() -> None:
    check = _check(
        _field("taxable_total", "1,000.00"),
        _field("cgst_total", "90.00"),
        _field("sgst_total", "90.00"),
        _field("grand_total", "1,180.00"),
        _field("grand_total", "180.00"),
    )
    assert _values(check, "grand_total") == [Decimal("1180.00")]


def test_the_math_beats_page_order_when_the_last_page_is_wrong() -> None:
    check = _check(
        _field("taxable_total", "1,000.00", 1),
        _field("taxable_total", "1,180.00", 2),
        _field("cgst_total", "90.00"),
        _field("sgst_total", "90.00"),
        _field("grand_total", "1,180.00"),
    )
    assert _values(check, "taxable_total") == [Decimal("1000.00")]


def test_cgst_and_sgst_with_four_candidates_each_settle_on_the_balancing_pair() -> None:
    check = _check(
        *(_field("cgst_total", text) for text in ("450.00", "180.00", "2.00", "900.00")),
        *(_field("sgst_total", text) for text in ("450.00", "180.00", "2.00", "900.00")),
        _field("taxable_total", "10,000.00"),
        _field("grand_total", "11,800.00"),
    )
    assert _values(check, "cgst_total") == [Decimal("900.00")]
    assert _values(check, "sgst_total") == [Decimal("900.00")]


def test_an_igst_conflict_with_no_confirming_fact_stays_on_the_page_rule() -> None:
    # Inter-state, no lines: taxable + IGST = grand balances for 180.00 (not for 18.00),
    # but with no lines-sum, no words and no CGST == SGST pair the solver scores only 3,
    # below the 4 needed, so the old rule (last page for a total) decides.
    check = _check(
        *_parties(BUYER_OTHER_STATE),
        _field("taxable_total", "1,000.00"),
        _field("igst_total", "180.00", 1),
        _field("igst_total", "18.00", 2),
        _field("grand_total", "1,180.00"),
    )
    assert _kept(check, "igst_total") == [
        (Decimal("18.00"), 2, ("totals_arithmetic", "page_conflict"))
    ]


def test_the_lines_sum_lifts_an_igst_conflict_over_the_bar() -> None:
    check = _check(
        *_parties(BUYER_OTHER_STATE),
        _field("taxable_total", "1,000.00"),
        _field("igst_total", "180.00", 1),
        _field("igst_total", "18.00", 2),
        _field("grand_total", "1,180.00"),
        lines=(_line("600.00"), _line("400.00")),
    )
    assert _values(check, "igst_total") == [Decimal("180.00")]


def test_the_wrong_tax_type_is_not_picked_within_one_state() -> None:
    # Same state: IGST 180.00 balances as well as CGST 90.00 + SGST 90.00, but a
    # same-state invoice carries no IGST, so the CGST/SGST pair wins.
    check = _check(
        *_parties(BUYER_SAME_STATE),
        _field("taxable_total", "1,000.00"),
        _field("cgst_total", "90.00"),
        _field("cgst_total", "180.00"),
        _field("sgst_total", "90.00"),
        _field("igst_total", "180.00"),
        _field("grand_total", "1,180.00"),
    )
    assert _values(check, "cgst_total") == [Decimal("90.00")]
    assert _values(check, "sgst_total") == [Decimal("90.00")]
    assert _values(check, "igst_total") == []


def test_two_self_consistent_sets_tie_and_the_page_rule_decides() -> None:
    # Arithmetic alone cannot tell which invoice a page belongs to (an attached e-way
    # bill of a different invoice balances too), so the last page's totals are kept.
    check = _check(
        _field("taxable_total", "1,000.00", 1),
        _field("cgst_total", "90.00", 1),
        _field("sgst_total", "90.00", 1),
        _field("grand_total", "1,180.00", 1),
        _field("taxable_total", "2,000.00", 2),
        _field("cgst_total", "180.00", 2),
        _field("sgst_total", "180.00", 2),
        _field("grand_total", "2,360.00", 2),
    )
    assert _kept(check, "taxable_total") == [(Decimal("2000.00"), 2, ("page_conflict",))]
    assert _kept(check, "cgst_total") == [(Decimal("180.00"), 2, ("page_conflict",))]
    assert _kept(check, "sgst_total") == [(Decimal("180.00"), 2, ("page_conflict",))]
    assert _kept(check, "grand_total") == [(Decimal("2360.00"), 2, ("page_conflict",))]


def test_totals_on_a_page_labelled_eway_bill_never_take_part() -> None:
    # Fix 4: the attached e-way bill of another invoice balances too; its totals are left
    # out before the pick (the merge leaves that page out anyway), so the invoice's own
    # totals stay, with no conflict.
    reading = VisionReading(
        "invoice",
        fields=(
            _field("taxable_total", "1,000.00", 1),
            _field("cgst_total", "90.00", 1),
            _field("sgst_total", "90.00", 1),
            _field("grand_total", "1,180.00", 1),
            _field("taxable_total", "2,000.00", 2),
            _field("cgst_total", "180.00", 2),
            _field("sgst_total", "180.00", 2),
            _field("grand_total", "2,360.00", 2),
        ),
        pages=(VisionPageKind(1, "invoice", None), VisionPageKind(2, "eway_bill", None)),
    )
    check = check_reading(reading, pages=PAGES)
    assert _kept(check, "taxable_total") == [(Decimal("1000.00"), 1, ())]
    assert _kept(check, "grand_total") == [(Decimal("1180.00"), 1, ())]
    assert check.dropped.get("eway_page_total") == 4


def test_clean_totals_are_untouched() -> None:
    check = _check(
        _field("taxable_total", "1,000.00"),
        _field("cgst_total", "90.00"),
        _field("sgst_total", "90.00"),
        _field("grand_total", "1,180.00"),
    )
    assert _kept(check, "taxable_total") == [(Decimal("1000.00"), 1, ())]
    assert _kept(check, "grand_total") == [(Decimal("1180.00"), 1, ())]
    assert "page_conflict" not in check.check_failed
    assert "conflict" not in check.dropped
