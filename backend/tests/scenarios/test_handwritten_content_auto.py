"""D-024 B3h (policy ``handwritten_content_auto``, default off) and B2, the link content proof.

A link that rests on a handwritten PO or GRN number turns AUTO only when the number equals the
document's number exactly AND the invoice's content alone (supplier GSTIN, total or lines) picks
the same PO among ALL open POs of the supplier. Every broken condition keeps the link suggested
(hard zero: no false auto link). Also the engine guard: a link may stand on a printed PO number
only when that number is not only handwritten. Synthetic documents only.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from reconbench_core.extraction.numbering import SCHEME_FY_MONTH_SERIAL as SCHEME
from reconbench_core.mapping import MappingConfig, MappingDocument, MappingPO, resolve_links
from reconbench_core.mapping.links import _promote_handwritten_content
from reconbench_core.normalize.trust import HANDWRITTEN_CONTENT_EVIDENCE, untrusted_proof_fields
from reconbench_core.schema import (
    CaseStatus,
    DocType,
    Document,
    FieldOrigin,
    FieldSource,
    FieldVerification,
    LinkLevel,
    LinkMethod,
    LinkState,
    LinkType,
    ResolutionOutcome,
)
from tests.scenarios.test_ai_proof_without_ocr import _marked
from tests.scenarios.test_proof_by_match import _ai_invoice, _case, _gaps, _proved
from tests.unit import test_d4_matching as d4

INVOICE_ID = UUID(int=1)
PO_ID = UUID(int=2)
PO2_ID = UUID(int=3)
GRN_ID = UUID(int=10)
PO2_NO = "PO/26-27/08-082"
GRN_NO = "GRN/BCSL/25-26/08-072"
ON = MappingConfig(numbering=SCHEME, handwritten_content_auto=True)
OFF = MappingConfig(numbering=SCHEME)


# --- builders --------------------------------------------------------------------------


def _with_uom(document: Document) -> Document:
    """Every PO line carries its unit of measure (T1 reads it)."""

    lines = tuple(
        line.model_copy(
            update={"uom": line.description.model_copy(update={"value": "NOS"})}  # type: ignore[union-attr]
        )
        for line in document.lines
    )
    return document.model_copy(update={"lines": lines})


def _po_doc(
    number: str = d4.PO_NO,
    *,
    total: str = "1180",
    gstin: str = d4.GSTIN,
    lines: Sequence[tuple[str, int, int]] = (("AMC", 2, 500),),
    uom: bool = True,
) -> Document:
    rows = "".join(
        f"<Line><Description>{desc}</Description><Qty>{qty}</Qty><Rate>{rate}</Rate>"
        f"<Amount>{qty * rate}</Amount></Line>"
        for desc, qty, rate in lines
    )
    document = d4._document(
        f"<PurchaseOrder><OrderNo>{number}</OrderNo><OrderDate>20260801</OrderDate>"
        f"<Supplier>Acme Supplies</Supplier><SupplierGSTIN>{gstin}</SupplierGSTIN>"
        f"<TaxableTotal>1000</TaxableTotal><GrandTotal>{total}</GrandTotal>{rows}"
        "</PurchaseOrder>",
        DocType.PO,
    )
    return _with_uom(document) if uom else document


def _po(
    number: int,
    document: Document,
    *,
    open_: bool = True,
    billed: dict[UUID, dict[int, Decimal]] | None = None,
) -> MappingPO:
    """``open_=False``: every line billed out. ``billed``: who consumed what (ledger entries)."""

    left = Decimal("100") if open_ else Decimal("0")
    return MappingPO(
        document_id=UUID(int=number),
        vendor_id=d4.VENDOR,
        document=document,
        open_balance=Decimal("1000") if open_ else Decimal("0"),
        open_qty_by_line={line.line_no: left for line in document.lines},
        grn_support_qty_by_line={},
        open_grn_qty_by_line={},
        billed_by_source=billed,
    )


def _invoice(
    refs: list[dict[str, Any]],
    *,
    total: str = "1180",
    gstin: str = d4.GSTIN,
    lines: Sequence[tuple[str, int, int]] = (("Annual service visit", 1, 1000),),
) -> Document:
    rows = "".join(
        f"<Line><Description>{desc}</Description><Qty>{qty}</Qty><Rate>{rate}</Rate>"
        f"<Amount>{qty * rate}</Amount></Line>"
        for desc, qty, rate in lines
    )
    document = d4._document(
        "<Invoice><InvoiceNo>INV-77</InvoiceNo><InvoiceDate>20260812</InvoiceDate>"
        f"<Supplier>Acme Supplies</Supplier><SupplierGSTIN>{gstin}</SupplierGSTIN>"
        f"<TaxableTotal>1000</TaxableTotal><InvoiceTotal>{total}</InvoiceTotal>{rows}</Invoice>",
        DocType.INVOICE,
    )
    header = document.header.model_copy(
        update={"extras": {**document.header.extras, "typed_refs": refs}}
    )
    return document.model_copy(update={"header": header})


def _typed(ref_type: str, normalised: str, **changes: Any) -> dict[str, Any]:
    return {**d4._ref(ref_type, normalised), **changes}


def _extras(document: Document, **extras: Any) -> Document:
    header = document.header.model_copy(update={"extras": {**document.header.extras, **extras}})
    return document.model_copy(update={"header": header})


def _ai_field(document: Document, name: str) -> Document:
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
    extra_pos: Sequence[MappingPO] = (),
    extra_docs: Sequence[MappingDocument] = (),
    po_open: bool = True,
    billed: dict[UUID, dict[int, Decimal]] | None = None,
    rejected_po: bool = False,
    config: MappingConfig = ON,
) -> dict[UUID, Any]:
    refs = refs if refs is not None else [d4._ref("po", d4.PO_NO)]
    inv = invoice if invoice is not None else _invoice(refs)
    invoice_source = d4._source(1, inv).model_copy(
        update={"rejected_po_ids": (PO_ID,) if rejected_po else ()}
    )
    documents = [invoice_source, *extra_docs]
    if grn is not None:
        documents.append(d4._source(10, grn))
    pos = [_po(2, po if po is not None else _po_doc(), open_=po_open, billed=billed), *extra_pos]
    return {item.document_id: item for item in resolve_links(documents, pos, config)}


def _inv_links(results: dict[UUID, Any]) -> list[Any]:
    return [
        link
        for link in results[INVOICE_ID].links
        if link.link_type in {LinkType.INV_PO, LinkType.INV_GRN}
    ]


def _assert_suggested(results: dict[UUID, Any]) -> None:
    links = _inv_links(results)
    assert not any(link.state is LinkState.AUTO for link in links), links
    assert not any(HANDWRITTEN_CONTENT_EVIDENCE in link.evidence for link in links)


def _assert_promoted(results: dict[UUID, Any], *kinds: LinkType) -> None:
    links = _inv_links(results)
    assert {link.link_type for link in links if link.state is LinkState.AUTO} == set(kinds), links
    for link in links:
        if link.state is LinkState.AUTO:
            assert link.confidence >= MappingConfig().link_auto_accept
            assert f"; {HANDWRITTEN_CONTENT_EVIDENCE}" in link.evidence


def _forged(
    to_id: UUID,
    number: str,
    *,
    method: LinkMethod = LinkMethod.LABELED,
    link_type: LinkType = LinkType.INV_PO,
    via: UUID | None = None,
    evidence: str | None = None,
) -> Any:
    """A suggested handwritten PO link as the linker would write it, to test the promotion
    pass on its own (the linker itself would not have made every one of these)."""

    from reconbench_core.mapping import ProposedLink

    return ProposedLink(
        from_document_id=INVOICE_ID,
        to_document_id=to_id,
        link_type=link_type,
        level=LinkLevel.HEADER,
        method=method,
        confidence=Decimal("0.80"),
        state=LinkState.SUGGESTED,
        evidence=evidence or f"Handwritten PO reference {number} (typed); vendor GSTIN matches",
        via_document_id=via,
    )


def _promote(
    invoice: Document,
    pos: Sequence[MappingPO],
    to_id: UUID,
    number: str,
    *,
    grns: Sequence[MappingDocument] = (),
    extra_links: Sequence[Any] = (),
    source_update: dict[str, Any] | None = None,
    first: Any = None,
    grn_po: dict[UUID, Sequence[Any]] | None = None,
) -> tuple[Any, set[Any]]:
    from reconbench_core.mapping import LinkResolution

    source = d4._source(1, invoice).model_copy(update=source_update or {})
    out = {
        INVOICE_ID: LinkResolution(
            document_id=INVOICE_ID,
            outcome=ResolutionOutcome.SUGGESTED,
            links=(first if first is not None else _forged(to_id, number), *extra_links),
        )
    }
    for grn in grns:
        out[grn.document_id] = LinkResolution(
            document_id=grn.document_id,
            outcome=ResolutionOutcome.LINKED,
            links=tuple((grn_po or {}).get(grn.document_id, ())),
        )
    promoted = _promote_handwritten_content(out, (source, *grns), tuple(pos), ON)
    return out[INVOICE_ID], promoted


# --- the policy ---------------------------------------------------------------------------


def test_the_policy_is_off_by_default() -> None:
    assert MappingConfig().handwritten_content_auto is False
    links = _inv_links(_run(config=OFF))
    assert links and all(link.state is LinkState.SUGGESTED for link in links)
    _assert_suggested(_run(config=OFF))


def test_the_fixtures_are_trusted_proof_sources() -> None:
    # The positives below rest on documents T1 trusts; a fixture gap would fake a refusal.
    assert untrusted_proof_fields(_po_doc(), role="po", used_line_nos={1}) == ()
    grn = d4._grn_document(total="590")
    assert untrusted_proof_fields(grn, role="grn", used_line_nos={1}) == ()


# --- positives -------------------------------------------------------------------------------


def test_handwritten_number_and_total_within_a_rupee_make_the_link_auto() -> None:
    results = _run(invoice=_invoice([d4._ref("po", d4.PO_NO)], total="1180.60"))
    _assert_promoted(results, LinkType.INV_PO)
    assert results[INVOICE_ID].outcome is ResolutionOutcome.LINKED


def test_policy_off_leaves_the_same_case_suggested() -> None:
    results = _run(config=OFF)
    assert [link.state for link in _inv_links(results)] == [LinkState.SUGGESTED]
    assert not any(HANDWRITTEN_CONTENT_EVIDENCE in link.evidence for link in _inv_links(results))


def test_the_total_of_a_grn_that_cites_the_po_and_its_handwritten_number() -> None:
    grn = d4._grn_document(total="590")
    refs = [d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]
    refs[1] = _typed("grn", GRN_NO)
    results = _run(invoice=_invoice(refs, total="590"), grn=grn)
    _assert_promoted(results, LinkType.INV_PO, LinkType.INV_GRN)


def test_a_handwritten_grn_number_alone_promotes_its_grn_link() -> None:
    grn = d4._grn_document(total="590")
    results = _run(invoice=_invoice([_typed("grn", GRN_NO)], total="590"), grn=grn)
    _assert_promoted(results, LinkType.INV_GRN)


def test_every_goods_line_equal_in_quantity_and_rate_is_enough_on_its_own() -> None:
    # The promotion pass with a PO whose total is not the invoice's: the lines carry it.
    lines = (("Annual service visit", 1, 1000),)
    invoice = _invoice([d4._ref("po", d4.PO_NO)], lines=lines)
    po = _po(2, _po_doc(total="2360", lines=lines))
    resolution, promoted = _promote(invoice, [po], PO_ID, d4.PO_NO)
    assert len(promoted) == 1
    [link] = resolution.links
    assert link.state is LinkState.AUTO and link.confidence >= Decimal("0.95")
    assert link.evidence.endswith(f"; {HANDWRITTEN_CONTENT_EVIDENCE}")


def test_a_line_quantity_that_differs_keeps_the_link_suggested() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)], lines=(("Annual service visit", 2, 1000),))
    po = _po(2, _po_doc(total="2360", lines=(("Annual service visit", 1, 1000),)))
    resolution, promoted = _promote(invoice, [po], PO_ID, d4.PO_NO)
    assert not promoted and resolution.links[0].state is LinkState.SUGGESTED


def test_a_line_rate_that_differs_keeps_the_link_suggested() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)], lines=(("Annual service visit", 1, 1000),))
    po = _po(2, _po_doc(total="2360", lines=(("Annual service visit", 1, 900),)))
    _, promoted = _promote(invoice, [po], PO_ID, d4.PO_NO)
    assert not promoted


# --- hard zeros: B3h conditions ----------------------------------------------------------------


def test_a_misread_number_naming_another_real_po_with_another_total_stays_suggested() -> None:
    # The invoice fits PO 1 (total), the handwriting was read as PO 2 (other total, other lines).
    po1 = _po(2, _po_doc())
    po2 = _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))
    invoice = _invoice([d4._ref("po", PO2_NO)])
    results = {
        item.document_id: item for item in resolve_links([d4._source(1, invoice)], [po1, po2], ON)
    }
    _assert_suggested(results)
    # Forced: even a suggestion to PO 2 is not proved, PO 2 does not fit the content.
    resolution, promoted = _promote(invoice, [po1, po2], PO2_ID, PO2_NO)
    assert not promoted and resolution.links[0].state is LinkState.SUGGESTED


def test_a_suggestion_forced_onto_a_po_other_than_the_one_the_number_names() -> None:
    # The number names PO 1; a suggestion to PO 2 is not backed by it, whatever PO 2 fits.
    po1 = _po(2, _po_doc())
    po2 = _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    # A suggestion to PO 2 forced onto an invoice whose number says PO 1.
    resolution, promoted = _promote(invoice, [po1, po2], PO2_ID, PO2_NO)
    assert not promoted


def test_two_open_pos_of_the_supplier_with_the_same_total_stay_suggested() -> None:
    twin = _po(3, _po_doc(PO2_NO))
    results = _run(extra_pos=[twin])
    _assert_suggested(results)
    assert [link.state for link in _inv_links(results)] == [LinkState.SUGGESTED]


def test_a_closed_twin_does_not_compete() -> None:
    closed_twin = _po(3, _po_doc(PO2_NO), open_=False)
    _assert_promoted(_run(extra_pos=[closed_twin]), LinkType.INV_PO)


def test_a_twin_of_another_supplier_does_not_compete() -> None:
    other = MappingPO(
        document_id=PO2_ID,
        vendor_id=UUID(int=101),
        document=_po_doc(PO2_NO, gstin=d4.OTHER_GSTIN),
        open_balance=Decimal("1000"),
        open_qty_by_line={1: Decimal("2")},
    )
    _assert_promoted(_run(extra_pos=[other]), LinkType.INV_PO)


def test_a_look_alike_repaired_number_stays_suggested() -> None:
    steps = [{"rule": "o_to_zero", "before": "PO/26-27/O8-081", "after": d4.PO_NO}]
    results = _run(invoice=_invoice([_typed("po", d4.PO_NO, steps=steps)]))
    assert _inv_links(results)  # the old suggestion is still made
    _assert_suggested(results)


def test_a_short_form_number_that_is_not_the_whole_number_stays_suggested() -> None:
    # "08-081" names the PO of another series by its short form: no canonical equality.
    ref = _typed("po", "PO/25-26/08-081", short="08-081")
    results = _run(invoice=_invoice([ref]))
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_second_handwritten_number_naming_another_po_stays_suggested() -> None:
    refs = [d4._ref("po", d4.PO_NO), d4._ref("po", PO2_NO)]
    _assert_suggested(_run(refs=refs))


def test_a_grn_that_cites_another_po_stays_suggested() -> None:
    grn = d4._grn_document(po_ref="PO/26-27/08-999", total="590")
    refs = [d4._ref("po", d4.PO_NO), _typed("grn", GRN_NO)]
    _assert_suggested(_run(invoice=_invoice(refs, total="590"), grn=grn))


def test_a_handwritten_grn_number_that_names_no_grn_stays_suggested() -> None:
    refs = [d4._ref("po", d4.PO_NO), _typed("grn", "GRN/BCSL/25-26/08-555")]
    _assert_suggested(_run(refs=refs, grn=d4._grn_document(total="590")))


def test_a_person_rejected_pair_is_never_auto() -> None:
    results = _run(rejected_po=True)
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_rejected_link_on_the_invoice_blocks_the_promotion() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    po = _po(2, _po_doc())
    rejected = _forged(PO_ID, d4.PO_NO).model_copy(update={"state": LinkState.REJECTED})
    resolution, promoted = _promote(invoice, [po], PO_ID, d4.PO_NO, extra_links=(rejected,))
    assert not promoted


def test_a_grn_whose_own_po_pair_a_person_rejected_blocks_the_promotion() -> None:
    grn = d4._grn_document(total="590")
    source = d4._source(10, grn).model_copy(update={"rejected_po_ids": (PO_ID,)})
    refs = [d4._ref("po", d4.PO_NO), _typed("grn", GRN_NO)]
    results = {
        item.document_id: item
        for item in resolve_links(
            [d4._source(1, _invoice(refs, total="590")), source], [_po(2, _po_doc())], ON
        )
    }
    _assert_suggested(results)


def test_a_po_of_another_supplier_gstin_stays_suggested() -> None:
    results = _run(po=_po_doc(gstin=d4.OTHER_GSTIN))
    assert not _inv_links(results)
    resolution, promoted = _promote(
        _invoice([d4._ref("po", d4.PO_NO)]),
        [_po(2, _po_doc(gstin=d4.OTHER_GSTIN))],
        PO_ID,
        d4.PO_NO,
    )
    assert not promoted


def test_an_invoice_gstin_with_a_bad_checksum_stays_suggested() -> None:
    bad = "27AAPFU0939F1ZX"
    results = _run(invoice=_invoice([d4._ref("po", d4.PO_NO)], gstin=bad), po=_po_doc(gstin=bad))
    _assert_suggested(results)


def test_a_closed_po_stays_suggested() -> None:
    _assert_suggested(_run(po_open=False))


def test_a_po_without_a_unit_of_measure_is_promoted() -> None:
    # D-025: a unit the PO never had is nothing to trust; quantity and rate still prove it.
    _assert_promoted(_run(po=_po_doc(uom=False)), LinkType.INV_PO)


def test_a_po_unit_only_the_ai_read_stays_suggested() -> None:
    doc = _po_doc()
    line = doc.lines[0]
    assert line.uom is not None
    ai_uom = line.uom.model_copy(update={"origin": FieldOrigin.AI, "source": FieldSource.AI})
    doc = doc.model_copy(
        update={"lines": (line.model_copy(update={"uom": ai_uom}), *doc.lines[1:])}
    )
    results = _run(po=doc)
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_po_date_only_the_ai_read_stays_suggested() -> None:
    results = _run(po=_ai_field(_po_doc(), "doc_date"))
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_po_listing_a_proof_field_for_review_stays_suggested() -> None:
    results = _run(po=_extras(_po_doc(), review_fields=["doc_date"]))
    _assert_suggested(results)


def test_an_unconfirmed_page_split_stays_suggested() -> None:
    split = {"page_split": {"state": "proposed"}}
    _assert_suggested(_run(invoice=_extras(_invoice([d4._ref("po", d4.PO_NO)]), **split)))
    _assert_suggested(_run(po=_extras(_po_doc(), **split)))


def test_an_ai_total_without_a_second_reading_stays_suggested() -> None:
    invoice = _ai_field(_invoice([d4._ref("po", d4.PO_NO)]), "grand_total")
    results = _run(invoice=invoice)
    _assert_suggested(results)


def _grn_case(printed: str | None, extra_pos: Sequence[MappingPO] = ()) -> dict[UUID, Any]:
    """A handwritten GRN number on the invoice, plus a printed PO number when given."""

    invoice = _invoice([_typed("grn", GRN_NO)], total="590")
    if printed is not None:
        like = invoice.header.doc_no
        assert like is not None
        header = invoice.header.model_copy(
            update={"po_refs": like.model_copy(update={"value": (printed,)})}
        )
        invoice = invoice.model_copy(update={"header": header})
    return _run(invoice=invoice, grn=d4._grn_document(total="590"), extra_pos=extra_pos)


def _auto_kinds(results: dict[UUID, Any]) -> set[LinkType]:
    return {link.link_type for link in _inv_links(results) if link.state is LinkState.AUTO}


def test_a_printed_reference_with_each_slash_read_as_one_names_this_po() -> None:
    # D-025: the reader took the "/" separators for "1"; the number is this PO's.
    expected = _auto_kinds(_grn_case(None))
    assert expected
    assert d4.PO_NO.count("/") == 2
    _assert_promoted(_grn_case(d4.PO_NO.replace("/", "1")), *expected)
    _assert_promoted(_grn_case(d4.PO_NO.replace("/", "I", 1)), *expected)
    _assert_promoted(_grn_case(d4.PO_NO), *expected)


@pytest.mark.parametrize("change", ["digit", "shorter", "slash_as_seven"])
def test_a_printed_reference_with_any_other_difference_names_another_po(change: str) -> None:
    misread = {
        "digit": d4.PO_NO.replace("/", "1")[:-1] + ("2" if d4.PO_NO[-1] != "2" else "3"),
        "shorter": d4.PO_NO.replace("/", "1")[:-1],
        "slash_as_seven": d4.PO_NO.replace("/", "7"),
    }[change]
    _assert_suggested(_grn_case(misread))


def test_a_slash_misread_that_is_another_pos_number_names_that_po() -> None:
    misread = d4.PO_NO.replace("/", "1")
    other = _po(3, _po_doc(number=misread))
    _assert_suggested(_grn_case(misread, extra_pos=[other]))


def test_a_printed_reference_to_another_po_stays_suggested() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    refs = invoice.header.po_refs  # none in the fixture: add one printed number
    assert refs is None
    like = invoice.header.doc_no
    assert like is not None
    printed = like.model_copy(update={"value": (PO2_NO,)})
    header = invoice.header.model_copy(update={"po_refs": printed})
    results = _run(invoice=invoice.model_copy(update={"header": header}))
    _assert_suggested(results)


def test_another_live_link_of_the_invoice_stays_suggested() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    po = _po(2, _po_doc())
    po2 = _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))
    stray = _forged(PO2_ID, PO2_NO).model_copy(update={"state": LinkState.AUTO})
    resolution, promoted = _promote(invoice, [po, po2], PO_ID, d4.PO_NO, extra_links=(stray,))
    assert not promoted


def test_an_unconfirmed_grn_po_link_blocks_the_grn_total_basis() -> None:
    grn = d4._grn_document(total="590")
    refs = [d4._ref("po", d4.PO_NO), _typed("grn", GRN_NO)]
    invoice = _invoice(refs, total="590")
    from reconbench_core.mapping import LinkResolution

    po = _po(2, _po_doc())
    grn_link = _forged(PO_ID, d4.PO_NO).model_copy(
        update={
            "from_document_id": GRN_ID,
            "link_type": LinkType.GRN_PO,
            "state": LinkState.SUGGESTED,
        }
    )
    source = d4._source(1, invoice)
    grn_source = d4._source(10, grn)
    out = {
        INVOICE_ID: LinkResolution(
            document_id=INVOICE_ID,
            outcome=ResolutionOutcome.SUGGESTED,
            links=(_forged(PO_ID, d4.PO_NO),),
        ),
        GRN_ID: LinkResolution(
            document_id=GRN_ID, outcome=ResolutionOutcome.SUGGESTED, links=(grn_link,)
        ),
    }
    promoted = _promote_handwritten_content(out, (source, grn_source), (po,), ON)
    assert not promoted


# --- the policy off changes nothing -----------------------------------------------------------


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"extra_pos": [_po(3, _po_doc(PO2_NO))]},
        {
            "invoice": _invoice([d4._ref("po", d4.PO_NO), _typed("grn", GRN_NO)], total="590"),
            "grn": d4._grn_document(total="590"),
        },
    ],
)
def test_off_equals_the_default_config(kwargs: dict[str, Any]) -> None:
    off = _run(config=MappingConfig(numbering=SCHEME, handwritten_content_auto=False), **kwargs)
    assert off == _run(config=MappingConfig(numbering=SCHEME), **kwargs)
    assert all(
        HANDWRITTEN_CONTENT_EVIDENCE not in link.evidence
        for item in off.values()
        for link in item.links
    )


def test_on_changes_nothing_when_a_condition_fails() -> None:
    twin = [_po(3, _po_doc(PO2_NO))]
    assert _run(config=ON, extra_pos=twin) == _run(config=OFF, extra_pos=twin)


def test_on_only_changes_state_confidence_evidence_and_outcome() -> None:
    off = _run(config=OFF)[INVOICE_ID]
    on = _run(config=ON)[INVOICE_ID]
    [off_link] = off.links
    [on_link] = on.links
    assert on_link.model_dump(exclude={"state", "confidence", "evidence"}) == off_link.model_dump(
        exclude={"state", "confidence", "evidence"}
    )
    assert on_link.evidence.replace(f"; {HANDWRITTEN_CONTENT_EVIDENCE}", "") == off_link.evidence
    assert HANDWRITTEN_CONTENT_EVIDENCE in on_link.evidence
    assert on.model_dump(exclude={"links", "outcome"}) == off.model_dump(
        exclude={"links", "outcome"}
    )


def test_the_three_way_handwritten_promotion_keeps_its_own_evidence() -> None:
    from tests.unit import test_handwritten_cross_auto as cross

    results = cross._run(
        config=MappingConfig(
            numbering=SCHEME, handwritten_cross_auto=True, handwritten_content_auto=True
        )
    )
    links = [
        link
        for link in results[cross.INVOICE_ID].links
        if link.link_type in {LinkType.INV_PO, LinkType.INV_GRN}
    ]
    assert links and all(link.state is LinkState.AUTO for link in links)
    assert all(cross.EVIDENCE in link.evidence for link in links)
    assert not any(HANDWRITTEN_CONTENT_EVIDENCE in link.evidence for link in links)


# --- the engine: a handwritten-only number is not a printed reference ----------------------


def test_a_printed_po_number_both_readers_read_still_proves_the_link() -> None:
    result = _case(_ai_invoice(), link={"confidence": Decimal("0.97")})
    assert _proved(result) and result.status is CaseStatus.MATCHED


def test_a_number_only_written_by_hand_does_not_prove_a_suggested_link() -> None:
    # The reading sits on the handwritten mark: the same guard as part A's po_refs row.
    invoice = _marked(_ai_invoice(), field_box=(100, 100, 300, 150))
    result = _case(invoice, link={"confidence": Decimal("0.97")})
    assert not _proved(result)
    assert result.status is not CaseStatus.MATCHED
    assert any("PO number is only handwritten" in gap for gap in _gaps(result)), _gaps(result)


def test_a_number_printed_elsewhere_and_also_written_by_hand_counts_as_printed() -> None:
    invoice = _marked(_ai_invoice(), field_box=(500, 500, 700, 540))
    result = _case(invoice, link={"confidence": Decimal("0.97")})
    assert _proved(result) and result.status is CaseStatus.MATCHED


def test_a_number_spelled_by_a_mark_and_without_a_place_is_handwritten() -> None:
    from reconbench_core.schema import FieldEvidence

    invoice = _marked(_ai_invoice(), field_box=(500, 500, 700, 540))
    refs = invoice.header.po_refs
    assert refs is not None
    header = invoice.header.model_copy(
        update={"po_refs": refs.model_copy(update={"evidence": FieldEvidence()})}
    )
    result = _case(
        invoice.model_copy(update={"header": header}), link={"confidence": Decimal("0.97")}
    )
    assert not _proved(result)


def test_a_content_proved_auto_link_stands_without_a_printed_number() -> None:
    invoice = _ai_invoice(lambda document: _header_without_refs(document))
    link = {
        "method": LinkMethod.LABELED,
        "state": LinkState.AUTO,
        "confidence": Decimal("0.95"),
        "handwritten_content_proved": True,
    }
    result = _case(invoice, link=link)
    assert _proved(result) and result.status is CaseStatus.MATCHED


def test_the_flag_alone_is_not_enough_when_the_link_is_not_auto() -> None:
    invoice = _ai_invoice(lambda document: _header_without_refs(document))
    link = {
        "state": LinkState.SUGGESTED,
        "confidence": Decimal("0.95"),
        "handwritten_content_proved": True,
    }
    result = _case(invoice, link=link)
    assert not _proved(result)
    assert any("not a printed reference" in gap for gap in _gaps(result))


def test_a_content_proved_link_does_not_lift_a_failing_leg() -> None:
    # The engine still checks every other leg against this PO: a wrong quantity is a gap.
    invoice = _ai_invoice(lambda document: _header_without_refs(document))
    link = {
        "state": LinkState.AUTO,
        "confidence": Decimal("0.95"),
        "handwritten_content_proved": True,
    }
    result = _case(invoice, link=link, grn_accepted=5)
    assert not _proved(result)
    assert result.status is not CaseStatus.MATCHED


def test_a_content_method_link_is_never_accepted_even_when_flagged() -> None:
    invoice = _ai_invoice(lambda document: _header_without_refs(document))
    link = {
        "method": LinkMethod.CONTENT,
        "state": LinkState.AUTO,
        "confidence": Decimal("0.95"),
        "handwritten_content_proved": True,
    }
    assert not _proved(_case(invoice, link=link))


def _header_without_refs(document: Document) -> Document:
    return document.model_copy(
        update={"header": document.header.model_copy(update={"po_refs": None})}
    )


# --- relaxations (owner, 3 Dec): open before own billing, annotations, links, GRN short form --


def _grn_po_auto(po_id: UUID = PO_ID) -> dict[UUID, list[Any]]:
    link = _forged(po_id, d4.PO_NO).model_copy(
        update={"from_document_id": GRN_ID, "link_type": LinkType.GRN_PO, "state": LinkState.AUTO}
    )
    return {GRN_ID: [link]}


def test_the_po_billed_out_by_another_invoice_is_not_open() -> None:
    other_invoice = UUID(int=50)
    closed = _run(po_open=False, billed={other_invoice: {1: Decimal("100")}})
    _assert_suggested(closed)


def test_the_po_billed_out_by_this_invoice_itself_is_open_before_its_billing() -> None:
    own = _run(po_open=False, billed={INVOICE_ID: {1: Decimal("100")}})
    _assert_promoted(own, LinkType.INV_PO)


def test_a_closed_po_status_is_closed_even_when_the_invoice_billed_it() -> None:
    from reconbench_core.schema import POStatus

    doc = _po_doc()
    status = doc.header.doc_no.model_copy(update={"value": POStatus.CLOSED})  # type: ignore[union-attr]
    header = doc.header.model_copy(update={"status": status})
    results = _run(
        po=doc.model_copy(update={"header": header}),
        po_open=False,
        billed={INVOICE_ID: {1: Decimal("100")}},
    )
    _assert_suggested(results)


def test_another_invoices_billing_still_closes_a_competitor_but_own_billing_does_not() -> None:
    # A twin PO that this invoice itself billed out was open before: it competes.
    twin = _po(3, _po_doc(PO2_NO), open_=False, billed={INVOICE_ID: {1: Decimal("100")}})
    _assert_suggested(_run(extra_pos=[twin]))
    # A twin that someone else billed out is closed: it does not.
    gone = _po(3, _po_doc(PO2_NO), open_=False, billed={UUID(int=50): {1: Decimal("100")}})
    _assert_promoted(_run(extra_pos=[gone]), LinkType.INV_PO)


def test_an_annotation_naming_another_real_po_blocks() -> None:
    other = _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))
    invoice = _extras(_invoice([d4._ref("po", d4.PO_NO)]), annotation_refs=[PO2_NO])
    _assert_suggested(_run(invoice=invoice, extra_pos=[other]))


def test_an_annotation_naming_another_real_grn_blocks() -> None:
    other_grn = d4._source(11, d4._grn_document("GRN/BCSL/25-26/08-099", total="999"))
    invoice = _extras(
        _invoice([d4._ref("po", d4.PO_NO)]), annotation_refs=["GRN/BCSL/25-26/08-099"]
    )
    _assert_suggested(_run(invoice=invoice, extra_docs=[other_grn]))


def test_an_annotation_with_junk_text_does_not_block() -> None:
    other = _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))
    invoice = _extras(
        _invoice([d4._ref("po", d4.PO_NO)]), annotation_refs=["ok", "5/12", "signed", "Rs 1180"]
    )
    _assert_promoted(_run(invoice=invoice, extra_pos=[other]), LinkType.INV_PO)


def test_a_printed_po_reference_naming_another_po_still_blocks() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    like = invoice.header.doc_no
    assert like is not None
    header = invoice.header.model_copy(
        update={"po_refs": like.model_copy(update={"value": (PO2_NO,)})}
    )
    _assert_suggested(_run(invoice=invoice.model_copy(update={"header": header})))


@pytest.mark.parametrize(
    ("method", "evidence"),
    [
        (LinkMethod.CONTENT, None),
        (LinkMethod.CONTENT, "no reference read; inferred from the content"),
        (LinkMethod.REVERSE, "PO number found in the text"),
    ],
)
def test_a_content_reverse_or_fallback_link_is_never_promoted(
    method: LinkMethod, evidence: str | None
) -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    link = _forged(PO_ID, d4.PO_NO, method=method, evidence=evidence)
    _, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=link)
    assert not promoted


def test_a_labeled_link_of_an_invoice_with_a_printed_po_number_is_not_a_handwritten_link() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    like = invoice.header.doc_no
    assert like is not None
    header = invoice.header.model_copy(
        update={"po_refs": like.model_copy(update={"value": (d4.PO_NO,)})}
    )
    _, promoted = _promote(
        invoice.model_copy(update={"header": header}), [_po(2, _po_doc())], PO_ID, d4.PO_NO
    )
    assert not promoted


def test_a_short_form_grn_number_naming_exactly_one_supplier_grn_promotes() -> None:
    refs = [d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]  # short form of the GRN number
    results = _run(invoice=_invoice(refs, total="590"), grn=d4._grn_document(total="590"))
    _assert_promoted(results, LinkType.INV_PO, LinkType.INV_GRN)


def test_two_supplier_grns_sharing_the_short_form_stay_suggested() -> None:
    twin = d4._source(11, d4._grn_document("GRN/OTHER/25-26/08-072", total="590"))
    refs = [d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]
    results = _run(
        invoice=_invoice(refs, total="590"), grn=d4._grn_document(total="590"), extra_docs=[twin]
    )
    _assert_suggested(results)


def test_a_short_form_grn_citing_another_po_stays_suggested() -> None:
    refs = [d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")]
    grn = d4._grn_document(po_ref="PO/26-27/08-999", total="590")
    _assert_suggested(_run(invoice=_invoice(refs, total="590"), grn=grn))


def test_a_short_form_grn_that_cites_this_po_and_another_stays_suggested() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO), d4._ref("grn", "08-072")], total="590")
    grn = d4._source(10, d4._grn_document(total="590"))
    two = {
        GRN_ID: [
            *_grn_po_auto()[GRN_ID],
            _forged(PO2_ID, PO2_NO).model_copy(
                update={
                    "from_document_id": GRN_ID,
                    "link_type": LinkType.GRN_PO,
                    "state": LinkState.AUTO,
                }
            ),
        ]
    }
    _, promoted = _promote(
        invoice,
        [_po(2, _po_doc()), _po(3, _po_doc(PO2_NO, total="5900"))],
        PO_ID,
        d4.PO_NO,
        grns=[grn],
        grn_po=two,
    )
    assert not promoted


def test_a_po_number_in_short_form_only_stays_suggested() -> None:
    ref = _typed("po", "PO/25-26/08-081", short="08-081")
    results = _run(invoice=_invoice([ref]))
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_po_link_through_the_named_grn_is_promoted_by_target_identity() -> None:
    invoice = _invoice([d4._ref("grn", "08-072")], total="590")
    grn = d4._source(10, d4._grn_document(total="590"))
    po = _po(2, _po_doc())
    via = _forged(
        PO_ID, d4.PO_NO, method=LinkMethod.VIA_GRN, via=GRN_ID, evidence="Linked through GRN"
    )
    resolution, promoted = _promote(
        invoice, [po], PO_ID, d4.PO_NO, first=via, grns=[grn], grn_po=_grn_po_auto()
    )
    assert len(promoted) == 1
    assert resolution.links[0].state is LinkState.AUTO


def test_a_po_link_through_a_grn_the_reference_does_not_name_is_not_promoted() -> None:
    invoice = _invoice([d4._ref("grn", "08-072")], total="590")
    grn = d4._source(10, d4._grn_document(total="590"))
    po = _po(2, _po_doc())
    other = _forged(
        PO_ID, d4.PO_NO, method=LinkMethod.VIA_GRN, via=UUID(int=11), evidence="Linked through GRN"
    )
    _, promoted = _promote(
        invoice, [po], PO_ID, d4.PO_NO, first=other, grns=[grn], grn_po=_grn_po_auto()
    )
    assert not promoted


def test_a_look_alike_repair_step_stays_suggested() -> None:
    for rule in ("slash_read_as_1", "stray_1_after_slash", "o_to_zero"):
        steps = [{"rule": rule, "before": "x", "after": d4.PO_NO}]
        results = _run(invoice=_invoice([_typed("po", d4.PO_NO, steps=steps)]))
        assert _inv_links(results)
        _assert_suggested(results)


def test_a_look_alike_repaired_grn_number_stays_suggested() -> None:
    steps = [{"rule": "slash_read_as_1", "before": "x", "after": "08-072"}]
    refs = [d4._ref("po", d4.PO_NO), _typed("grn", "08-072", steps=steps)]
    results = _run(invoice=_invoice(refs, total="590"), grn=d4._grn_document(total="590"))
    _assert_suggested(results)


def test_a_formatting_only_repair_is_promoted() -> None:
    for rule in ("po_prefix", "fy_space", "spaces_around_separators", "split_serial"):
        steps = [{"rule": rule, "before": "x", "after": d4.PO_NO}]
        results = _run(invoice=_invoice([_typed("po", d4.PO_NO, steps=steps)]))
        _assert_promoted(results, LinkType.INV_PO)


def test_a_mixed_formatting_and_look_alike_repair_stays_suggested() -> None:
    steps = [
        {"rule": "po_prefix", "before": "x", "after": "y"},
        {"rule": "slash_read_as_1", "before": "y", "after": d4.PO_NO},
    ]
    _assert_suggested(_run(invoice=_invoice([_typed("po", d4.PO_NO, steps=steps)])))


# --- a repaired reading that ties with a clean reading (D-024 B3h amendment) ---------------------

_DIGIT_REPAIR = [{"rule": "slash_read_as_1", "before": "PO/26-27/O8-O81", "after": d4.PO_NO}]


def _tie_refs(repaired_number: str = d4.PO_NO, *, clean: bool = True) -> list[dict[str, Any]]:
    repaired = _typed("po", repaired_number, steps=_DIGIT_REPAIR)
    return [d4._ref("po", d4.PO_NO), repaired] if clean else [repaired]


def test_a_repaired_reading_agreeing_with_a_clean_reading_promotes_the_link() -> None:
    _assert_promoted(_run(invoice=_invoice(_tie_refs())), LinkType.INV_PO)


def test_a_repaired_reading_with_another_number_than_the_clean_one_stays_suggested() -> None:
    results = _run(invoice=_invoice(_tie_refs(PO2_NO)))
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_repaired_reading_alone_stays_suggested() -> None:
    results = _run(invoice=_invoice(_tie_refs(clean=False)))
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_repaired_reading_tie_with_the_policy_off_stays_suggested() -> None:
    results = _run(invoice=_invoice(_tie_refs()), config=OFF)
    assert _inv_links(results)
    _assert_suggested(results)


def test_a_repaired_reading_tie_with_a_competing_po_stays_suggested() -> None:
    twin = _po(3, _po_doc(PO2_NO))
    results = _run(invoice=_invoice(_tie_refs()), extra_pos=[twin])
    _assert_suggested(results)


def test_canonical_refs_cases() -> None:
    from reconbench_core.mapping.links import _canonical, _canonical_refs

    number = _canonical(d4.PO_NO)
    formatting = [{"rule": "po_prefix", "before": "x", "after": d4.PO_NO}]
    # no repaired reading: unchanged (formatting repairs count as clean)
    clean_only = _invoice([d4._ref("po", d4.PO_NO), _typed("po", d4.PO_NO, steps=formatting)])
    assert _canonical_refs(clean_only, "po") == {number}
    assert _canonical_refs(clean_only, "grn") == set()
    # repaired + clean with the same number: the clean set
    assert _canonical_refs(_invoice(_tie_refs()), "po") == {number}
    # repaired number not among the clean ones, or no clean one: None
    assert _canonical_refs(_invoice(_tie_refs(PO2_NO)), "po") is None
    assert _canonical_refs(_invoice(_tie_refs(clean=False)), "po") is None


# --- D-024 B3h, 3 Dec: an already AUTO reverse link gets the proof marker ----------------------


def _reverse(
    to_id: UUID = PO_ID, number: str = d4.PO_NO, *, state: LinkState = LinkState.AUTO
) -> Any:
    """An invoice->PO reverse link as an earlier pass left it (AUTO, or still suggested)."""

    return _forged(
        to_id,
        number,
        method=LinkMethod.REVERSE,
        evidence=f"PO number found in document text: {number}",
    ).model_copy(update={"state": state, "confidence": Decimal("0.97")})


def test_an_auto_reverse_link_gets_the_marker_and_nothing_else_changes() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    resolution, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=_reverse())
    [link] = resolution.links
    before = _reverse()
    assert link.evidence == f"{before.evidence}; {HANDWRITTEN_CONTENT_EVIDENCE}"
    assert link.model_dump(exclude={"evidence"}) == before.model_dump(exclude={"evidence"})
    assert link.method is LinkMethod.REVERSE and link.state is LinkState.AUTO
    assert promoted == {(INVOICE_ID, LinkType.INV_PO, PO_ID, LinkLevel.HEADER, None)}
    assert resolution.outcome is ResolutionOutcome.LINKED


def test_the_marker_is_added_once() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    resolution, _ = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=_reverse())
    again, promoted = _promote(
        invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=resolution.links[0]
    )
    assert not promoted and again.links[0].evidence.count(HANDWRITTEN_CONTENT_EVIDENCE) == 1


def test_a_marked_auto_reverse_link_makes_recon_match() -> None:
    # The recon read path: AUTO and the marker in the evidence, as the service and the CLI do.
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    resolution, _ = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=_reverse())
    [marked] = resolution.links
    proved = marked.state is LinkState.AUTO and HANDWRITTEN_CONTENT_EVIDENCE in marked.evidence
    assert proved
    link = {
        "method": marked.method,
        "state": marked.state,
        "confidence": marked.confidence,
        "handwritten_content_proved": proved,
    }
    result = _case(_ai_invoice(lambda document: _header_without_refs(document)), link=link)
    assert _proved(result) and result.status is CaseStatus.MATCHED
    unmarked = {**link, "handwritten_content_proved": False}
    assert not _proved(_case(_ai_invoice(lambda d: _header_without_refs(d)), link=unmarked))


def test_an_auto_reverse_link_with_a_number_naming_another_po_gets_no_marker() -> None:
    po1 = _po(2, _po_doc())
    po2 = _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))
    invoice = _invoice([d4._ref("po", PO2_NO)])
    resolution, promoted = _promote(invoice, [po1, po2], PO_ID, d4.PO_NO, first=_reverse())
    assert not promoted
    assert HANDWRITTEN_CONTENT_EVIDENCE not in resolution.links[0].evidence


def test_an_auto_reverse_link_with_a_competing_po_gets_no_marker() -> None:
    twin = _po(3, _po_doc(PO2_NO))
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    resolution, promoted = _promote(
        invoice, [_po(2, _po_doc()), twin], PO_ID, d4.PO_NO, first=_reverse()
    )
    assert not promoted
    assert HANDWRITTEN_CONTENT_EVIDENCE not in resolution.links[0].evidence


def test_a_suggested_reverse_link_stays_suggested_without_a_marker() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    first = _reverse(state=LinkState.SUGGESTED)
    resolution, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=first)
    assert not promoted
    assert resolution.links == (first,)


def test_a_confirmed_reverse_link_is_left_alone() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    first = _reverse(state=LinkState.CONFIRMED)
    resolution, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=first)
    assert not promoted
    assert resolution.links == (first,)


def _with_header_po_ref(invoice: Any, number: str) -> Any:
    like = invoice.header.doc_no
    assert like is not None
    header = invoice.header.model_copy(
        update={"po_refs": like.model_copy(update={"value": (number,)})}
    )
    return invoice.model_copy(update={"header": header})


def test_an_auto_reverse_link_whose_header_po_ref_is_the_handwritten_number_gets_the_marker() -> (
    None
):
    # The reader put the handwritten mark into po_refs too: the same reading, not another one.
    invoice = _with_header_po_ref(_invoice([d4._ref("po", d4.PO_NO)]), d4.PO_NO)
    resolution, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=_reverse())
    assert promoted == {(INVOICE_ID, LinkType.INV_PO, PO_ID, LinkLevel.HEADER, None)}
    assert HANDWRITTEN_CONTENT_EVIDENCE in resolution.links[0].evidence
    assert resolution.links[0].state is LinkState.AUTO


def test_an_auto_reverse_link_whose_header_po_ref_names_another_number_gets_no_marker() -> None:
    invoice = _with_header_po_ref(_invoice([d4._ref("po", d4.PO_NO)]), PO2_NO)
    resolution, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=_reverse())
    assert not promoted
    assert HANDWRITTEN_CONTENT_EVIDENCE not in resolution.links[0].evidence


def test_a_labeled_link_with_a_header_po_ref_equal_to_the_handwritten_number_stays_suggested() -> (
    None
):
    # Only the reverse link reads a matching header number as the same reading.
    invoice = _with_header_po_ref(_invoice([d4._ref("po", d4.PO_NO)]), d4.PO_NO)
    _, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO)
    assert not promoted


def test_a_line_level_auto_reverse_link_gets_no_marker() -> None:
    invoice = _invoice([d4._ref("po", d4.PO_NO)])
    first = _reverse().model_copy(update={"level": LinkLevel.LINE, "line_no": 1})
    resolution, promoted = _promote(invoice, [_po(2, _po_doc())], PO_ID, d4.PO_NO, first=first)
    assert not promoted and resolution.links == (first,)


def test_the_policy_gates_the_promotion_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    from reconbench_core.mapping import links as links_module

    calls: list[int] = []
    real = links_module._promote_handwritten_content

    def spy(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(links_module, "_promote_handwritten_content", spy)
    _run(config=OFF)
    assert not calls
    _run(config=ON)
    assert calls
