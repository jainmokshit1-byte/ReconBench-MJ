"""KI-025: a printed discount that is a percent of quantity x rate, not rupees.

Synthetic data only. The rule relaxes four checks (s5.line_math, s5.unit_rate,
s5.total_vs_expected, s5.cumulative_po_value) only when the line's own numbers prove the
percent reading and the rupee reading does not close; everything else stays as before.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.schema import CaseResult, CaseStatus, DocType, Document, ReasonCode
from tests.scenarios.test_proof_by_match import _each_value, _read_by_ai
from tests.unit import test_phase4_reconciliation as recon_case

_MATCHED = {CaseStatus.MATCHED, CaseStatus.MATCHED_FLAGS}
_FOUR = ("s5.line_math", "s5.unit_rate", "s5.total_vs_expected", "s5.cumulative_po_value")
_CODES = {
    ReasonCode.MATH_ERROR,
    ReasonCode.RATE_LOW,
    ReasonCode.RATE_HIGH,
    ReasonCode.TOTAL_MISMATCH,
    ReasonCode.PO_VALUE_EXCEEDED,
}


def _po_xml(
    *,
    quantity: str = "10",
    rate: str = "1000",
    amount: str = "8475",
    taxable: str = "8475",
    discount: str | None = "15.25",
) -> str:
    disc = f"<Discount>{discount}</Discount>" if discount is not None else ""
    return (
        "<PurchaseOrder><OrderNo>PO-100</OrderNo><OrderDate>20260115</OrderDate>"
        "<Status>open</Status><Supplier>Acme Supplies</Supplier>"
        f"<TaxableTotal>{taxable}</TaxableTotal>"
        f"<Line><Description>Widget model A</Description><Qty>{quantity}</Qty>"
        f"<Rate>{rate}</Rate>{disc}<Amount>{amount}</Amount></Line></PurchaseOrder>"
    )


def _invoice_xml(
    *,
    quantity: str = "10",
    rate: str = "1000",
    amount: str = "8475",
    discount: str | None = "15.25",
    taxable: str | None = None,
    igst: str | None = None,
    total: str | None = None,
) -> str:
    taxable_value = Decimal(taxable if taxable is not None else amount)
    tax = Decimal(igst) if igst is not None else taxable_value * Decimal("0.18")
    grand = Decimal(total) if total is not None else taxable_value + tax
    disc = f"<Discount>{discount}</Discount>" if discount is not None else ""
    return (
        "<Invoice><InvoiceNo>INV-1</InvoiceNo><InvoiceDate>20260201</InvoiceDate>"
        f"<Supplier>Acme Supplies</Supplier><TaxableTotal>{taxable_value}</TaxableTotal>"
        f"<IGST>{tax}</IGST><InvoiceTotal>{grand}</InvoiceTotal>"
        "<Line><Description>Widget model A</Description>"
        f"<Qty>{quantity}</Qty><Rate>{rate}</Rate>{disc}<Amount>{amount}</Amount></Line></Invoice>"
    )


def _trusted(document: Document) -> Document:
    """The XML parser lowers confidence when a line does not close; test the engine alone."""

    document = _each_value(
        document, lambda value: value.model_copy(update={"confidence": Decimal("0.97")})
    )
    return document.model_copy(update={"needs_verification": False})


def _case(
    invoice_xml: str,
    po_xml: str | None = None,
    *,
    change: Any = None,
    grn_accepted: int = 10,
) -> CaseResult:
    invoice_doc = _trusted(recon_case._document(invoice_xml, DocType.INVOICE))
    if change is not None:
        invoice_doc = change(invoice_doc)
    po_doc = recon_case._document(po_xml or _po_xml(), DocType.PO)
    po = recon_case._record(1, po_doc, DocType.PO)
    grn_doc = recon_case._document(
        recon_case._grn_xml(grn_accepted, accepted=grn_accepted), DocType.GRN
    )
    grn = recon_case._record(2, grn_doc, DocType.GRN)
    invoice = recon_case._record(3, invoice_doc, DocType.INVOICE)
    snapshot = ReconciliationSnapshot(
        documents=(po, grn, invoice),
        links=(
            recon_case._link(10, grn.document_id, po.document_id),
            recon_case._link(11, invoice.document_id, po.document_id),
        ),
    )
    [result] = [
        item
        for item in evaluate(snapshot, ReconciliationConfig(), date(2026, 2, 2))
        if item.invoice_id == invoice.document_id
    ]
    return result


def _checks(result: CaseResult, check_id: str) -> list[Any]:
    return [c for c in result.checks if c.check_id == check_id]


def _codes(result: CaseResult) -> set[ReasonCode]:
    codes = set(result.reason_codes)
    for line in result.lines:
        codes.update(line.reason_codes)
    return codes


def _evidence(result: CaseResult, check_id: str, key: str) -> list[Any]:
    return [c.evidence.get(key) for c in _checks(result, check_id)]


def test_invoice_and_po_both_at_a_percent_discount_raise_none_of_the_four_flags() -> None:
    result = _case(_invoice_xml())

    assert not _CODES & _codes(result), _codes(result)
    assert result.status is CaseStatus.MATCHED
    assert _evidence(result, "s5.line_math", "discount_percent") == ["15.25"]
    assert _evidence(result, "s5.unit_rate", "discount_percent") == ["15.25"]
    assert _evidence(result, "s5.unit_rate", "po_discount_percent") == ["15.25"]
    assert _evidence(result, "s5.total_vs_expected", "discount_percent") == ["15.25"]
    assert result.payable_taxable == Decimal("8475")
    assert result.at_risk == Decimal("0")


def test_the_discount_percent_may_carry_a_little_rounding() -> None:
    # The printed 15.25 is the percent to two places; the amount sits Rs 0.44 off.
    result = _case(
        _invoice_xml(amount="8475.44", taxable="8475.44"),
        _po_xml(amount="8475.44", taxable="8475.44"),
    )

    assert not _CODES & _codes(result), _codes(result)


def test_a_percent_discount_against_a_po_without_one_stays_a_lower_price() -> None:
    result = _case(_invoice_xml(), _po_xml(amount="10000", taxable="10000", discount=None))

    assert ReasonCode.RATE_LOW in _codes(result)
    assert _evidence(result, "s5.line_math", "discount_percent") == ["15.25"]
    assert _evidence(result, "s5.unit_rate", "po_discount_percent") == [None]
    assert ReasonCode.MATH_ERROR not in _codes(result)


def test_a_rupee_discount_that_closes_as_rupees_is_unchanged() -> None:
    # 10 x 1000 - 15.25 = 9984.75
    result = _case(
        _invoice_xml(amount="9984.75"),
        _po_xml(amount="9984.75", taxable="9984.75"),
    )

    for check_id in _FOUR:
        assert all("discount_percent" not in c.evidence for c in _checks(result, check_id))
    assert ReasonCode.MATH_ERROR not in _codes(result)


def test_a_discount_that_fits_neither_reading_is_a_math_error() -> None:
    result = _case(_invoice_xml(amount="9000", taxable="9000"))

    assert ReasonCode.MATH_ERROR in _codes(result)
    assert _evidence(result, "s5.line_math", "discount_percent") == [None]
    assert result.status not in _MATCHED


def test_a_line_both_readings_could_explain_is_left_as_before() -> None:
    # quantity x rate = 100: the percent and rupee readings meet, so no percent is read.
    result = _case(
        _invoice_xml(quantity="10", rate="10", amount="84.75", taxable="84.75"),
        _po_xml(rate="10", amount="84.75", taxable="84.75"),
    )

    assert _evidence(result, "s5.line_math", "discount_percent") == [None]


def test_overbilling_at_the_discounted_rate_is_still_flagged() -> None:
    # 12 units at 1000 less 15.25% = 10170, but only 10 were ordered and received.
    result = _case(_invoice_xml(quantity="12", amount="10170"))

    assert result.status not in _MATCHED
    assert _codes(result) & {ReasonCode.QTY_OVER_PO, ReasonCode.PO_VALUE_EXCEEDED}


def test_a_gross_invoice_against_a_discounted_po_is_compared_gross_to_gross() -> None:
    # Only an invoice line whose own percent proof holds uses the PO's net price; this one
    # has no discount, so today's comparison (gross against gross) stands.
    result = _case(_invoice_xml(amount="10000", discount=None), _po_xml())

    assert ReasonCode.RATE_HIGH not in _codes(result)
    assert _evidence(result, "s5.unit_rate", "po_discount_percent") == [None]


def test_an_invoice_line_with_a_discount_but_no_amount_keeps_the_gross_comparison() -> None:
    xml = _invoice_xml(discount="15.25").replace("<Amount>8475</Amount>", "")
    result = _case(xml, _po_xml())

    assert ReasonCode.RATE_HIGH not in _codes(result)
    assert _evidence(result, "s5.unit_rate", "po_discount_percent") == [None]


def test_a_rounded_percent_leaves_paise_without_a_false_flag() -> None:
    # 7 x 1183 = 8281; 15.25% off is 7018.1475, printed rounded down to 7018.14 on both
    # documents, so rate x (1 - d) exceeds the PO's printed taxable total by paise.
    result = _case(
        _invoice_xml(quantity="7", rate="1183", amount="7018.14"),
        _po_xml(quantity="7", rate="1183", amount="7018.14", taxable="7018.14"),
        grn_accepted=7,
    )

    assert not _CODES & _codes(result), _codes(result)
    assert _evidence(result, "s5.unit_rate", "discount_percent") == ["15.25"]
    assert _evidence(result, "s5.total_vs_expected", "discount_percent") == ["15.25"]


def test_excess_quantity_is_still_caught_on_a_rounded_percent_line() -> None:
    # 8 units billed (net 8020.73, still a 15.25% line) against 7 ordered and received.
    result = _case(
        _invoice_xml(quantity="8", rate="1183", amount="8020.73"),
        _po_xml(quantity="7", rate="1183", amount="7018.14", taxable="7018.14"),
        grn_accepted=7,
    )

    assert result.status not in _MATCHED
    assert _codes(result) & {ReasonCode.QTY_OVER_PO, ReasonCode.PO_VALUE_EXCEEDED}


def test_unverified_ai_values_still_keep_a_discounted_invoice_off_matched() -> None:
    result = _case(_invoice_xml(), change=lambda doc: _each_value(doc, _read_by_ai))

    assert not _CODES & _codes(result), _codes(result)
    assert result.status not in _MATCHED
    assert ReasonCode.AI_VALUE_UNVERIFIED in _codes(result)
