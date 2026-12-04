"""D-028: a header tax only the OCR read, that breaks the invoice's own sum, is replaced by
the sum of the AI lines' tax amounts; only when the lines close on a grand total both
readers read the same. Synthetic placeholder values only."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from reconbench_core.extraction.merge import (
    CROSS_CHECK_KEY,
    DERIVED_FROM_LINES,
    OCR_BREAKS_ARITHMETIC,
    OCR_READING_KEY,
    merge_readings,
)
from reconbench_core.extraction.vision import (
    SentPage,
    VisionCheck,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
)
from reconbench_core.schema import Document, FieldOrigin, FieldSource, FieldVerification

PAGES = {1: SentPage(1)}
BOX = (100, 100, 120, 300)


def _fv(value: Any, verification: str = "none") -> dict[str, Any]:
    return {
        "value": value,
        "confidence": "0.80",
        "source": "rule",
        "evidence": {},
        "verification": verification,
    }


def _ocr(**header: Any) -> Document:
    fields = {name: _fv(value) for name, value in header.items()}
    return Document.model_validate(
        {
            "header": {"doc_type": "invoice", "extras": {}, **fields},
            "lines": (
                {
                    "line_no": 1,
                    "description": _fv("Widget Alpha"),
                    "amount": _fv("1000.00"),
                },
                {
                    "line_no": 2,
                    "description": _fv("Gadget Beta"),
                    "amount": _fv("500.00"),
                },
            ),
            "needs_verification": True,
        }
    )


def _line(description: str, amount: str, tax: str | None, **more: str) -> VisionLine:
    cells = {"description": description, "amount": amount, **more}
    if tax is not None:
        cells.update({"cgst": tax, "sgst": tax})
    return VisionLine(1, BOX, cells)


def _check(
    *,
    grand: str | None = "1,770.00",
    second_tax: str | None = "45.00",
    extra_fields: tuple[VisionField, ...] = (),
    ocr: Document | None = None,
) -> VisionCheck:
    fields = (VisionField("grand_total", grand, 1, BOX),) if grand is not None else ()
    reading = VisionReading(
        "invoice",
        fields=(*fields, *extra_fields),
        lines=(
            _line("Widget Alpha", "1000.00", "90.00"),
            _line("Gadget Beta", "500.00", second_tax),
        ),
    )
    return check_reading(reading, pages=PAGES, ocr=ocr)


def _cross(result: Any, name: str) -> dict[str, Any] | None:
    return next(
        (i for i in result.document.header.extras[CROSS_CHECK_KEY] if i["field"] == name), None
    )


def _wrong_ocr(**more: Any) -> Document:
    # The rupee sign read as a leading digit: 135.00 read as 2135.00.
    return _ocr(grand_total="1770.00", cgst="2135.00", sgst="2135.00", **more)


def _not_replaced(result: Any) -> None:
    header = result.document.header
    for name in ("cgst", "sgst"):
        field = getattr(header, name)
        assert field is None or field.origin is not FieldOrigin.AI
    for name in ("cgst", "sgst"):
        entry = _cross(result, f"header:{name}")
        assert entry is None or entry["reason"] != OCR_BREAKS_ARITHMETIC


def test_replaced_by_line_tax_sums() -> None:
    ocr = _wrong_ocr()
    result = merge_readings(ocr, _check(ocr=ocr))
    header = result.document.header
    for name in ("cgst", "sgst"):
        field = getattr(header, name)
        assert field.value == Decimal("135.00")
        assert field.origin is FieldOrigin.AI and field.source is FieldSource.AI
        assert field.verification is FieldVerification.NONE
        assert field.verified_by is None
        assert field.confidence is not None and field.confidence < Decimal("0.70")
        entry = _cross(result, f"header:{name}")
        assert entry is not None
        assert entry["outcome"] == "ocr_kept"
        assert entry["ocr"] == "2135.00" and entry["ai"] is None
        assert entry["reason"] == OCR_BREAKS_ARITHMETIC
        assert name in header.extras["review_fields"]
    # taxable total missing everywhere: the sum of the line amounts, as an AI value
    assert header.taxable_total is not None and header.taxable_total.value == Decimal("1500.00")
    assert header.taxable_total.origin is FieldOrigin.AI
    assert header.taxable_total.verification is FieldVerification.NONE
    taxable = _cross(result, "header:taxable_total")
    assert taxable is not None and taxable["reason"] == DERIVED_FROM_LINES
    # the OCR reading stays on record
    assert header.extras[OCR_READING_KEY]["cgst"] == "2135.00"


def test_one_kind_replaced_the_other_agreeing_kind_kept() -> None:
    ocr = _ocr(grand_total="1770.00", cgst="2135.00", sgst="135.00")
    result = merge_readings(ocr, _check(ocr=ocr))
    header = result.document.header
    assert header.cgst is not None and header.cgst.origin is FieldOrigin.AI
    assert header.sgst is not None and header.sgst.origin is FieldOrigin.OCR
    assert header.sgst.value == Decimal("135.00")


def test_replaced_when_a_person_verified_the_grand_total() -> None:
    ocr = Document.model_validate(
        {
            "header": {
                "doc_type": "invoice",
                "extras": {},
                "grand_total": _fv("1770.00", "user"),
                "cgst": _fv("2135.00"),
                "sgst": _fv("2135.00"),
            },
            "lines": (),
            "needs_verification": True,
        }
    )
    result = merge_readings(ocr, _check(grand="1,770.00", ocr=ocr))
    assert result.document.header.cgst is not None
    assert result.document.header.cgst.value == Decimal("135.00")


def test_taxable_marked_by_the_line_check_is_replaced_too() -> None:
    # The AI filed the tax-inclusive total as taxable: only that field is marked and left out.
    ocr = _wrong_ocr(taxable_total="1770.00")
    check = _check(
        extra_fields=(VisionField("taxable_total", "1,770.00", 1, BOX),),
        ocr=ocr,
    )
    result = merge_readings(ocr, check)
    taxable = result.document.header.taxable_total
    assert taxable is not None and taxable.value == Decimal("1500.00")
    assert taxable.origin is FieldOrigin.AI
    entry = _cross(result, "header:taxable_total")
    assert entry is not None and entry["reason"] == OCR_BREAKS_ARITHMETIC
    assert entry["ocr"] == "1770.00"


def test_an_unmarked_ocr_taxable_is_kept_even_when_wrong() -> None:
    ocr = _wrong_ocr(taxable_total="1700.00")
    result = merge_readings(ocr, _check(ocr=ocr))
    taxable = result.document.header.taxable_total
    assert taxable is not None and taxable.origin is FieldOrigin.OCR
    assert taxable.value == Decimal("1700.00")


# ------------------------------------------------------------------ not replaced


def test_not_replaced_when_the_ocr_tax_equals_the_line_sum() -> None:
    ocr = _ocr(grand_total="1770.00", cgst="135.00", sgst="135.00")
    result = merge_readings(ocr, _check(ocr=ocr))
    _not_replaced(result)
    assert result.document.header.cgst is not None
    assert result.document.header.cgst.value == Decimal("135.00")
    assert result.document.header.cgst.origin is FieldOrigin.OCR


def test_not_replaced_when_the_ocr_taxes_already_close_the_sum() -> None:
    ocr = _ocr(grand_total="1770.00", cgst="135.40", sgst="134.80")
    result = merge_readings(ocr, _check(ocr=ocr))
    _not_replaced(result)
    assert result.document.header.cgst is not None
    assert result.document.header.cgst.value == Decimal("135.40")


def test_not_replaced_when_only_one_reader_read_the_grand_total() -> None:
    ocr = _wrong_ocr()
    result = merge_readings(ocr, _check(grand=None, ocr=ocr))
    assert _cross(result, "header:grand_total")["outcome"] == "ocr_kept"  # type: ignore[index]
    _not_replaced(result)
    # the AI alone read it
    ocr = _ocr(cgst="2135.00", sgst="2135.00")
    result = merge_readings(ocr, _check(ocr=ocr))
    assert _cross(result, "header:grand_total")["outcome"] == "ai_only"  # type: ignore[index]
    _not_replaced(result)


def test_not_replaced_when_the_readers_disagree_on_the_grand_total() -> None:
    ocr = _ocr(grand_total="1771.00", cgst="2135.00", sgst="2135.00")
    result = merge_readings(ocr, _check(ocr=ocr))
    assert _cross(result, "header:grand_total")["outcome"] == "disagree"  # type: ignore[index]
    _not_replaced(result)


def test_not_replaced_when_a_line_has_no_tax_amount() -> None:
    ocr = _wrong_ocr()
    result = merge_readings(ocr, _check(second_tax=None, ocr=ocr))
    _not_replaced(result)


def test_not_replaced_when_the_lines_do_not_close_on_the_grand_total() -> None:
    ocr = _ocr(grand_total="1800.00", cgst="2135.00", sgst="2135.00")
    result = merge_readings(ocr, _check(grand="1,800.00", ocr=ocr))
    assert _cross(result, "header:grand_total")["outcome"] == "agree"  # type: ignore[index]
    _not_replaced(result)


def test_not_replaced_when_the_ai_read_the_header_taxes_itself() -> None:
    ocr = _wrong_ocr()
    check = _check(
        extra_fields=(
            VisionField("cgst_total", "135.00", 1, BOX),
            VisionField("sgst_total", "135.00", 1, BOX),
        ),
        ocr=ocr,
    )
    result = merge_readings(ocr, check)
    for name in ("cgst", "sgst"):
        entry = _cross(result, f"header:{name}")
        assert entry is not None and entry["outcome"] == "disagree"
        assert entry["reason"] != OCR_BREAKS_ARITHMETIC
        field = getattr(result.document.header, name)
        assert field.value == Decimal("135.00") and field.origin is FieldOrigin.AI


def test_not_replaced_when_the_line_taxes_are_only_the_ocr_reading() -> None:
    ocr = Document.model_validate(
        {
            "header": {
                "doc_type": "invoice",
                "extras": {},
                "grand_total": _fv("1770.00"),
                "cgst": _fv("2135.00"),
                "sgst": _fv("2135.00"),
            },
            "lines": (
                {
                    "line_no": 1,
                    "description": _fv("Widget Alpha"),
                    "amount": _fv("1000.00"),
                    "cgst_amount": _fv("90.00"),
                    "sgst_amount": _fv("90.00"),
                },
                {
                    "line_no": 2,
                    "description": _fv("Gadget Beta"),
                    "amount": _fv("500.00"),
                    "cgst_amount": _fv("45.00"),
                    "sgst_amount": _fv("45.00"),
                },
            ),
            "needs_verification": True,
        }
    )
    result = merge_readings(ocr, _check(second_tax=None, ocr=ocr))
    _not_replaced(result)


@pytest.mark.parametrize("name", ["cgst", "sgst"])
def test_a_missing_ocr_header_tax_is_not_filled(name: str) -> None:
    ocr = _ocr(grand_total="1770.00", **{"sgst" if name == "cgst" else "cgst": "2135.00"})
    result = merge_readings(ocr, _check(ocr=ocr))
    assert getattr(result.document.header, name) is None


def test_not_replaced_when_a_line_has_no_tax_amount_though_the_rest_closes() -> None:
    # 1000 + 90 + 90 + 500 = 1680: closes, but line 2 carries no tax, so it proves nothing.
    ocr = _ocr(grand_total="1680.00", cgst="2135.00", sgst="2135.00")
    result = merge_readings(ocr, _check(grand="1,680.00", second_tax=None, ocr=ocr))
    assert _cross(result, "header:grand_total")["outcome"] == "agree"  # type: ignore[index]
    _not_replaced(result)


def test_not_replaced_when_a_line_amount_is_only_the_ocr_reading() -> None:
    ocr = _wrong_ocr()
    reading = VisionReading(
        "invoice",
        fields=(VisionField("grand_total", "1,770.00", 1, BOX),),
        lines=(
            _line("Widget Alpha", "1000.00", "90.00"),
            VisionLine(
                1,
                BOX,
                {"description": "Gadget Beta", "cgst": "45.00", "sgst": "45.00"},
            ),
        ),
    )
    result = merge_readings(ocr, check_reading(reading, pages=PAGES, ocr=ocr))
    _not_replaced(result)


def test_not_replaced_when_the_ai_read_wrong_header_taxes_itself() -> None:
    ocr = _wrong_ocr()
    check = _check(
        extra_fields=(
            VisionField("cgst_total", "140.00", 1, BOX),
            VisionField("sgst_total", "140.00", 1, BOX),
        ),
        ocr=ocr,
    )
    result = merge_readings(ocr, check)
    for name in ("cgst", "sgst"):
        entry = _cross(result, f"header:{name}")
        assert entry is not None and entry["outcome"] == "disagree"
        assert getattr(result.document.header, name).value == Decimal("140.00")


def test_a_kind_missing_on_one_line_is_not_replaced() -> None:
    # Line 2 carries CGST only: 1500 + 90 + 90 + 45 = 1725 closes; SGST has no full set.
    ocr = _ocr(grand_total="1725.00", cgst="2135.00", sgst="2135.00")
    reading = VisionReading(
        "invoice",
        fields=(VisionField("grand_total", "1,725.00", 1, BOX),),
        lines=(
            _line("Widget Alpha", "1000.00", "90.00"),
            VisionLine(1, BOX, {"description": "Gadget Beta", "amount": "500.00", "cgst": "45.00"}),
        ),
    )
    result = merge_readings(ocr, check_reading(reading, pages=PAGES, ocr=ocr))
    header = result.document.header
    assert header.cgst is not None and header.cgst.value == Decimal("135.00")
    assert header.cgst.origin is FieldOrigin.AI
    assert header.sgst is not None and header.sgst.origin is FieldOrigin.OCR
    assert header.sgst.value == Decimal("2135.00")
