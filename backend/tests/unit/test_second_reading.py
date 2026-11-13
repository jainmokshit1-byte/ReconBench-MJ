"""Second reading (D-013): a value only the AI read is read once more in its printed area.

The re-read is asked only for the anchor values of the proof, only where the OCR had no
value to compare, and never where a look-alike character makes two readers share a
mistake. Its outcome (never its text) is kept on the value's cross-check entry.
Synthetic values.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from reconbench_core.extraction.consensus import CropOutcome, FieldKey
from reconbench_core.extraction.merge import (
    SECOND_READING_KEY,
    merge_readings,
    second_reading_needs,
    with_second_readings,
)
from tests.unit.test_pd2e_merge import _ai, _check, _cross, _ocr

_AI_ONLY = (
    _ai("doc_no", "doc_no", "INV-778", "INV-778"),
    _ai("doc_date", "date", "01/05/2025", date(2025, 5, 1)),
    _ai("grand_total", "money", "1,108.00", Decimal("1108.00")),
    _ai("po_ref", "po_ref", "PO-778", "PO-778"),
)


def test_only_values_the_ocr_did_not_read_are_read_again() -> None:
    check = _check(*_AI_ONLY)
    merged = merge_readings(_ocr({"doc_no": "INV-778"}), check).document

    needs = {need.key.name: need for need in second_reading_needs(merged, check)}

    # The OCR read the invoice number itself (agree): nothing to read again.
    assert set(needs) == {"doc_date", "grand_total", "po_refs"}
    assert needs["grand_total"].mode == "block" and needs["doc_date"].mode == "line"
    assert all(need.page == 1 and need.box == (100, 100, 120, 300) for need in needs.values())
    assert needs["po_refs"].value == ("PO-778",)


def test_a_disagreement_is_not_read_again() -> None:
    check = _check(_ai("doc_no", "doc_no", "INV-778", "INV-778"))
    merged = merge_readings(_ocr({"doc_no": "INV-773"}), check).document
    assert _cross(merged, "header:doc_no")["outcome"] == "disagree"
    assert second_reading_needs(merged, check) == ()


def test_a_number_with_a_lookalike_character_is_not_read_again() -> None:
    # "LO8" could be "L08": a second reader can make the same mistake.
    check = _check(
        _ai("doc_no", "doc_no", "PAPLO826", "PAPLO826"),
        _ai("po_ref", "po_ref", "PO-1O5", "PO-1O5"),
    )
    merged = merge_readings(_ocr(), check).document
    assert second_reading_needs(merged, check) == ()


def test_a_value_that_is_not_an_anchor_is_not_read_again() -> None:
    check = _check(_ai("taxable_total", "money", "939.00", Decimal("939.00")))
    merged = merge_readings(_ocr(), check).document
    assert _cross(merged, "header:taxable_total")["outcome"] == "ai_only"
    assert second_reading_needs(merged, check) == ()


def test_the_outcome_is_kept_on_the_cross_check_without_any_text() -> None:
    check = _check(*_AI_ONLY)
    merged = merge_readings(_ocr(), check).document

    recorded = with_second_readings(
        merged,
        {
            FieldKey("header", "doc_no"): CropOutcome.AGREE,
            FieldKey("header", "grand_total"): CropOutcome.DISAGREE,
        },
    )

    number = _cross(recorded, "header:doc_no")
    assert number[SECOND_READING_KEY] == "agree" and number["outcome"] == "ai_only"
    assert _cross(recorded, "header:grand_total")[SECOND_READING_KEY] == "disagree"
    # No re-read was made for the date: its entry is unchanged.
    assert SECOND_READING_KEY not in _cross(recorded, "header:doc_date")
    assert set(number) == {"field", "outcome", "ai", "ocr", "reason", SECOND_READING_KEY}
    # The values themselves are untouched: still AI values that need a person or a proof.
    assert recorded.header.doc_no == merged.header.doc_no
    assert recorded.needs_verification


def test_no_outcomes_changes_nothing() -> None:
    check = _check(*_AI_ONLY)
    merged = merge_readings(_ocr(), check).document
    assert with_second_readings(merged, {}) is merged
