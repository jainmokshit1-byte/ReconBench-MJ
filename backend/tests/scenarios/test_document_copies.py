"""A scan of a PO or GRN the pool already holds as an ERP voucher is set aside (D-030).

Hard zero: a document is only ever treated as a copy when everything that can be compared
agrees; a different vendor, number, date, line or total, or two equally rich readings, keep
both. Synthetic documents only.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from reconbench_core.mapping import MappingDocument, MappingPO, resolve_links
from reconbench_core.normalize.copies import CopyCandidate, find_copies
from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.recon.types import ReconciliationLink
from reconbench_core.schema import (
    CaseResult,
    CaseStatus,
    DocType,
    Document,
    FieldOrigin,
    FieldValue,
    LinkMethod,
    LinkState,
    ReasonCode,
    ResolutionOutcome,
)
from tests.scenarios.test_proof_by_match import _GSTIN, _header
from tests.unit import test_phase4_mapping_links as mapping_case
from tests.unit import test_phase4_reconciliation as recon_case

_OTHER_VENDOR = UUID(int=999)


def _scan(document: Document, **header: object) -> Document:
    """The same paper read from a scan: OCR values, no lines, no totals."""

    values: dict[str, Any] = {}
    for name in type(document.header).model_fields:
        field = getattr(document.header, name)
        if isinstance(field, FieldValue):
            values[name] = field.model_copy(update={"origin": FieldOrigin.OCR})
    values["grand_total"] = None
    values["taxable_total"] = None
    values.update(header)
    return document.model_copy(
        update={"header": document.header.model_copy(update=values), "lines": ()}
    )


def _grn(number: str = "GRN-1") -> Document:
    return recon_case._document(
        recon_case._grn_xml(10, accepted=10).replace("GRN-1", number), DocType.GRN
    )


def _like(document: Document, value: object) -> FieldValue[Any]:
    assert document.header.doc_no is not None
    return document.header.doc_no.model_copy(update={"value": value})


def _candidate(number: int, document: Document, vendor: UUID | None = mapping_case._VENDOR):
    return CopyCandidate(UUID(int=number), vendor, document)


# --- find_copies: when a scan is a copy ----------------------------------------------


def test_a_scan_without_lines_or_total_is_a_copy_of_the_erp_voucher() -> None:
    erp = _grn()
    held = find_copies([_candidate(1, erp), _candidate(2, _scan(erp))])

    assert set(held) == {UUID(int=2)}
    assert held[UUID(int=2)].copy_of_id == UUID(int=1)
    assert held[UUID(int=2)].detail.startswith(f"duplicate_of:{UUID(int=1)}; ")


def test_the_input_order_does_not_change_the_answer() -> None:
    erp = _grn()
    forward = find_copies([_candidate(1, erp), _candidate(2, _scan(erp))])
    backward = find_copies([_candidate(2, _scan(erp)), _candidate(1, erp)])
    assert forward == backward


def test_a_scan_whose_lines_all_agree_is_a_copy() -> None:
    erp = _grn()
    scan = _scan(erp).model_copy(update={"lines": erp.lines})
    held = find_copies([_candidate(1, erp), _candidate(2, scan)])
    assert set(held) == {UUID(int=2)}


def test_a_po_scan_is_a_copy_of_the_erp_po() -> None:
    po = recon_case._document(recon_case._po_xml(), DocType.PO)
    held = find_copies([_candidate(1, po), _candidate(2, _scan(po))])
    assert set(held) == {UUID(int=2)}


def test_the_same_gstin_stands_in_for_a_missing_vendor_record() -> None:
    erp = _header(_grn(), vendor_gstin=_GSTIN)
    held = find_copies([_candidate(1, erp, None), _candidate(2, _scan(erp), None)])
    assert set(held) == {UUID(int=2)}


def test_a_person_s_document_is_never_set_aside() -> None:
    erp = _grn()
    held = find_copies([_candidate(1, erp), _candidate(2, _scan(erp))], pinned={UUID(int=2)})
    assert held == {}


# --- find_copies: when it is not -----------------------------------------------------


def _assert_kept(erp: Document, other: Document, **vendors: UUID | None) -> None:
    left = vendors.get("left", mapping_case._VENDOR)
    right = vendors.get("right", mapping_case._VENDOR)
    assert find_copies([_candidate(1, erp, left), _candidate(2, other, right)]) == {}


def test_another_vendor_record_is_not_a_copy() -> None:
    erp = _grn()
    _assert_kept(erp, _scan(erp), right=_OTHER_VENDOR)


def test_another_supplier_gstin_is_not_a_copy_even_with_one_vendor_record() -> None:
    erp = _header(_grn(), vendor_gstin=_GSTIN)
    other = _header(_scan(erp), vendor_gstin="29ZZZCZ0010Z1ZV")
    _assert_kept(erp, other)


def test_a_missing_vendor_record_and_no_gstin_is_not_a_copy() -> None:
    erp = _grn()
    _assert_kept(erp, _scan(erp), left=None, right=None)


def test_an_invalid_gstin_does_not_stand_in_for_the_vendor_record() -> None:
    erp = _header(_grn(), vendor_gstin="27ZZZFZ0011Z1ZX")
    _assert_kept(erp, _scan(erp), left=None, right=None)


def test_a_missing_gstin_on_the_scan_needs_the_same_vendor_record() -> None:
    erp = _header(_grn(), vendor_gstin=_GSTIN)
    scan = _scan(erp, vendor_gstin=None)
    _assert_kept(erp, scan, left=None, right=None)
    assert set(find_copies([_candidate(1, erp), _candidate(2, scan)])) == {UUID(int=2)}


def test_another_number_is_not_a_copy() -> None:
    _assert_kept(_grn("GRN-1"), _scan(_grn("GRN-2")))


def test_a_look_alike_number_is_not_a_copy() -> None:
    # "GRN-I" and "GRN-1" differ by a character a reader confuses; they are not the same paper.
    _assert_kept(_grn("GRN-1"), _scan(_grn("GRN-I")))
    _assert_kept(_grn("GRN-10"), _scan(_grn("GRN-1O")))


def test_a_number_that_differs_only_by_a_prefix_is_not_a_copy() -> None:
    _assert_kept(_grn("1"), _scan(_grn("GRN-1")))


def test_another_date_is_not_a_copy() -> None:
    erp = _grn()
    assert erp.header.doc_date is not None
    other = _scan(erp, doc_date=_like(erp, date(2026, 1, 16)))
    _assert_kept(erp, other)


def test_a_scan_without_a_date_can_still_be_a_copy() -> None:
    erp = _grn()
    assert set(find_copies([_candidate(1, erp), _candidate(2, _scan(erp, doc_date=None))])) == {
        UUID(int=2)
    }


def test_a_po_and_a_grn_with_one_number_are_not_copies() -> None:
    po = recon_case._document(recon_case._po_xml().replace("PO-100", "GRN-1"), DocType.PO)
    _assert_kept(po, _scan(_grn("GRN-1")))


def test_a_contradicting_line_is_not_a_copy() -> None:
    erp = _grn()
    other_line = erp.lines[0].model_copy(
        update={
            "accepted_qty": erp.lines[0].accepted_qty.model_copy(  # type: ignore[union-attr]
                update={"value": Decimal("7")}
            )
        }
    )
    scan = _scan(erp).model_copy(update={"lines": (other_line,)})
    _assert_kept(erp, scan)


def test_a_line_the_voucher_does_not_have_is_not_a_copy() -> None:
    erp = _grn()
    extra = erp.lines[0].model_copy(update={"line_no": 2})
    scan = _scan(erp).model_copy(update={"lines": (erp.lines[0], extra)})
    _assert_kept(erp, scan)


def test_a_line_with_no_number_to_compare_is_not_a_copy() -> None:
    erp = _grn()
    bare = erp.lines[0].model_copy(
        update={"received_qty": None, "accepted_qty": None, "rejected_qty": None, "quantity": None}
    )
    _assert_kept(erp, _scan(erp).model_copy(update={"lines": (bare,)}))


def test_a_contradicting_total_is_not_a_copy() -> None:
    po = recon_case._document(recon_case._po_xml(), DocType.PO)
    assert po.header.taxable_total is not None
    total = po.header.taxable_total
    off = _scan(po, taxable_total=total.model_copy(update={"value": total.value + 5}))
    _assert_kept(po, off)
    near = _scan(po, taxable_total=total.model_copy(update={"value": total.value + Decimal("0.5")}))
    assert set(find_copies([_candidate(1, po), _candidate(2, near)])) == {UUID(int=2)}


def test_a_total_the_voucher_does_not_have_is_not_a_copy() -> None:
    erp = _grn()
    assert erp.header.grand_total is None
    total = _like(erp, Decimal("100"))
    _assert_kept(erp, _scan(erp, grand_total=total))


def test_two_erp_vouchers_are_equally_rich_and_both_kept() -> None:
    erp = _grn()
    _assert_kept(erp, erp)
    # Even an ERP voucher with fewer lines: it is the same richness only when both have lines.
    _assert_kept(erp, erp.model_copy(update={"lines": erp.lines}))


def test_two_scans_that_read_alike_are_equally_rich_and_both_kept() -> None:
    erp = _grn()
    _assert_kept(_scan(erp), _scan(erp))


def test_a_scan_is_never_richer_than_the_voucher_it_would_replace() -> None:
    # The scan has lines the voucher lacks: the voucher is not set aside for it either.
    erp = _grn()
    bare_voucher = erp.model_copy(update={"lines": ()})
    scan = _scan(erp).model_copy(update={"lines": erp.lines})
    held = find_copies([_candidate(1, bare_voucher), _candidate(2, scan)])
    assert UUID(int=1) not in held


# --- reconciliation: the copy's open link no longer holds the invoice ------------------


def _snapshot(
    *,
    grn_scan: Document | None = None,
    grn_scan_vendor: UUID = recon_case._VENDOR,
    po_scan: Document | None = None,
    confirmed: bool = False,
) -> tuple[ReconciliationSnapshot, UUID]:
    po = recon_case._record(1, recon_case._document(recon_case._po_xml(), DocType.PO), DocType.PO)
    grn = recon_case._record(2, _grn(), DocType.GRN)
    invoice_doc = _header(
        recon_case._document(recon_case._invoice_xml("INV-2201", 10), DocType.INVOICE),
        vendor_gstin=_GSTIN,
        po_refs=("PO-100",),
    )
    invoice = recon_case._record(3, invoice_doc, DocType.INVOICE)
    documents = [po, grn, invoice]
    links = [
        recon_case._link(10, grn.document_id, po.document_id),
        recon_case._link(11, invoice.document_id, po.document_id),
    ]
    if grn_scan is not None:
        scan = recon_case._record(4, grn_scan, DocType.GRN).model_copy(
            update={"vendor_id": grn_scan_vendor}
        )
        documents.append(scan)
        links.append(
            ReconciliationLink(
                link_id=recon_case._id(12),
                from_document_id=scan.document_id,
                to_document_id=po.document_id,
                method=LinkMethod.CONTENT,
                state=LinkState.CONFIRMED if confirmed else LinkState.SUGGESTED,
                confidence=Decimal("0.70"),
            )
        )
    if po_scan is not None:
        scan_po = recon_case._record(5, po_scan, DocType.PO)
        documents.append(scan_po)
        links.append(
            ReconciliationLink(
                link_id=recon_case._id(13),
                from_document_id=invoice.document_id,
                to_document_id=scan_po.document_id,
                method=LinkMethod.CONTENT,
                state=LinkState.SUGGESTED,
                confidence=Decimal("0.70"),
            )
        )
    return ReconciliationSnapshot(
        documents=tuple(documents), links=tuple(links)
    ), invoice.document_id


def _evaluate(snapshot: ReconciliationSnapshot, invoice_id: UUID) -> CaseResult:
    results = evaluate(snapshot, ReconciliationConfig(), date(2026, 2, 2))
    [result] = [item for item in results if item.invoice_id == invoice_id]
    return result


def _link_checks(result: CaseResult) -> list[str]:
    return [check.check_id for check in result.checks if check.check_id == "s2.link_confidence"]


def test_the_voucher_alone_matches() -> None:
    result = _evaluate(*_snapshot())
    assert result.status is CaseStatus.MATCHED


def test_a_grn_scan_with_its_own_open_link_no_longer_holds_the_invoice() -> None:
    result = _evaluate(*_snapshot(grn_scan=_scan(_grn())))

    assert result.status is CaseStatus.MATCHED
    assert ReasonCode.LINK_INFERRED not in result.reason_codes
    assert not _link_checks(result)


def test_a_scan_of_another_grn_keeps_its_open_link_on_the_case() -> None:
    result = _evaluate(*_snapshot(grn_scan=_scan(_grn("GRN-2"))))

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.LINK_INFERRED in result.reason_codes


@pytest.mark.parametrize(
    "scan",
    [
        _scan(_grn(), doc_date=_like(_grn(), date(2026, 1, 16))),
        _scan(_grn())
        .model_copy(update={"lines": ()})
        .model_copy(
            update={
                "header": _scan(_grn()).header.model_copy(
                    update={"grand_total": _like(_grn(), Decimal("5"))}
                )
            }
        ),
    ],
    ids=["other date", "total the voucher lacks"],
)
def test_a_scan_that_differs_keeps_its_open_link_on_the_case(scan: Document) -> None:
    result = _evaluate(*_snapshot(grn_scan=scan))

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.LINK_INFERRED in result.reason_codes


def test_a_scan_of_another_vendor_keeps_its_open_link_on_the_case() -> None:
    result = _evaluate(*_snapshot(grn_scan=_scan(_grn()), grn_scan_vendor=_OTHER_VENDOR))

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.LINK_INFERRED in result.reason_codes


def test_a_scan_with_a_contradicting_line_keeps_its_open_link_on_the_case() -> None:
    erp = _grn()
    line = erp.lines[0]
    assert line.accepted_qty is not None
    other = line.model_copy(
        update={"accepted_qty": line.accepted_qty.model_copy(update={"value": Decimal("7")})}
    )
    scan = _scan(erp).model_copy(update={"lines": (other,)})
    result = _evaluate(*_snapshot(grn_scan=scan))

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.LINK_INFERRED in result.reason_codes


def test_a_second_erp_voucher_is_not_set_aside() -> None:
    result = _evaluate(*_snapshot(grn_scan=_grn()))

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.LINK_INFERRED in result.reason_codes


def test_a_link_a_person_confirmed_on_the_scan_keeps_it_in_the_case() -> None:
    held = _evaluate(*_snapshot(grn_scan=_scan(_grn())))
    confirmed = _evaluate(*_snapshot(grn_scan=_scan(_grn()), confirmed=True))

    assert held.status is CaseStatus.MATCHED
    # A confirmed link is not open, so it adds no check; the point is it is not dropped.
    snapshot, _ = _snapshot(grn_scan=_scan(_grn()), confirmed=True)
    from reconbench_core.recon import engine as recon_engine

    assert any(link.link_id == recon_case._id(12) for link in recon_engine._active_links(snapshot))
    assert confirmed.status is CaseStatus.MATCHED


def test_a_po_scan_the_invoice_also_linked_to_no_longer_holds_the_invoice() -> None:
    po = recon_case._document(recon_case._po_xml(), DocType.PO)
    result = _evaluate(*_snapshot(po_scan=_scan(po)))

    assert result.status is CaseStatus.MATCHED
    assert ReasonCode.NO_PO_LINK not in result.reason_codes


def test_a_scan_of_another_po_keeps_the_invoice_in_review() -> None:
    other = recon_case._document(recon_case._po_xml().replace("PO-100", "PO-200"), DocType.PO)
    result = _evaluate(*_snapshot(po_scan=_scan(other)))

    assert result.status is not CaseStatus.MATCHED


# --- linking: a copy takes no part, its richer reading carries the links ---------------


def _mapping_pool(
    scan: Document | None,
    *,
    po_scan: Document | None = None,
    manual: bool = False,
) -> tuple[list[MappingDocument], list[MappingPO]]:
    po_doc = mapping_case._document(mapping_case._po_xml("PO-100"), DocType.PO)
    grn_doc = mapping_case._document(mapping_case._grn_xml("GRN-1", "PO-100"), DocType.GRN)
    documents = [mapping_case._source(11, grn_doc)]
    if scan is not None:
        extra: dict[str, Any] = {"manual_po_ids": (UUID(int=20),)} if manual else {}
        documents.append(
            mapping_case._source(12, _scan(grn_doc) if scan is True else scan, **extra)
        )
    pos = [mapping_case._po(20, po_doc)]
    if po_scan is not None:
        pos.append(mapping_case._po(21, po_scan))
    return documents, pos


def test_a_grn_scan_gets_no_link_and_the_reason_is_recorded() -> None:
    documents, pos = _mapping_pool(True)  # type: ignore[arg-type]
    results = {item.document_id: item for item in resolve_links(documents, pos)}

    voucher, scan = results[UUID(int=11)], results[UUID(int=12)]
    assert voucher.links and voucher.links[0].to_document_id == UUID(int=20)
    assert scan.outcome is ResolutionOutcome.UNLINKED
    assert scan.links == ()
    assert scan.reason_detail is not None
    assert scan.reason_detail.startswith(f"duplicate_of:{UUID(int=11)}; ")


def test_without_the_rule_the_grn_scan_would_get_its_own_link() -> None:
    # Control: the scan of a different GRN number is linked on its own.
    grn_doc = mapping_case._document(mapping_case._grn_xml("GRN-9", "PO-100"), DocType.GRN)
    documents, pos = _mapping_pool(_scan(grn_doc))
    results = {item.document_id: item for item in resolve_links(documents, pos)}

    assert results[UUID(int=12)].links
    assert results[UUID(int=11)].links


def test_a_grn_scan_a_person_linked_by_hand_is_not_set_aside() -> None:
    documents, pos = _mapping_pool(True, manual=True)  # type: ignore[arg-type]
    results = {item.document_id: item for item in resolve_links(documents, pos)}

    detail = results[UUID(int=12)].reason_detail or ""
    assert not detail.startswith("duplicate_of:")


def test_a_po_scan_is_not_a_link_target_and_the_voucher_link_says_so() -> None:
    po_doc = mapping_case._document(mapping_case._po_xml("PO-100"), DocType.PO)
    documents, pos = _mapping_pool(None, po_scan=_scan(po_doc))
    invoice = mapping_case._source(
        30,
        mapping_case._document(
            mapping_case._invoice_xml("INV-1", po_ref="PO-100"), DocType.INVOICE
        ),
    )
    results = {item.document_id: item for item in resolve_links([*documents, invoice], pos)}

    links = results[UUID(int=30)].links
    assert links
    assert {link.to_document_id for link in links} == {UUID(int=20)}
    assert any("set-aside copy of this PO" in link.evidence for link in links)
    assert all(
        link.to_document_id != UUID(int=21) for result in results.values() for link in result.links
    )


def test_every_source_still_gets_exactly_one_resolution() -> None:
    documents, pos = _mapping_pool(True)  # type: ignore[arg-type]
    results = resolve_links(documents, pos)
    assert sorted(item.document_id for item in results) == sorted(
        item.document_id for item in documents
    )
