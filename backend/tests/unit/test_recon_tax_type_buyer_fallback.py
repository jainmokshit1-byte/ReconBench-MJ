"""s6.tax_type buyer-state fallback: printed GSTIN, place of supply, then config."""

from __future__ import annotations

from datetime import date

from reconbench_core.normalize.gstin import calculate_gstin_checksum
from reconbench_core.recon import (
    ReconciliationConfig,
    ReconciliationSnapshot,
    evaluate,
)
from reconbench_core.schema import CheckOutcome, DocType, ReasonCode
from test_phase4_reconciliation import (
    _document,
    _grn_xml,
    _link,
    _po_xml,
    _record,
)


def _gstin(state: str, body: str = "ZZZFZ0011Z1Z") -> str:
    head = state + body
    return head + calculate_gstin_checksum(head)


def _invoice(
    supplier_state: str,
    *,
    igst: int = 0,
    split: int = 0,
    buyer_state: str | None = None,
    place_of_supply: str | None = None,
) -> str:
    taxable = 480000
    tax = igst + 2 * split
    parts = [
        "<Invoice><InvoiceNo>INV-TT</InvoiceNo><InvoiceDate>20260201</InvoiceDate>"
        "<Supplier>Acme Supplies</Supplier>",
        f"<GSTIN>{_gstin(supplier_state)}</GSTIN>",
    ]
    if buyer_state:
        parts.append(f"<BuyerGSTIN>{_gstin(buyer_state, 'BBPFU0939F1Z')}</BuyerGSTIN>")
    if place_of_supply:
        parts.append(f"<PlaceOfSupply>{place_of_supply}</PlaceOfSupply>")
    parts.append(f"<TaxableTotal>{taxable}</TaxableTotal>")
    if igst:
        parts.append(f"<IGST>{igst}</IGST>")
    if split:
        parts.append(f"<CGST>{split}</CGST><SGST>{split}</SGST>")
    parts.append(
        f"<InvoiceTotal>{taxable + tax}</InvoiceTotal><Line><Description>Widget model A"
        "</Description><Qty>10</Qty><Rate>48000</Rate><Amount>480000</Amount></Line></Invoice>"
    )
    return "".join(parts)


def _case(invoice_xml: str, buyer_entities: tuple[str, ...]):
    po = _record(1, _document(_po_xml().replace("20260101", "20260115"), DocType.PO), DocType.PO)
    grn = _record(2, _document(_grn_xml(10, accepted=10), DocType.GRN), DocType.GRN)
    invoice = _record(3, _document(invoice_xml, DocType.INVOICE), DocType.INVOICE)
    snapshot = ReconciliationSnapshot(
        documents=(po, grn, invoice),
        links=(
            _link(10, grn.document_id, po.document_id),
            _link(11, invoice.document_id, po.document_id),
        ),
    )
    config = ReconciliationConfig(buyer_entities=buyer_entities)
    return evaluate(snapshot, config, date(2026, 2, 2))[0]


def _tax_type_warns(result) -> bool:
    return (
        any(
            check.check_id == "s6.tax_type" and check.result is CheckOutcome.WARN
            for check in result.checks
        )
        and ReasonCode.TAX_TYPE_MISMATCH in result.reason_codes
    )


def _no_tax_type_check(result) -> bool:
    return not any(check.check_id == "s6.tax_type" for check in result.checks) and (
        ReasonCode.TAX_TYPE_MISMATCH not in result.reason_codes
    )


def test_config_buyer_state_same_as_supplier_with_igst_warns() -> None:
    result = _case(_invoice("27", igst=86400), (_gstin("27", "BBPFU0939F1Z"),))

    assert _tax_type_warns(result)


def test_config_buyer_state_differs_from_supplier_with_split_tax_warns() -> None:
    result = _case(_invoice("29", split=43200), (_gstin("27", "BBPFU0939F1Z"),))

    assert _tax_type_warns(result)


def test_config_buyer_state_same_state_split_tax_is_fine() -> None:
    result = _case(_invoice("27", split=43200), (_gstin("27", "BBPFU0939F1Z"),))

    assert _no_tax_type_check(result)


def test_config_buyer_entities_in_two_states_leave_state_unknown() -> None:
    entities = (_gstin("27", "BBPFU0939F1Z"), _gstin("29", "CCPFU0939F1Z"))
    result = _case(_invoice("27", igst=86400), entities)

    assert _no_tax_type_check(result)


def test_printed_buyer_gstin_wins_over_config() -> None:
    result = _case(
        _invoice("29", split=43200, buyer_state="29"),
        (_gstin("27", "CCPFU0939F1Z"),),
    )

    assert _no_tax_type_check(result)


def test_place_of_supply_wins_over_config() -> None:
    result = _case(
        _invoice("29", split=43200, place_of_supply="29"),
        (_gstin("27", "CCPFU0939F1Z"),),
    )

    assert _no_tax_type_check(result)
