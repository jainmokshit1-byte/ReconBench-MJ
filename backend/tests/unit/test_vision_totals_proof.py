"""Arithmetic proof: a total picked by tax math is trusted only with an independent reader.

``check_reading(..., arithmetic_proof=True)`` keeps an arithmetically picked total WITHOUT the
``page_conflict`` mark when the OCR document backs it (same value, or every other number of the
closing sum is OCR-proven). Qwen's own repeated values or line amounts are the same reader and
prove nothing. Non-total fields are never affected. Synthetic values only.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from reconbench_core.extraction.consensus import FieldKey, vision_readings
from reconbench_core.extraction.vision import (
    VISION_HEADER_FIELDS,
    SentPage,
    VisionField,
    VisionReading,
    check_reading,
)
from reconbench_core.schema import Document

PAGES = {1: SentPage(1), 2: SentPage(2), 3: SentPage(3)}
BOX = (100, 100, 120, 300)
TOTALS = ("taxable_total", "cgst_total", "sgst_total", "igst_total", "grand_total")
# The totals the two-invoice scenario reads (no IGST).
TWO_INVOICE_TOTALS = ("taxable_total", "cgst_total", "sgst_total", "grand_total")


def _field(name: str, text: str, page: int) -> VisionField:
    return VisionField(name, text, page, BOX)


def _check(*fields: VisionField, ocr: Document | None = None, proof: bool = False) -> Any:
    reading = VisionReading("invoice", fields=fields)
    if not proof:  # the default call, exactly as production makes it today
        return check_reading(reading, pages=PAGES, ocr=ocr)
    return check_reading(reading, pages=PAGES, ocr=ocr, arithmetic_proof=True)


def _ocr(**header: str) -> Document:
    return Document.model_validate(
        {
            "header": {
                "doc_type": "invoice",
                **{
                    name: {"value": value, "confidence": "0.98", "source": "rule", "evidence": {}}
                    for name, value in header.items()
                },
            }
        }
    )


def _kept(check: Any, name: str) -> list[tuple[Any, int, tuple[str, ...]]]:
    return [
        (item.value, item.page, item.check_failed) for item in check.fields if item.name == name
    ]


def _taxable_conflict() -> tuple[VisionField, ...]:
    # Same page: taxable read as 1,000.00 and 1,180.00; the closing sum picks 1,000.00.
    return (
        _field("taxable_total", "1,000.00", 1),
        _field("taxable_total", "1,180.00", 1),
        _field("cgst_total", "90.00", 1),
        _field("sgst_total", "90.00", 1),
        _field("grand_total", "1,180.00", 1),
    )


def _two_invoices() -> tuple[VisionField, ...]:
    # E-way-bill trap: two self-consistent sets on two pages.
    return (
        _field("taxable_total", "1,000.00", 1),
        _field("cgst_total", "90.00", 1),
        _field("sgst_total", "90.00", 1),
        _field("grand_total", "1,180.00", 1),
        _field("taxable_total", "2,000.00", 2),
        _field("cgst_total", "180.00", 2),
        _field("sgst_total", "180.00", 2),
        _field("grand_total", "2,360.00", 2),
    )


def _marked(check: Any, name: str) -> bool:
    return any("page_conflict" in marks for _v, _p, marks in _kept(check, name))


def test_switch_off_keeps_the_picked_total_marked_and_unused_by_consensus() -> None:
    # No OCR here: the pick comes from the tax math alone (today this conflict is dropped).
    check = _check(*_taxable_conflict())
    assert _kept(check, "taxable_total") == [(Decimal("1000.00"), 1, ("page_conflict",))]
    readings, _unpaired = vision_readings(_ocr(taxable_total="1000.00"), check)
    header = VISION_HEADER_FIELDS["taxable_total"]
    assert FieldKey("header", header) not in readings


def test_switch_on_with_ocr_reading_the_same_total_proves_it() -> None:
    ocr = _ocr(taxable_total="1000.00")
    check = _check(*_taxable_conflict(), ocr=ocr, proof=True)
    assert _kept(check, "taxable_total") == [(Decimal("1000.00"), 1, ())]
    readings, _unpaired = vision_readings(ocr, check)
    assert FieldKey("header", VISION_HEADER_FIELDS["taxable_total"]) in readings


def test_switch_on_proves_the_only_unknown_of_a_closed_sum() -> None:
    # Rule (b): OCR read CGST, SGST and grand total, so taxable is the single unknown.
    ocr = _ocr(cgst="90.00", sgst="90.00", grand_total="1180.00")
    check = _check(*_taxable_conflict(), ocr=ocr, proof=True)
    assert _kept(check, "taxable_total") == [(Decimal("1000.00"), 1, ())]


def test_switch_on_one_ocr_number_is_not_enough_for_a_closed_sum() -> None:
    # OCR read only the grand total: CGST and SGST are unproven, so taxable is not the
    # single unknown of the sum and stays a suggestion.
    check = _check(*_taxable_conflict(), ocr=_ocr(grand_total="1180.00"), proof=True)
    [(value, _page, marks)] = _kept(check, "taxable_total")
    assert value == Decimal("1000.00")
    assert "page_conflict" in marks


def test_switch_on_an_equal_cgst_sgst_pair_is_one_unknown() -> None:
    # CGST and SGST both conflict; OCR read taxable and grand total. The equal pair is the
    # one unknown left in taxable + CGST + SGST = grand, so both are proven.
    check = _check(
        _field("taxable_total", "1,000.00", 1),
        _field("cgst_total", "90.00", 1),
        _field("cgst_total", "180.00", 1),
        _field("sgst_total", "90.00", 1),
        _field("sgst_total", "180.00", 1),
        _field("grand_total", "1,180.00", 1),
        ocr=_ocr(taxable_total="1000.00", grand_total="1180.00"),
        proof=True,
    )
    assert _kept(check, "cgst_total") == [(Decimal("90.00"), 1, ())]
    assert _kept(check, "sgst_total") == [(Decimal("90.00"), 1, ())]


def test_switch_on_ocr_disagreeing_with_the_pick_is_no_proof() -> None:
    check = _check(*_taxable_conflict(), ocr=_ocr(taxable_total="1100.00"), proof=True)
    [(value, _page, marks)] = _kept(check, "taxable_total")
    assert value == Decimal("1000.00")
    assert "page_conflict" in marks


def test_switch_on_without_ocr_only_qwen_backs_the_pick() -> None:
    check = _check(*_taxable_conflict(), ocr=None, proof=True)
    [(value, _page, marks)] = _kept(check, "taxable_total")
    assert value == Decimal("1000.00")
    assert "page_conflict" in marks


def test_switch_on_two_invoices_without_ocr_prove_nothing() -> None:
    # Arithmetic alone cannot tell which invoice a page belongs to.
    check = _check(*_two_invoices(), ocr=None, proof=True)
    for name in TWO_INVOICE_TOTALS:
        kept = _kept(check, name)
        assert kept, name
        assert _marked(check, name), name


def test_switch_on_two_invoices_with_partial_ocr_still_prove_nothing() -> None:
    # The math tie yields no arithmetic pick, so nothing is proven. A later step may use
    # OCR to break such ties; this change does not.
    ocr = _ocr(grand_total="1180.00", taxable_total="1000.00")
    check = _check(*_two_invoices(), ocr=ocr, proof=True)
    for name in TWO_INVOICE_TOTALS:
        assert _marked(check, name), name


def test_switch_on_never_touches_a_non_total_conflict() -> None:
    check = _check(
        _field("doc_no", "SYN-INV-0001", 1),
        _field("doc_no", "SYN-INV-0007", 2),
        ocr=_ocr(doc_no="SYN-INV-0001"),
        proof=True,
    )
    assert _kept(check, "doc_no") == [("SYN-INV-0001", 1, ("page_conflict",))]
    readings, _unpaired = vision_readings(_ocr(doc_no="SYN-INV-0001"), check)
    assert FieldKey("header", "doc_no") not in readings


def test_switch_on_adds_no_marks_to_clean_totals() -> None:
    check = _check(
        _field("taxable_total", "1,000.00", 1),
        _field("cgst_total", "90.00", 1),
        _field("sgst_total", "90.00", 1),
        _field("grand_total", "1,180.00", 1),
        ocr=_ocr(taxable_total="1000.00"),
        proof=True,
    )
    for name in TOTALS:
        assert all(marks == () for _v, _p, marks in _kept(check, name)), name
    assert "page_conflict" not in check.check_failed
