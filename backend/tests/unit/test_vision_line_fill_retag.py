"""Roadmap 2.1 / 2.2: line fields filled from a failed AI line set; a second taxable value
retagged as the tax; an OCR taxable of 0 beside a positive grand total is not kept.

Synthetic placeholder values only.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from reconbench_core.extraction.merge import CROSS_CHECK_KEY, FILL_REASON, merge_readings
from reconbench_core.extraction.vision import (
    AcceptedCell,
    AcceptedLine,
    Box,
    SentPage,
    VisionCheck,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
)
from reconbench_core.normalize.gstin import calculate_gstin_checksum
from reconbench_core.schema import Document, FieldOrigin, FieldSource, FieldVerification

PAGES = {1: SentPage(1)}
BOX = (100, 100, 120, 300)


def _gstin(body: str) -> str:
    return body + calculate_gstin_checksum(body)


SUPPLIER = _gstin("27AAPFU0939F1Z")
BUYER_SAME_STATE = _gstin("27AABCS1234Q1Z")
BUYER_OTHER_STATE = _gstin("29AABCS1234Q1Z")


def _fv(value: Any) -> dict[str, Any]:
    return {"value": value, "confidence": "0.80", "source": "rule", "evidence": {}}


def _ocr_line(no: int, description: str, rate: str, amount: str, **more: Any) -> dict[str, Any]:
    row = {
        "line_no": no,
        "description": _fv(description),
        "rate": _fv(rate),
        "amount": _fv(amount),
    }
    row.update({name: _fv(value) for name, value in more.items()})
    return row


def _ocr(lines: tuple[dict[str, Any], ...] = (), **header: Any) -> Document:
    fields = {name: _fv(value) for name, value in header.items()}
    return Document.model_validate(
        {
            "header": {"doc_type": "invoice", "extras": {}, **fields},
            "lines": lines,
            "needs_verification": True,
        }
    )


def _vline(description: str, quantity: str, rate: str, amount: str, uom: str = "Nos") -> Any:
    return VisionLine(
        1,
        BOX,
        {
            "description": description,
            "quantity": quantity,
            "uom": uom,
            "rate": rate,
            "amount": amount,
        },
    )


def _failed_check(*lines: Any, taxable: str = "9,999.00") -> VisionCheck:
    """A check whose line amounts miss the taxable total (every line is marked)."""

    reading = VisionReading(
        "invoice", fields=(VisionField("taxable_total", taxable, 1, BOX),), lines=lines
    )
    return check_reading(reading, pages=PAGES)


def _ocr_two_lines() -> Document:
    return _ocr(
        (
            _ocr_line(1, "Widget Alpha", "50.00", "100.00"),
            _ocr_line(2, "Gadget Beta", "75.00", "150.00"),
        )
    )


def _by_no(document: Document, no: int) -> Any:
    return next(line for line in document.lines if line.line_no == no)


def _fill_checks(result: Any) -> list[dict[str, Any]]:
    return [
        item
        for item in result.document.header.extras[CROSS_CHECK_KEY]
        if item.get("reason") == FILL_REASON
    ]


# ------------------------------------------------------------------------------ fix A


def test_a_fills_empty_quantity_and_uom_from_the_one_pairing_ai_line() -> None:
    check = _failed_check(
        _vline("Widget Alpha", "2", "50.00", "100.00"),
        _vline("Gadget Beta", "2", "75.00", "150.00"),
    )
    assert all("lines_vs_taxable" in line.check_failed for line in check.lines)
    result = merge_readings(_ocr_two_lines(), check)
    for no in (1, 2):
        line = _by_no(result.document, no)
        assert line.quantity is not None and line.quantity.value == Decimal("2")
        assert line.quantity.source is FieldSource.AI
        assert line.quantity.origin is FieldOrigin.AI
        assert line.quantity.verification is FieldVerification.NONE
        assert line.uom is not None and line.uom.value == "Nos"
    # amounts, rates and descriptions stay the rules reading, as read
    one = _by_no(result.document, 1)
    assert one.amount is not None and one.amount.value == Decimal("100.00")
    assert one.amount.source is FieldSource.RULE
    assert one.rate is not None and one.rate.value == Decimal("50.00")
    assert one.description is not None and one.description.value == "Widget Alpha"
    fills = _fill_checks(result)
    assert {item["field"] for item in fills} == {
        "line:1:quantity",
        "line:1:uom",
        "line:2:quantity",
        "line:2:uom",
    }
    assert all(item["outcome"] == "ai_only" and item["ocr"] is None for item in fills)


def test_a_pairs_by_shared_product_word_when_amounts_differ() -> None:
    check = _failed_check(_vline("Widget Alpha", "2", "50.00", "100.40"))
    result = merge_readings(_ocr((_ocr_line(1, "Widget Alpha", "50.00", "100.00"),)), check)
    quantity = _by_no(result.document, 1).quantity
    assert quantity is not None and quantity.value == Decimal("2")


def test_a_nothing_filled_when_two_rules_lines_share_the_rate() -> None:
    ocr = _ocr(
        (
            _ocr_line(1, "Widget Alpha", "50.00", "100.00"),
            _ocr_line(2, "Widget Beta", "50.00", "200.00"),
        )
    )
    check = _failed_check(
        _vline("Widget Alpha", "2", "50.00", "100.00"),
        _vline("Widget Beta", "4", "50.00", "200.00"),
    )
    result = merge_readings(ocr, check)
    assert all(line.quantity is None for line in result.document.lines)
    assert _fill_checks(result) == []


def test_a_nothing_filled_when_two_ai_lines_pair_with_one_rules_line() -> None:
    ocr = _ocr((_ocr_line(1, "Widget Alpha", "50.00", "100.00"),))
    check = _failed_check(
        _vline("Widget Alpha", "2", "50.00", "100.00"),
        _vline("Widget Alpha", "3", "50.00", "150.00"),
    )
    result = merge_readings(ocr, check)
    assert _by_no(result.document, 1).quantity is None


def test_a_never_overwrites_a_value_the_rules_read() -> None:
    ocr = _ocr(
        (_ocr_line(1, "Widget Alpha", "50.00", "100.00", quantity="5", uom="Pcs"),),
    )
    check = _failed_check(_vline("Widget Alpha", "2", "50.00", "100.00"))
    result = merge_readings(ocr, check)
    line = _by_no(result.document, 1)
    assert line.quantity is not None and line.quantity.value == Decimal("5")
    assert line.quantity.source is FieldSource.RULE
    assert line.uom is not None and line.uom.value == "Pcs"
    assert _fill_checks(result) == []


def test_a_no_fill_from_a_line_that_also_failed_line_arithmetic() -> None:
    # 3 x 50 is not 100: the line carries line_arithmetic as well.
    check = _failed_check(_vline("Widget Alpha", "3", "50.00", "100.00"))
    assert set(check.lines[0].check_failed) == {"lines_vs_taxable", "line_arithmetic"}
    result = merge_readings(_ocr((_ocr_line(1, "Widget Alpha", "50.00", "100.00"),)), check)
    assert _by_no(result.document, 1).quantity is None


def test_a_no_fill_from_a_line_with_page_conflict() -> None:
    cells = (
        AcceptedCell("description", "Widget Alpha", "Widget Alpha"),
        AcceptedCell("quantity", "2", Decimal("2")),
        AcceptedCell("rate", "50.00", Decimal("50.00")),
        AcceptedCell("amount", "100.00", Decimal("100.00")),
    )
    line = AcceptedLine(1, 1, Box(100, 100, 120, 300), cells, ("lines_vs_taxable", "page_conflict"))
    check = VisionCheck("invoice", (), (line,), (), ())
    result = merge_readings(_ocr((_ocr_line(1, "Widget Alpha", "50.00", "100.00"),)), check)
    assert _by_no(result.document, 1).quantity is None


def test_a_different_rate_pairs_nothing() -> None:
    check = _failed_check(_vline("Widget Alpha", "2", "51.00", "100.00"))
    result = merge_readings(_ocr((_ocr_line(1, "Widget Alpha", "50.00", "100.00"),)), check)
    assert _by_no(result.document, 1).quantity is None


# ------------------------------------------------------------------------------ fix B1


def _field(name: str, text: str) -> VisionField:
    return VisionField(name, text, 1, BOX)


def _totals_check(
    buyer: str | None,
    *,
    taxables: tuple[str, ...] = ("10,000.00", "1,800.00"),
    grand: str = "11,800.00",
    line_amounts: tuple[str, ...] = ("6,000.00", "4,000.00"),
    extra: tuple[VisionField, ...] = (),
    arithmetic_proof: bool = False,
) -> Any:
    fields = [_field("taxable_total", text) for text in taxables]
    fields.append(_field("grand_total", grand))
    fields.extend(extra)
    if buyer is not None:
        fields += [_field("supplier_gstin", SUPPLIER), _field("buyer_gstin", buyer)]
    lines = tuple(
        VisionLine(1, (200 + 20 * n, 50, 220 + 20 * n, 900), {"description": "Item", "amount": a})
        for n, a in enumerate(line_amounts)
    )
    reading = VisionReading("invoice", fields=tuple(fields), lines=lines)
    return check_reading(reading, pages=PAGES, arithmetic_proof=arithmetic_proof)


def _values(check: Any, name: str) -> list[Any]:
    return [item.value for item in check.fields if item.name == name]


def test_b1_second_taxable_value_is_retagged_as_igst_when_interstate() -> None:
    check = _totals_check(BUYER_OTHER_STATE)
    assert _values(check, "taxable_total") == [Decimal("10000.00")]
    assert _values(check, "igst_total") == [Decimal("1800.00")]
    assert _values(check, "cgst_total") == [] and _values(check, "sgst_total") == []
    assert check.dropped["retagged_tax"] == 1
    assert check.dropped["conflict"] == 0
    # without the switch the picked values stay suggestions
    assert all(
        "page_conflict" in item.check_failed
        for item in check.fields
        if item.name in {"taxable_total", "igst_total"}
    )


def test_b1_retagged_values_carry_no_conflict_mark_with_the_switch_on() -> None:
    check = _totals_check(BUYER_OTHER_STATE, arithmetic_proof=True)
    kept = [item for item in check.fields if item.name in {"taxable_total", "igst_total"}]
    assert len(kept) == 2 and all(item.check_failed == () for item in kept)


def test_b1_retagged_as_an_equal_cgst_sgst_pair_when_intra_state() -> None:
    check = _totals_check(BUYER_SAME_STATE)
    assert _values(check, "taxable_total") == [Decimal("10000.00")]
    assert _values(check, "cgst_total") == [Decimal("900.00")]
    assert _values(check, "sgst_total") == [Decimal("900.00")]
    assert _values(check, "igst_total") == []


def test_b1_igst_against_cgst_sgst_with_unknown_state_settles_nothing() -> None:
    check = _totals_check(None)
    assert _values(check, "igst_total") == [] and _values(check, "cgst_total") == []
    assert _values(check, "taxable_total") == []
    assert check.dropped["conflict"] == 2


def test_b1_unknown_state_with_inexact_half_is_igst() -> None:
    check = _totals_check(
        None,
        taxables=("10,000.00", "1,800.01"),
        grand="11,800.01",
    )
    assert _values(check, "igst_total") == [Decimal("1800.01")]


def test_b1_two_taxables_that_could_swap_roles_settle_nothing() -> None:
    check = _totals_check(
        BUYER_OTHER_STATE,
        taxables=("1,000.00", "2,000.00"),
        grand="3,000.00",
        line_amounts=(),
    )
    assert _values(check, "igst_total") == [] and _values(check, "taxable_total") == []
    assert check.dropped["conflict"] == 2


def test_b1_score_below_threshold_keeps_the_old_behaviour() -> None:
    # No lines, a 40 % "tax": exact closure only, far below the minimum score.
    check = _totals_check(
        BUYER_OTHER_STATE,
        taxables=("10,000.00", "4,000.00"),
        grand="14,000.00",
        line_amounts=(),
    )
    assert _values(check, "igst_total") == [] and _values(check, "taxable_total") == []
    assert "retagged_tax" not in check.dropped


def test_b1_a_tax_already_read_keeps_the_old_behaviour() -> None:
    check = _totals_check(
        BUYER_OTHER_STATE,
        extra=(_field("igst_total", "1,800.00"),),
        taxables=("10,000.00", "1,800.00"),
    )
    assert "retagged_tax" not in check.dropped
    assert _values(check, "igst_total") == [Decimal("1800.00")]


# ------------------------------------------------------------------------------ fix B2


def _empty_check() -> VisionCheck:
    return VisionCheck("invoice", (), (), (), ())


def test_b2_ocr_zero_taxable_beside_a_positive_grand_total_is_not_kept() -> None:
    ocr = _ocr(taxable_total="0.00", grand_total="11800.00")
    result = merge_readings(ocr, _empty_check())
    assert result.document.header.taxable_total is None
    assert "taxable_total" in result.document.header.extras["review_fields"]
    entry = next(
        item
        for item in result.document.header.extras[CROSS_CHECK_KEY]
        if item["field"] == "header:taxable_total"
    )
    assert entry["outcome"] == "ocr_kept" and entry["reason"] == "zero_taxable_unconfirmed"
    # the grand total itself is kept
    assert result.document.header.grand_total is not None


def test_b2_zero_taxable_with_zero_grand_total_is_unchanged() -> None:
    ocr = _ocr(taxable_total="0.00", grand_total="0.00")
    result = merge_readings(ocr, _empty_check())
    taxable = result.document.header.taxable_total
    assert taxable is not None and taxable.value == Decimal("0.00")
    assert "review_fields" not in result.document.header.extras


def test_b2_zero_tax_is_not_guarded() -> None:
    ocr = _ocr(taxable_total="500.00", grand_total="500.00", igst="0.00")
    result = merge_readings(ocr, _empty_check())
    igst = result.document.header.igst
    assert igst is not None and igst.value == Decimal("0.00")


def test_a_rules_line_without_a_rate_pairs_on_equal_amount_and_a_shared_word() -> None:
    ocr = _ocr(
        (
            {
                "line_no": 1,
                "description": _fv("Widget Alpha"),
                "amount": _fv("100.00"),
            },
        )
    )
    check = _failed_check(_vline("Widget Alpha", "2", "50.00", "100.00"))
    quantity = _by_no(merge_readings(ocr, check).document, 1).quantity
    assert quantity is not None and quantity.value == Decimal("2")


def test_a_rules_line_without_a_rate_needs_the_shared_word_too() -> None:
    ocr = _ocr(({"line_no": 1, "description": _fv("Gadget Beta"), "amount": _fv("100.00")},))
    check = _failed_check(_vline("Widget Alpha", "2", "50.00", "100.00"))
    assert _by_no(merge_readings(ocr, check).document, 1).quantity is None


def test_b1_a_subtotal_row_among_the_lines_does_not_spoil_the_line_sum() -> None:
    subtotal = VisionLine(
        1, (400, 50, 420, 900), {"description": "Sub total", "amount": "10,000.00"}
    )
    item_a = VisionLine(
        1,
        (200, 50, 220, 900),
        {"description": "Item A", "quantity": "1", "rate": "6,000.00", "amount": "6,000.00"},
    )
    item_b = VisionLine(
        1,
        (300, 50, 320, 900),
        {"description": "Item B", "quantity": "1", "rate": "4,000.00", "amount": "4,000.00"},
    )
    reading = VisionReading(
        "invoice",
        fields=(
            _field("taxable_total", "10,000.00"),
            _field("taxable_total", "1,800.00"),
            _field("grand_total", "11,800.00"),
            _field("supplier_gstin", SUPPLIER),
            _field("buyer_gstin", BUYER_OTHER_STATE),
        ),
        lines=(item_a, item_b, subtotal),
    )
    check = check_reading(reading, pages=PAGES)
    assert _values(check, "igst_total") == [Decimal("1800.00")]
    assert len(check.lines) == 2
