"""A PO read without lines is compared by its total; nothing compared is never Matched (HZ-3)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.schema import (
    CaseResult,
    CaseStatus,
    CheckOutcome,
    DocType,
    Document,
    FieldValue,
    ReasonCode,
)
from tests.unit import test_phase4_reconciliation as recon_case


def _header(
    document: Document, values: dict[str, str | None], template: FieldValue[object]
) -> Document:

    def field(value: str | None) -> FieldValue[object] | None:
        return None if value is None else template.model_copy(update={"value": Decimal(value)})

    return document.model_copy(
        update={
            "header": document.header.model_copy(
                update={name: field(value) for name, value in values.items()}
            )
        }
    )


def _evaluate(
    *, po_header: dict[str, str | None], grn_header: dict[str, str | None] | None = None
) -> CaseResult:
    invoice = recon_case._document(recon_case._invoice_xml("INV-4401", 10), DocType.INVOICE)
    po_doc = recon_case._document(recon_case._po_xml().replace("20260101", "20260115"), DocType.PO)
    template = invoice.lines[0].amount
    assert template is not None
    po_doc = _header(po_doc, po_header, template).model_copy(update={"lines": ()})
    grn_doc = recon_case._document(recon_case._grn_xml(10, accepted=10), DocType.GRN)
    grn_doc = _header(grn_doc, grn_header or {}, template).model_copy(update={"lines": ()})
    po = recon_case._record(1, po_doc, DocType.PO)
    grn = recon_case._record(2, grn_doc, DocType.GRN)
    record = recon_case._record(3, invoice, DocType.INVOICE)
    snapshot = ReconciliationSnapshot(
        documents=(po, grn, record),
        links=(
            recon_case._link(10, grn.document_id, po.document_id),
            recon_case._link(11, record.document_id, po.document_id),
        ),
    )
    return evaluate(snapshot, ReconciliationConfig(), date(2026, 2, 2))[0]


def _line_checks(result: CaseResult, check_id: str) -> list[CheckOutcome]:
    return [c.result for line in result.lines for c in line.checks if c.check_id == check_id]


def _codes(result: CaseResult) -> set[ReasonCode]:
    return set(result.reason_codes) | {c for line in result.lines for c in line.reason_codes}


def test_a_po_without_lines_whose_total_agrees_is_matched_and_payable() -> None:
    result = _evaluate(po_header={"taxable_total": "480000", "grand_total": "566400"})

    assert _line_checks(result, "s5.po_total") == [CheckOutcome.PASS]
    assert result.status is CaseStatus.MATCHED
    assert result.payable_taxable == Decimal("480000")


def test_an_invoice_above_the_po_total_is_rate_high() -> None:
    result = _evaluate(po_header={"taxable_total": "470000", "grand_total": "554600"})

    assert _line_checks(result, "s5.po_total") == [CheckOutcome.FAIL]
    assert ReasonCode.RATE_HIGH in _codes(result)
    assert result.status is not CaseStatus.MATCHED


def test_the_grn_total_is_used_when_the_po_has_no_total() -> None:
    result = _evaluate(
        po_header={"taxable_total": None, "grand_total": None},
        grn_header={"taxable_total": "480000", "grand_total": "566400"},
    )

    assert _line_checks(result, "s5.po_total") == [CheckOutcome.PASS]
    assert result.status is CaseStatus.MATCHED
    assert result.payable_taxable == Decimal("480000")


def test_nothing_to_compare_is_never_matched() -> None:
    result = _evaluate(
        po_header={"taxable_total": None, "grand_total": None},
        grn_header={"taxable_total": None, "grand_total": None},
    )

    assert _line_checks(result, "s5.po_total") == [CheckOutcome.REVIEW]
    assert result.status is CaseStatus.NEEDS_REVIEW
    assert result.payable_taxable == Decimal("0")
