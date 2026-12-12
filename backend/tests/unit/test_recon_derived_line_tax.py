"""D-029 A: a billed line with no printed tax rate proves one through its own tax amounts.

The computed-tax check never runs on a partial sum: with a billed line whose rate is neither
printed nor provable it is not checked (review), never a pass and never a false failure.
Synthetic documents.
"""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.recon import ReconciliationConfig
from reconbench_core.recon.engine import _derived_line_tax_rate
from reconbench_core.schema import CheckOutcome, DocLine, Document, ReasonCode
from tests.unit.test_recon_tax_and_freight import _checks, _codes, _evaluate, _invoice, _with

_CONFIG = ReconciliationConfig()


def _two_lines(
    first: dict[str, str | None],
    second: dict[str, str | None],
    header: dict[str, str | None],
) -> Document:
    """Line 1 bills 10 x 48000; line 2 is a shipping row. Values replaced as given."""

    document = _invoice(header=header)
    base = document.lines[0]
    template = base.amount
    assert template is not None

    def build(line_no: int, values: dict[str, str | None]) -> DocLine:
        blank: dict[str, object] = {
            name: None
            for name in (
                "quantity",
                "rate",
                "amount",
                "discount",
                "tax_rate",
                "cgst_amount",
                "sgst_amount",
                "igst_amount",
            )
        }
        update = {
            **blank,
            **{k: None if v is None else _with(template, v) for k, v in values.items()},
        }
        return base.model_copy(update={"line_no": line_no, **update})

    return document.model_copy(update={"lines": (build(1, first), build(2, second))})


_HEADER: dict[str, str | None] = {
    "taxable_total": "480000",
    "cgst": "43200",
    "sgst": "43200",
    "igst": None,
    "grand_total": "566400",
}
_GOODS: dict[str, str | None] = {
    "quantity": "10",
    "rate": "48000",
    "amount": "480000",
    "cgst_amount": "43200",
    "sgst_amount": "43200",
}
_SHIPPING: dict[str, str | None] = {"amount": "0", "tax_rate": "18"}


def _computed(invoice: Document) -> list[CheckOutcome]:
    return _checks(_evaluate(invoice), "s6.computed_tax")


def _read_check(invoice: Document) -> list[dict[str, object]]:
    return [
        check.evidence
        for check in _evaluate(invoice).checks
        if check.check_id == "s5.header_totals_read"
    ]


def test_a_missing_rate_proved_by_the_line_tax_amounts_passes_the_computed_tax() -> None:
    invoice = _two_lines(_GOODS, _SHIPPING, _HEADER)

    result = _evaluate(invoice)

    assert _computed(invoice) == [CheckOutcome.PASS]
    assert ReasonCode.MATH_ERROR not in _codes(result)
    assert _read_check(invoice) == []


def test_a_missing_rate_proved_by_a_single_igst_amount_passes() -> None:
    goods = {"quantity": "10", "rate": "48000", "amount": "480000", "igst_amount": "86400"}
    header = {**_HEADER, "cgst": None, "sgst": None, "igst": "86400"}

    assert _computed(_two_lines(goods, _SHIPPING, header)) == [CheckOutcome.PASS]


def test_a_derived_rate_that_is_no_configured_slab_is_not_checked() -> None:
    goods = {**_GOODS, "cgst_amount": "40000", "sgst_amount": "40000"}
    header = {**_HEADER, "cgst": "40000", "sgst": "40000", "grand_total": "560000"}
    invoice = _two_lines(goods, _SHIPPING, header)

    result = _evaluate(invoice)

    # Neither a pass nor a failure on the partial sum; the unchecked tax asks for a person.
    assert _computed(invoice) == []
    assert ReasonCode.MATH_ERROR not in _codes(result)
    [evidence] = _read_check(invoice)
    assert evidence["missing"] == ["line_tax_rate"]
    assert evidence["lines_without_tax_rate"] == [1]
    assert ReasonCode.LOW_CONFIDENCE_DATA in _codes(result)


def test_a_billed_line_with_no_rate_and_no_tax_amount_is_not_checked() -> None:
    goods = {"quantity": "10", "rate": "48000", "amount": "480000"}
    invoice = _two_lines(goods, _SHIPPING, _HEADER)

    assert _computed(invoice) == []
    assert _read_check(invoice)[0]["lines_without_tax_rate"] == [1]


def test_a_header_tax_that_differs_from_the_proved_line_taxes_is_still_a_math_error() -> None:
    header = {**_HEADER, "cgst": "50000", "sgst": "50000", "grand_total": "580000"}
    invoice = _two_lines(_GOODS, _SHIPPING, header)

    result = _evaluate(invoice)

    assert _computed(invoice) == [CheckOutcome.FAIL]
    assert ReasonCode.MATH_ERROR in _codes(result)


def test_a_zero_value_line_with_a_rate_adds_nothing_to_the_expected_tax() -> None:
    shipping = {"amount": "0", "tax_rate": "28"}
    invoice = _two_lines({**_GOODS, "tax_rate": "18"}, shipping, _HEADER)

    assert _computed(invoice) == [CheckOutcome.PASS]
    assert _read_check(invoice) == []


def test_a_zero_value_line_with_no_rate_needs_none() -> None:
    invoice = _two_lines({**_GOODS, "tax_rate": "18"}, {"amount": "0"}, _HEADER)

    assert _computed(invoice) == [CheckOutcome.PASS]
    assert _read_check(invoice) == []


def test_a_printed_rate_is_used_as_before() -> None:
    goods = {**_GOODS, "tax_rate": "9", "cgst_amount": "43200", "sgst_amount": "43200"}

    assert _computed(_two_lines(goods, _SHIPPING, _HEADER)) == [CheckOutcome.PASS]


def _line(**values: str) -> DocLine:
    invoice = _two_lines({k: v for k, v in values.items()}, _SHIPPING, _HEADER)
    return invoice.lines[0]


def test_the_derived_rate_tolerance_is_two_paisa() -> None:
    amount = Decimal("1000")
    assert (
        _derived_line_tax_rate(_line(cgst_amount="90.01", sgst_amount="90.01"), amount, _CONFIG)
        == 18
    )
    assert (
        _derived_line_tax_rate(_line(cgst_amount="90.02", sgst_amount="90.01"), amount, _CONFIG)
        is None
    )


def test_two_slabs_that_both_fit_prove_nothing() -> None:
    amount = Decimal("0.1")
    assert _derived_line_tax_rate(_line(cgst_amount="0.01"), amount, _CONFIG) is None


def test_a_zero_tax_or_zero_amount_proves_no_rate() -> None:
    assert (
        _derived_line_tax_rate(_line(cgst_amount="0", sgst_amount="0"), Decimal("100"), _CONFIG)
        is None
    )
    assert _derived_line_tax_rate(_line(cgst_amount="9"), Decimal("0"), _CONFIG) is None


def test_a_zero_tax_proves_no_rate_even_when_a_zero_slab_is_configured() -> None:
    config = ReconciliationConfig(tax_rates=(Decimal("0"), Decimal("5"), Decimal("18")))

    assert _derived_line_tax_rate(_line(cgst_amount="0"), Decimal("100"), config) is None
