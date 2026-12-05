"""Handwritten PO + GRN links go AUTO only when three sources agree (D-021).

Policy ``MappingConfig.handwritten_cross_auto``, off by default. Synthetic documents only.
Every broken condition keeps the links suggested (hard zero: no false auto link).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from reconbench_core.extraction.numbering import SCHEME_FY_MONTH_SERIAL as SCHEME
from reconbench_core.mapping import MappingConfig, MappingDocument, MappingPO, resolve_links
from reconbench_core.mapping.links import _promote_handwritten_cross
from reconbench_core.schema import (
    Document,
    FieldOrigin,
    FieldSource,
    FieldVerification,
    LinkState,
    LinkType,
)
from tests.unit import test_d4_matching as d4

INVOICE_ID = UUID(int=1)
PO_ID = UUID(int=2)
GRN_ID = UUID(int=10)
EVIDENCE = "three-way handwritten agreement (D-021)"
ON = MappingConfig(numbering=SCHEME, handwritten_cross_auto=True)


def _verify(document: Document, name: str, state: FieldVerification) -> Document:
    field = getattr(document.header, name)
    header = document.header.model_copy(
        update={name: field.model_copy(update={"verification": state})}
    )
    return document.model_copy(update={"header": header})


def _ai(document: Document, name: str) -> Document:
    """An unverified AI-read header field."""

    field = getattr(document.header, name)
    ai = field.model_copy(
        update={
            "source": FieldSource.AI,
            "origin": FieldOrigin.AI,
            "verification": FieldVerification.NONE,
        }
    )
    return document.model_copy(update={"header": document.header.model_copy(update={name: ai})})


def _run(
    *,
    refs: list[dict[str, Any]] | None = None,
    invoice: Document | None = None,
    grn: Document | None = None,
    po: Document | None = None,
    extra_docs: list[MappingDocument] | None = None,
    extra_pos: list[MappingPO] | None = None,
    po_open: bool = True,
    own_billing: bool = False,
    rejected_po: bool = False,
    config: MappingConfig = ON,
    verify_gstin: bool = True,
) -> dict[UUID, Any]:
    refs = refs if refs is not None else [d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]
    inv = invoice if invoice is not None else d4._invoice(refs)
    if verify_gstin:
        inv = _verify(inv, "vendor_gstin", FieldVerification.SYSTEM_CHECK)
    invoice_source = d4._source(1, inv).model_copy(
        update={"rejected_po_ids": (PO_ID,) if rejected_po else ()}
    )
    grn_doc = grn if grn is not None else d4._grn_document(total="1180")
    po_doc = po if po is not None else d4._po_document()
    po_source = d4._po(2, po_doc)
    if not po_open:
        # Another document's billing used the whole PO.
        po_source = po_source.model_copy(
            update={"open_balance": Decimal("0"), "open_qty_by_line": {1: Decimal("0")}}
        )
    if own_billing:
        # This invoice's own billing used the whole PO: it stays open for this invoice.
        po_source = po_source.model_copy(
            update={
                "open_balance": Decimal("0"),
                "open_qty_by_line": {1: Decimal("0")},
                "billed_by_source": {INVOICE_ID: {1: Decimal("2")}},
                "received_by_source": {GRN_ID: {1: Decimal("2")}},
            }
        )
    documents = [invoice_source, d4._source(10, grn_doc), *(extra_docs or [])]
    result = resolve_links(documents, [po_source, *(extra_pos or [])], config)
    return {item.document_id: item for item in result}


def _inv_links(results: dict[UUID, Any]) -> list[Any]:
    return [
        link
        for link in results[INVOICE_ID].links
        if link.link_type in {LinkType.INV_PO, LinkType.INV_GRN}
    ]


def _assert_suggested(results: dict[UUID, Any]) -> None:
    links = _inv_links(results)
    assert links
    assert all(link.state is LinkState.SUGGESTED for link in links)
    assert not any(EVIDENCE in link.evidence for link in links)


def test_policy_off_by_default_keeps_suggestions() -> None:
    assert MappingConfig(numbering=SCHEME).handwritten_cross_auto is False
    results = _run(config=MappingConfig(numbering=SCHEME))
    links = _inv_links(results)
    assert {link.link_type for link in links} == {LinkType.INV_PO, LinkType.INV_GRN}
    _assert_suggested(results)


def test_all_conditions_make_both_links_auto() -> None:
    results = _run()
    links = _inv_links(results)
    assert {(link.link_type, link.to_document_id) for link in links} == {
        (LinkType.INV_PO, PO_ID),
        (LinkType.INV_GRN, GRN_ID),
    }
    for link in links:
        assert link.state is LinkState.AUTO
        assert link.confidence >= MappingConfig(numbering=SCHEME).link_auto_accept
        assert EVIDENCE in link.evidence


def test_unverified_ai_vendor_name_does_not_block_promotion() -> None:
    inv = _ai(d4._invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]), "vendor_name")
    results = _run(invoice=inv)
    links = _inv_links(results)
    assert links and all(link.state is LinkState.AUTO for link in links)


def test_vendor_gstin_not_verified_stays_suggested() -> None:
    _assert_suggested(_run(verify_gstin=False))


def test_ai_total_without_ocr_agreement_stays_suggested() -> None:
    inv = _ai(d4._invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]), "grand_total")
    _assert_suggested(_run(invoice=inv))


def test_grn_citing_a_different_po_stays_suggested() -> None:
    _assert_suggested(_run(grn=d4._grn_document(po_ref="PO/26-27/08-999", total="1180")))


def _promote(results: dict[UUID, Any], extra_pos: list[MappingPO] | None = None) -> dict[UUID, Any]:
    """Run only the promotion pass on resolver output that a test has edited."""

    inv = _verify(
        d4._invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]),
        "vendor_gstin",
        FieldVerification.SYSTEM_CHECK,
    )
    documents = (d4._source(1, inv), d4._source(10, d4._grn_document(total="1180")))
    pos = (d4._po(2, d4._po_document()), *(extra_pos or []))
    out = dict(results)
    _promote_handwritten_cross(out, documents, pos, ON)
    return out


def _off_results() -> dict[UUID, Any]:
    return _run(config=MappingConfig(numbering=SCHEME))


def test_promotion_pass_alone_promotes_unedited_output() -> None:
    out = _promote(_off_results())
    assert all(link.state is LinkState.AUTO for link in _inv_links(out))


def test_grn_po_link_only_suggested_stays_suggested() -> None:
    results = _off_results()
    grn_res = results[GRN_ID]
    suggested = tuple(
        link.model_copy(update={"state": LinkState.SUGGESTED}) for link in grn_res.links
    )
    results[GRN_ID] = grn_res.model_copy(update={"links": suggested})
    _assert_suggested(_promote(results))


def test_grn_with_a_second_grn_po_link_to_another_po_stays_suggested() -> None:
    results = _off_results()
    grn_res = results[GRN_ID]
    stray = grn_res.links[0].model_copy(update={"to_document_id": UUID(int=3)})
    results[GRN_ID] = grn_res.model_copy(update={"links": (*grn_res.links, stray)})
    _assert_suggested(_promote(results))


def test_existing_invoice_link_to_another_po_stays_suggested() -> None:
    results = _off_results()
    inv_res = results[INVOICE_ID]
    stray = next(link for link in inv_res.links if link.link_type is LinkType.INV_PO)
    stray = stray.model_copy(update={"to_document_id": UUID(int=3), "state": LinkState.AUTO})
    results[INVOICE_ID] = inv_res.model_copy(update={"links": (*inv_res.links, stray)})
    out = _promote(results)
    assert not any(EVIDENCE in link.evidence for link in _inv_links(out))


def test_existing_invoice_link_to_another_grn_stays_suggested() -> None:
    results = _off_results()
    inv_res = results[INVOICE_ID]
    stray = next(link for link in inv_res.links if link.link_type is LinkType.INV_GRN)
    stray = stray.model_copy(update={"to_document_id": UUID(int=11)})
    results[INVOICE_ID] = inv_res.model_copy(update={"links": (*inv_res.links, stray)})
    out = _promote(results)
    assert not any(EVIDENCE in link.evidence for link in _inv_links(out))


def test_a_rejected_or_confirmed_link_is_not_changed_by_promotion() -> None:
    results = _off_results()
    inv_res = results[INVOICE_ID]
    rejected = tuple(
        link.model_copy(update={"state": LinkState.REJECTED})
        if link.link_type is LinkType.INV_GRN
        else link
        for link in inv_res.links
    )
    results[INVOICE_ID] = inv_res.model_copy(update={"links": rejected})
    out = _promote(results)
    states = {link.link_type: link.state for link in _inv_links(out)}
    assert states == {LinkType.INV_PO: LinkState.SUGGESTED, LinkType.INV_GRN: LinkState.REJECTED}
    confirmed = tuple(
        link.model_copy(update={"state": LinkState.CONFIRMED})
        if link.link_type is LinkType.INV_PO
        else link
        for link in _off_results()[INVOICE_ID].links
    )
    results = _off_results()
    results[INVOICE_ID] = results[INVOICE_ID].model_copy(update={"links": confirmed})
    states = {link.link_type: link.state for link in _inv_links(_promote(results))}
    assert states == {LinkType.INV_PO: LinkState.CONFIRMED, LinkType.INV_GRN: LinkState.AUTO}


def test_po_with_unverified_ai_value_stays_suggested() -> None:
    _assert_suggested(_run(po=_ai(d4._po_document(), "grand_total")))


def test_unconfirmed_split_stays_suggested() -> None:
    marker = {"page_split": {"state": "proposed"}}
    for name in ("invoice", "grn", "po"):
        base = {
            "invoice": d4._invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]),
            "grn": d4._grn_document(total="1180"),
            "po": d4._po_document(),
        }
        doc = base[name]
        doc = doc.model_copy(
            update={
                "header": doc.header.model_copy(update={"extras": {**doc.header.extras, **marker}})
            }
        )
        _assert_suggested(_run(**{name: doc}))


def test_rejected_po_stays_suggested() -> None:
    results = _run(rejected_po=True)
    assert not any(EVIDENCE in link.evidence for link in _inv_links(results))
    assert all(link.state is not LinkState.AUTO for link in _inv_links(results))


def test_closed_po_stays_suggested() -> None:
    results = _run(po_open=False)
    assert not any(EVIDENCE in link.evidence for link in _inv_links(results))
    assert all(link.state is not LinkState.AUTO for link in _inv_links(results))


def test_po_used_up_by_this_invoice_alone_still_promotes() -> None:
    # D-025: the invoice the link is for must not close its own PO (as in D-024 B2).
    results = _run(own_billing=True)
    links = _inv_links(results)
    assert {link.link_type for link in links} == {LinkType.INV_PO, LinkType.INV_GRN}
    assert all(link.state is LinkState.AUTO and EVIDENCE in link.evidence for link in links)


def test_po_used_up_by_another_document_and_this_invoice_stays_suggested() -> None:
    po_source = d4._po(2, d4._po_document()).model_copy(
        update={
            "open_balance": Decimal("0"),
            "open_qty_by_line": {1: Decimal("-1")},
            "billed_by_source": {INVOICE_ID: {1: Decimal("1")}, UUID(int=99): {1: Decimal("2")}},
            "received_by_source": {GRN_ID: {1: Decimal("2")}},
        }
    )
    inv = _verify(
        d4._invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]),
        "vendor_gstin",
        FieldVerification.SYSTEM_CHECK,
    )
    documents = [d4._source(1, inv), d4._source(10, d4._grn_document(total="1180"))]
    results = {item.document_id: item for item in resolve_links(documents, [po_source], ON)}
    assert not any(EVIDENCE in link.evidence for link in _inv_links(results))
    assert all(link.state is not LinkState.AUTO for link in _inv_links(results))


def test_second_handwritten_po_ref_naming_another_po_stays_suggested() -> None:
    other = d4._po(3, d4._po_document(number="PO/26-27/08-090"))
    refs = [d4._ref("po", d4.PO_NO), d4._ref("po", "PO/26-27/08-090"), d4._ref("grn", "08-072")]
    _assert_suggested(_run(refs=refs, extra_pos=[other]))


def test_two_grns_with_the_same_number_are_not_unique_and_stay_suggested() -> None:
    twin = d4._source(11, d4._grn_document(total="1180"))
    results = _run(extra_docs=[twin])
    assert not any(EVIDENCE in link.evidence for link in _inv_links(results))
    assert all(link.state is not LinkState.AUTO for link in _inv_links(results))


@pytest.mark.parametrize("total", ["1181.50", "1178.00"])
def test_invoice_total_off_by_more_than_a_rupee_stays_suggested(total: str) -> None:
    inv = d4._invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")], total=total)
    results = _run(invoice=inv)
    assert not any(EVIDENCE in link.evidence for link in _inv_links(results))
    assert all(link.state is not LinkState.AUTO for link in _inv_links(results))


def test_a_person_rejected_link_stays_rejected() -> None:
    first = _inv_links(_run(config=MappingConfig(numbering=SCHEME)))
    rejected = [
        link.model_copy(update={"state": LinkState.REJECTED})
        for link in first
        if link.link_type is LinkType.INV_PO
    ]
    assert rejected
    # A person's rejection reaches the resolver as rejected_po_ids.
    results = _run(rejected_po=True)
    assert not any(
        link.state is LinkState.AUTO and link.to_document_id == PO_ID
        for link in _inv_links(results)
    )
    assert not any(EVIDENCE in link.evidence for link in _inv_links(results))


# --- D-026: a short number the model called a PO number, read as the GRN number by the pool ---


def _short(value: str, *, source: str = "model") -> dict[str, Any]:
    return {**d4._ref("po", value), "short": value, "type_source": source}


def _auto_with_evidence(results: dict[UUID, Any]) -> set[LinkType]:
    return {
        link.link_type
        for link in _inv_links(results)
        if link.state is LinkState.AUTO and EVIDENCE in link.evidence
    }


def test_a_model_typed_short_po_number_that_is_the_grn_number_completes_the_triple() -> None:
    results = _run(refs=[d4._ref("po", d4.PO_NO), _short("08-072")])
    assert _auto_with_evidence(results) == {LinkType.INV_PO, LinkType.INV_GRN}


def test_the_pool_retype_changes_only_that_reference() -> None:
    from reconbench_core.mapping.links import _type_short_refs_by_pool, _typed_refs

    inv = d4._invoice([d4._ref("po", d4.PO_NO), _short("08-072")])
    documents = (d4._source(1, inv), d4._source(10, d4._grn_document()))
    [retyped, grn] = _type_short_refs_by_pool(documents, (d4._po(2, d4._po_document()),), SCHEME)
    assert grn is documents[1]
    assert [ref["normalised"] for ref in _typed_refs(retyped.document, "po")] == [d4.PO_NO]
    [as_grn] = _typed_refs(retyped.document, "grn")
    assert as_grn["normalised"] == "08-072" and as_grn["retyped"] == "pool"


def test_a_marked_short_po_number_keeps_its_type() -> None:
    results = _run(refs=[d4._ref("po", d4.PO_NO), _short("08-072", source="marker")])
    assert _auto_with_evidence(results) == set()


def test_a_short_number_that_names_a_po_of_the_supplier_keeps_its_type() -> None:
    twin = d4._po(3, d4._po_document(number="PO/26-27/08-072"))
    results = _run(refs=[d4._ref("po", d4.PO_NO), _short("08-072")], extra_pos=[twin])
    assert _auto_with_evidence(results) == set()


def test_a_grn_citing_another_po_keeps_the_short_number_a_po_number() -> None:
    results = _run(
        refs=[d4._ref("po", d4.PO_NO), _short("08-072")],
        grn=d4._grn_document(po_ref="PO/26-27/08-090", total="1180"),
    )
    assert _auto_with_evidence(results) == set()


def test_a_short_number_alone_without_another_po_reference_keeps_its_type() -> None:
    results = _run(refs=[_short("08-072")])
    assert _auto_with_evidence(results) == set()


def test_two_supplier_grns_with_that_short_number_keep_its_type() -> None:
    second = d4._source(11, d4._grn_document(number="GRN/BCSL/25-26/08-072X"))
    other = d4._source(12, d4._grn_document(number="GRN/OTHR/25-26/08-072"))
    results = _run(refs=[d4._ref("po", d4.PO_NO), _short("08-072")], extra_docs=[second, other])
    assert _auto_with_evidence(results) == set()
