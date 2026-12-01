"""D-023: descriptive AI values no payment check depends on stop holding an invoice.

Policy ``descriptive_ai_values`` (default off). Only the supplier name (when the verified
GSTIN and every linked PO's vendor agree) and an aligned line's description, uom, hsn_sac
and item_code are set aside. Every payment value stays checked.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from reconbench_core.align import AlignmentResult
from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.recon import engine as recon_engine
from reconbench_core.schema import (
    AlignmentState,
    CaseResult,
    CaseStatus,
    DocType,
    Document,
    FieldVerification,
    LinkState,
    ReasonCode,
)
from tests.scenarios.test_proof_by_match import (
    _GSTIN,
    _ai_invoice,
    _downgraded_link,
    _header,
    _po,
    _read_by_ai,
)
from tests.unit import test_phase4_reconciliation as recon_case

_ON = ReconciliationConfig(descriptive_ai_values="on")
_OFF = ReconciliationConfig()
_MATCHED = {CaseStatus.MATCHED, CaseStatus.MATCHED_FLAGS}
_OTHER_VENDOR = UUID(int=501)


def _ai(document: Document, *names: str) -> Document:
    """Mark the named header values (``vendor_name``) and line-1 values (``line 1 uom``) AI-read."""

    header_changes: dict[str, Any] = {}
    line_changes: dict[str, Any] = {}
    for name in names:
        if name.startswith("line 1 "):
            line_changes[name.removeprefix("line 1 ")] = getattr(document.lines[0], name[7:])
        else:
            header_changes[name] = _read_by_ai(getattr(document.header, name))
    header = document.header.model_copy(update=header_changes)
    line = document.lines[0].model_copy(
        update={name: _read_by_ai(value) for name, value in line_changes.items()}
    )
    return document.model_copy(update={"header": header, "lines": (line,)})


def _with_line_values(document: Document, **values: str) -> Document:
    """Add descriptive line values the XML fixture does not carry."""

    [line] = document.lines
    like = line.description
    assert like is not None
    changed = line.model_copy(
        update={name: like.model_copy(update={"value": value}) for name, value in values.items()}
    )
    return document.model_copy(update={"lines": (changed,)})


def _rules_invoice(**header: object) -> Document:
    document = recon_case._document(recon_case._invoice_xml("INV-2201", 10), DocType.INVOICE)
    return _header(document, **{"vendor_gstin": _GSTIN, "po_refs": ("PO-100",), **header})


def _run(
    invoice: Document,
    *,
    config: ReconciliationConfig = _ON,
    po: Document | None = None,
    po_vendor: UUID | None = None,
    invoice_vendor: UUID | None = None,
    grn_accepted: int = 10,
) -> CaseResult:
    po_record = recon_case._record(1, po or _po(), DocType.PO)
    if po_vendor is not None:
        po_record = po_record.model_copy(update={"vendor_id": po_vendor})
    record = recon_case._record(3, invoice, DocType.INVOICE)
    if invoice_vendor is not None:
        record = record.model_copy(update={"vendor_id": invoice_vendor})
    grn = recon_case._record(
        2,
        recon_case._document(recon_case._grn_xml(grn_accepted, accepted=grn_accepted), DocType.GRN),
        DocType.GRN,
    )
    links = (
        _downgraded_link(11, record.document_id, po_record.document_id, state=LinkState.AUTO),
        recon_case._link(10, grn.document_id, po_record.document_id),
    )
    snapshot = ReconciliationSnapshot(documents=(po_record, record, grn), links=links)
    results = evaluate(snapshot, config, date(2026, 2, 2))
    [result] = [item for item in results if item.invoice_id == record.document_id]
    return result


def _dump(result: CaseResult) -> dict[str, Any]:
    # The rules hash fingerprints the config, so it differs when only the policy differs.
    data = result.model_dump(exclude={"rules_hash", "lines"})
    data["lines"] = [line.model_dump(exclude={"rules_hash"}) for line in result.lines]
    return data


def _check(result: CaseResult, check_id: str = "s1.ai_values_verified") -> Any:
    found = [check for check in result.checks if check.check_id == check_id]
    return found[0] if found else None


def _set_aside(result: CaseResult) -> list[str]:
    check = _check(result)
    assert check is not None
    return [item["field"] for item in check.evidence["set_aside"]]


# --- off changes nothing ---------------------------------------------------------------


def test_default_is_off() -> None:
    assert ReconciliationConfig().descriptive_ai_values == "off"


def test_off_keeps_every_ai_value_in_review() -> None:
    result = _run(_ai(_rules_invoice(), "vendor_name", "line 1 description"), config=_OFF)

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.AI_VALUE_UNVERIFIED in result.reason_codes
    check = _check(result)
    assert check.evidence["fields"] == ["vendor_name", "line 1 description"]
    assert "set_aside" not in check.evidence


def test_off_orders_checks_as_before() -> None:
    result = _run(_ai(_rules_invoice(), "vendor_name"), config=_OFF)
    ids = [check.check_id for check in result.checks]
    assert ids.index("s1.ai_values_verified") < ids.index("s5.taxable_sum")


@pytest.mark.parametrize("names", [(), ("vendor_name",), ("line 1 description", "doc_no")])
def test_on_without_anything_to_set_aside_equals_off(names: tuple[str, ...]) -> None:
    invoice = _ai(_rules_invoice(), *names)
    if "vendor_name" in names:
        invoice = _ai(invoice, "vendor_gstin")  # gstin AI-read: vendor_name must stay
    off, on = _run(invoice, config=_OFF), _run(invoice, config=_ON)
    if "line 1 description" in names:
        # The description is set aside, but doc_no keeps the case in review: same status.
        assert on.status == off.status
    else:
        assert _dump(on) == _dump(off)


# --- on: what is set aside --------------------------------------------------------------


def test_on_vendor_name_and_aligned_description_no_longer_hold_the_invoice() -> None:
    result = _run(_ai(_rules_invoice(), "vendor_name", "line 1 description"))

    assert ReasonCode.AI_VALUE_UNVERIFIED not in result.reason_codes
    check = _check(result)
    assert check.result.value == "pass"
    assert check.code is None
    assert sorted(_set_aside(result)) == ["line 1 description", "vendor_name"]
    assert all(item["reason"] for item in check.evidence["set_aside"])
    # Every other check passed, so this is the one case that may reach Matched.
    assert result.status is CaseStatus.MATCHED
    assert all(line.status is CaseStatus.MATCHED for line in result.lines)


def test_on_sets_aside_uom_hsn_and_item_code_of_an_aligned_line() -> None:
    invoice = _with_line_values(_rules_invoice(), uom="NOS", hsn_sac="8471", item_code="W-A")
    result = _run(_ai(invoice, "line 1 uom", "line 1 hsn_sac", "line 1 item_code"))

    assert result.status is CaseStatus.MATCHED
    assert sorted(_set_aside(result)) == ["line 1 hsn_sac", "line 1 item_code", "line 1 uom"]


def test_on_sets_aside_only_what_qualifies_and_lists_the_rest() -> None:
    result = _run(_ai(_rules_invoice(), "vendor_name", "doc_no"))

    check = _check(result)
    assert check.result.value == "review"
    assert check.evidence["fields"] == ["doc_no"]
    assert _set_aside(result) == ["vendor_name"]
    assert ReasonCode.AI_VALUE_UNVERIFIED in result.reason_codes
    assert result.status is CaseStatus.NEEDS_REVIEW


# --- vendor name conditions ------------------------------------------------------------


def test_vendor_name_stays_when_the_gstin_is_ai_read_and_unverified() -> None:
    result = _run(_ai(_rules_invoice(), "vendor_name", "vendor_gstin"))

    assert _check(result).evidence["fields"] == ["vendor_name", "vendor_gstin"]
    assert result.status is CaseStatus.NEEDS_REVIEW


def test_vendor_name_goes_when_the_gstin_was_verified() -> None:
    invoice = _ai(_rules_invoice(), "vendor_name", "vendor_gstin")
    gstin = invoice.header.vendor_gstin.model_copy(update={"verification": FieldVerification.USER})
    invoice = invoice.model_copy(
        update={"header": invoice.header.model_copy(update={"vendor_gstin": gstin})}
    )

    assert _set_aside(_run(invoice)) == ["vendor_name"]


def test_vendor_name_stays_when_there_is_no_gstin() -> None:
    invoice = _ai(_rules_invoice(vendor_gstin=None), "vendor_name")
    result = _run(invoice)

    assert _check(result).evidence["fields"] == ["vendor_name"]
    assert result.status is CaseStatus.NEEDS_REVIEW


def test_vendor_name_stays_when_the_po_has_another_vendor() -> None:
    result = _run(_ai(_rules_invoice(), "vendor_name"), po_vendor=_OTHER_VENDOR)

    assert _check(result).evidence["fields"] == ["vendor_name"]
    assert result.status is not CaseStatus.MATCHED


def test_vendor_name_stays_when_the_invoice_vendor_is_not_resolved() -> None:
    record_vendor_none = _ai(_rules_invoice(), "vendor_name")
    po_record = recon_case._record(1, _po(), DocType.PO)
    record = recon_case._record(3, record_vendor_none, DocType.INVOICE).model_copy(
        update={"vendor_id": None}
    )
    snapshot = ReconciliationSnapshot(
        documents=(po_record, record),
        links=(_downgraded_link(11, record.document_id, po_record.document_id),),
    )
    [result] = evaluate(snapshot, _ON, date(2026, 2, 2))

    assert "vendor_name" in _check(result).evidence["fields"]


# --- line conditions -------------------------------------------------------------------


def test_description_stays_when_the_line_is_not_on_the_po() -> None:
    invoice = _ai(_rules_invoice(), "line 1 description")
    [line] = invoice.lines
    other = line.description.model_copy(update={"value": "Completely different gadget"})
    invoice = invoice.model_copy(
        update={"lines": (line.model_copy(update={"description": _read_by_ai(other)}),)}
    )
    result = _run(invoice)

    assert result.lines[0].alignment_state is AlignmentState.NOT_ON_PO
    assert _check(result).evidence["fields"] == ["line 1 description"]
    assert result.status is not CaseStatus.MATCHED


def test_description_stays_when_the_line_match_is_unsure(monkeypatch: pytest.MonkeyPatch) -> None:
    real = recon_engine.align_lines

    def unsure(*args: Any, **kwargs: Any) -> list[AlignmentResult]:
        return [
            item.model_copy(update={"state": AlignmentState.UNSURE})
            for item in real(*args, **kwargs)
        ]

    monkeypatch.setattr(recon_engine, "align_lines", unsure)
    result = _run(_ai(_rules_invoice(), "line 1 description"))

    assert _check(result).evidence["fields"] == ["line 1 description"]
    assert result.status is not CaseStatus.MATCHED


@pytest.mark.parametrize("name", ["quantity", "rate", "amount"])
def test_line_payment_values_are_never_set_aside(name: str) -> None:
    result = _run(_ai(_rules_invoice(), "line 1 description", f"line 1 {name}"))

    check = _check(result)
    assert check.evidence["fields"] == [f"line 1 {name}"]
    assert _set_aside(result) == ["line 1 description"]
    assert ReasonCode.AI_VALUE_UNVERIFIED in result.reason_codes
    assert result.status is CaseStatus.NEEDS_REVIEW


@pytest.mark.parametrize(
    "name", ["doc_no", "doc_date", "vendor_gstin", "grand_total", "taxable_total", "po_refs"]
)
def test_header_anchors_and_totals_are_never_set_aside(name: str) -> None:
    result = _run(_ai(_rules_invoice(), name))

    assert _check(result).evidence["fields"] == [name]
    assert "set_aside" not in _check(result).evidence
    assert result.status is CaseStatus.NEEDS_REVIEW


def test_irn_and_e_way_bill_no_stay_in_review() -> None:
    # irn feeds the duplicate check; e_way_bill_no is read by mapping/links.py (reverse-lookup
    # ignore list and source text), so it is not set aside either.
    invoice = _rules_invoice()
    like = invoice.header.doc_no
    header = invoice.header.model_copy(
        update={
            "irn": _read_by_ai(like.model_copy(update={"value": "a" * 64})),
            "e_way_bill_no": _read_by_ai(like.model_copy(update={"value": "123456789012"})),
        }
    )
    result = _run(invoice.model_copy(update={"header": header}))

    assert sorted(_check(result).evidence["fields"]) == ["e_way_bill_no", "irn"]
    assert result.status is CaseStatus.NEEDS_REVIEW


# --- hard zero: a wrong value is never Matched ----------------------------------------


def test_a_wrong_amount_never_becomes_matched() -> None:
    invoice = recon_case._document(
        recon_case._invoice_xml("INV-2201", 10, rate=Decimal("49000")), DocType.INVOICE
    )
    invoice = _header(invoice, vendor_gstin=_GSTIN, po_refs=("PO-100",))
    result = _run(_ai(invoice, "vendor_name", "line 1 description"))

    assert result.status not in _MATCHED


def test_a_quantity_over_the_receipt_never_becomes_matched() -> None:
    invoice = recon_case._document(recon_case._invoice_xml("INV-2201", 12), DocType.INVOICE)
    invoice = _header(invoice, vendor_gstin=_GSTIN, po_refs=("PO-100",))
    result = _run(_ai(invoice, "vendor_name", "line 1 description"))

    assert result.status not in _MATCHED


def test_a_failed_check_still_blocks_when_descriptive_values_are_set_aside() -> None:
    result = _run(
        _ai(_rules_invoice(), "vendor_name", "line 1 description"), po_vendor=_OTHER_VENDOR
    )

    assert result.status not in _MATCHED


# --- the proof path uses the same filtered list ---------------------------------------


def test_proof_by_match_lists_the_filtered_ai_values() -> None:
    config = ReconciliationConfig(proof_by_match="on", descriptive_ai_values="on")
    invoice = _ai_invoice()
    # Verify the GSTIN so the vendor name qualifies; every other value stays AI-read.
    gstin = invoice.header.vendor_gstin.model_copy(
        update={"verification": FieldVerification.SYSTEM_CHECK}
    )
    invoice = invoice.model_copy(
        update={"header": invoice.header.model_copy(update={"vendor_gstin": gstin})}
    )
    po_record = recon_case._record(1, _po(), DocType.PO)
    record = recon_case._record(3, invoice, DocType.INVOICE)
    grn = recon_case._record(
        2,
        recon_case._document(recon_case._grn_xml(10, accepted=10), DocType.GRN),
        DocType.GRN,
    )
    snapshot = ReconciliationSnapshot(
        documents=(po_record, record, grn),
        links=(
            _downgraded_link(11, record.document_id, po_record.document_id),
            recon_case._link(10, grn.document_id, po_record.document_id),
        ),
    )
    [result] = evaluate(snapshot, config, date(2026, 2, 2))

    proof = _check(result, "s1.proved_by_match")
    assert proof is not None, [c.check_id for c in result.checks]
    assert "vendor_name" not in proof.evidence["ai_values"]
    assert "line 1 description" not in proof.evidence["ai_values"]
    assert "line 1 quantity" in proof.evidence["ai_values"]
    assert result.status is CaseStatus.MATCHED


def test_set_aside_helper_keeps_everything_not_listed() -> None:
    kept, aside = recon_engine._set_aside_descriptive(
        ("vendor_name", "line 1 description", "line 2 uom", "line 1 quantity", "doc_no"),
        vendor_agrees=False,
        aligned_lines=frozenset({1}),
    )
    assert kept == ("vendor_name", "line 2 uom", "line 1 quantity", "doc_no")
    assert list(aside) == ["line 1 description"]
