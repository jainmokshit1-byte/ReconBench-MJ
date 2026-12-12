"""Merge rule: a rules line discount that is the AI's unit rate is not a discount.

Synthetic values only. All four conditions must hold on the paired line (AI read no
discount; rules discount > 0 and equal to the AI rate; AI quantity x rate = amount
within Rs 0.02).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from reconbench_core.extraction.merge import (
    CROSS_CHECK_KEY,
    OCR_DISCOUNT_WAS_AI_RATE,
    merge_readings,
)
from reconbench_core.extraction.vision import (
    AcceptedCell,
    AcceptedLine,
    Box,
    VisionCheck,
)
from reconbench_core.schema import Document, FieldOrigin, ReasonCode

BOX = Box(100, 100, 120, 300)


def _fv(value: Any) -> dict[str, Any]:
    return {"value": value, "confidence": "0.80", "source": "rule", "evidence": {}}


def _ocr(discount: str | None = "50.00", *, rate: str = "50.00") -> Document:
    line: dict[str, Any] = {
        "line_no": 1,
        "description": _fv("Synthetic widget"),
        "quantity": _fv(Decimal("4")),
        "rate": _fv(Decimal(rate)),
        "amount": _fv(Decimal("200.00")),
    }
    if discount is not None:
        line["discount"] = _fv(Decimal(discount))
    return Document.model_validate(
        {
            "header": {"doc_type": "invoice", "extras": {"source": "ocr"}},
            "lines": (line,),
            "needs_verification": True,
            "reason_codes": (ReasonCode.NO_TEXT_LAYER,),
        }
    )


def _check(
    *, rate: str = "50.00", amount: str = "200.00", discount: str | None = None
) -> VisionCheck:
    cells = [
        AcceptedCell("description", "Synthetic widget", "Synthetic widget"),
        AcceptedCell("quantity", "4", Decimal("4")),
        AcceptedCell("rate", rate, Decimal(rate)),
        AcceptedCell("amount", amount, Decimal(amount)),
    ]
    if discount is not None:
        cells.append(AcceptedCell("discount", discount, Decimal(discount)))
    line = AcceptedLine(1, 1, BOX, tuple(cells))
    return VisionCheck(doc_kind="invoice", fields=(), lines=(line,), annotations=(), page_kinds=())


def _discount(result: Any) -> Any:
    return result.document.lines[0].discount


def _cross(result: Any) -> dict[str, Any]:
    return next(
        item
        for item in result.document.header.extras[CROSS_CHECK_KEY]
        if item["field"] == "line:1:discount"
    )


def test_fires_when_all_four_hold() -> None:
    result = merge_readings(_ocr(), _check())
    assert _discount(result) is None
    cross = _cross(result)
    assert cross["outcome"] == "ocr_kept"
    assert cross["reason"] == OCR_DISCOUNT_WAS_AI_RATE
    assert cross["ocr"] == "50.00" and cross["ai"] is None


def test_other_line_fields_are_untouched() -> None:
    line = merge_readings(_ocr(), _check()).document.lines[0]
    assert line.rate is not None and line.rate.value == Decimal("50.00")
    assert line.amount is not None and line.amount.value == Decimal("200.00")
    assert line.quantity is not None and line.quantity.value == Decimal("4")
    assert line.rate.origin is FieldOrigin.AI


def test_not_when_ai_read_a_discount() -> None:
    result = merge_readings(_ocr(), _check(discount="10.00"))
    discount = _discount(result)
    assert discount is not None and discount.value == Decimal("10.00")
    assert _cross(result)["reason"] != OCR_DISCOUNT_WAS_AI_RATE


def test_not_when_rules_discount_differs_from_ai_rate() -> None:
    result = merge_readings(_ocr("20.00"), _check())
    discount = _discount(result)
    assert discount is not None and discount.value == Decimal("20.00")
    assert _cross(result)["reason"] == "not_read"


def test_not_when_ai_quantity_times_rate_misses_amount() -> None:
    result = merge_readings(_ocr(), _check(amount="180.00"))
    discount = _discount(result)
    assert discount is not None and discount.value == Decimal("50.00")
    assert _cross(result)["reason"] == "not_read"


@pytest.mark.parametrize("zero", ["0", "0.00"])
def test_not_when_rules_discount_is_zero(zero: str) -> None:
    result = merge_readings(_ocr(zero), _check(rate=zero, amount="0.00"))
    discount = _discount(result)
    assert discount is not None and discount.value == Decimal(zero)


def test_not_when_rules_have_no_discount() -> None:
    result = merge_readings(_ocr(None), _check())
    assert _discount(result) is None
    assert not any(
        item["field"] == "line:1:discount"
        for item in result.document.header.extras[CROSS_CHECK_KEY]
    )


@pytest.mark.parametrize(
    ("amount", "fires"), [("200.02", True), ("199.98", True), ("200.03", False)]
)
def test_tolerance_boundary_is_two_paise_inclusive(amount: str, fires: bool) -> None:
    result = merge_readings(_ocr(), _check(amount=amount))
    assert (_discount(result) is None) is fires


def test_rules_only_merge_without_ai_lines_keeps_the_discount() -> None:
    check = VisionCheck(doc_kind="invoice", fields=(), lines=(), annotations=(), page_kinds=())
    result = merge_readings(_ocr(), check)
    discount = _discount(result)
    assert discount is not None and discount.value == Decimal("50.00")
