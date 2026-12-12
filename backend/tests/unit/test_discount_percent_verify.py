"""KI-025: the line solver and the OCR extraction accept a percent discount (synthetic)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from reconbench_core.extraction import verify
from reconbench_core.extraction.extract import REVIEW_FLOOR, extract_document
from reconbench_core.extraction.verify import LineNumbers, Num, Status, solve_line
from reconbench_core.normalize import discount_percent
from reconbench_core.schema import DocType
from tests.support.layouts import document, gstin, page, row

D = Decimal


def _line(q: str, r: str, a: str, discount: str) -> LineNumbers:
    return LineNumbers(Num(D(q)), Num(D(r)), Num(D(a)), discount=Num(D(discount)))


def test_a_percent_discount_line_is_confirmed_without_changing_a_value() -> None:
    line = solve_line(_line("10", "1000", "8475.44", "15.25"))

    assert line.verified
    assert line.discount.status is Status.CONFIRMED
    assert (line.quantity.value, line.rate.value, line.amount.value) == (
        D("10"),
        D("1000"),
        D("8475.44"),
    )


def test_a_rupee_discount_line_is_solved_as_before() -> None:
    # Unchanged: a discount is an adjustment that must itself be verified first, so the
    # rupee reading alone does not confirm the line (with or without the percent rule).
    line = solve_line(_line("10", "1000", "9984.75", "15.25"))

    assert not line.verified
    assert line.discount.status is Status.UNVERIFIED


def test_a_discount_fitting_neither_reading_is_not_verified() -> None:
    line = solve_line(_line("10", "1000", "9000.00", "15.25"))

    assert not line.verified
    assert line.amount.status is Status.UNVERIFIED


def test_a_line_both_readings_explain_is_not_read_as_a_percent() -> None:
    assert (
        discount_percent(
            D("10"), D("10"), D("84.75"), D("15.25"), within=lambda a, e: abs(a - e) <= 1
        )
        is None
    )


@pytest.mark.parametrize("discount", ["0", "100", "-5", "150"])
def test_the_percent_must_lie_between_zero_and_a_hundred(discount: str) -> None:
    assert (
        discount_percent(
            D("10"), D("1000"), D("8475"), D(discount), within=lambda a, e: abs(a - e) <= 1
        )
        is None
    )


def _ocr_invoice():  # type: ignore[no-untyped-def]
    return document(
        page(
            row(100, (1000, "TAX INVOICE")),
            row(200, (1500, "Invoice No."), (1900, "Dated")),
            row(250, (1500, "SYN-INV-0042"), (1900, "05/08/2026")),
            row(400, (100, f"GSTIN: {gstin('29ZZZCZ0008Z1Z')}")),
            row(
                900,
                (100, "Sl"),
                (300, "Description of Goods"),
                (1300, "Quantity"),
                (1550, "Rate"),
                (1800, "Disc. %"),
                (2150, "Amount"),
            ),
            row(
                980,
                (100, "1"),
                (300, "Synthetic widget"),
                (1300, "10 No"),
                (1550, "1,000.00"),
                (2150, "8,475.00"),
            ),
            row(980, (1800, "15.25"), conf=35),
            row(1060, (700, "CGST"), (2150, "762.75")),
            row(1140, (700, "SGST"), (2150, "762.75")),
            row(1240, (700, "Total"), (1300, "10 No"), (2150, "10,000.50")),
        )
    )


def _line_confidences(extraction) -> dict[str, Decimal]:  # type: ignore[no-untyped-def]
    [line] = extraction.document.lines
    return {
        name: getattr(line, name).confidence
        for name in ("quantity", "rate", "amount", "discount")
        if getattr(line, name) is not None
    }


def test_an_ocr_read_percent_discount_line_no_longer_lowers_the_gate(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    extraction = extract_document(_ocr_invoice(), doc_type=DocType.INVOICE)
    assert extraction is not None
    with_rule = _line_confidences(extraction)

    monkeypatch.setattr(verify, "discount_percent", lambda *a, **k: None)
    before = extract_document(_ocr_invoice(), doc_type=DocType.INVOICE)
    assert before is not None
    without_rule = _line_confidences(before)

    # The three values Document.confidence counts are all above the floor with the rule; the
    # rate sat below it without. The discount's own (low) confidence is not part of the gate.
    for name in ("quantity", "rate", "amount"):
        assert with_rule[name] >= REVIEW_FLOOR, name
    assert without_rule["rate"] < REVIEW_FLOOR
    assert with_rule["discount"] < REVIEW_FLOOR
    # No stored value changed.
    assert extraction.document.lines[0].rate.value == before.document.lines[0].rate.value
    assert extraction.document.lines[0].discount.value == before.document.lines[0].discount.value
