"""Handwritten reference repair by the supplier's own documents (D-034, engine 0.1.43).

A typed handwritten PO or GRN reference whose full number failed (``normalised`` empty) but
whose short form is readable, or an annotation text whose tail is readable, is repaired when
the short form names exactly one document of the invoice's supplier and the chain agrees with
the invoice's other own-read references. No new policy: D-021 and B3h decide as before.
Synthetic numbers and documents only.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from reconbench_core.extraction.numbering import SCHEME_FY_MONTH_SERIAL as SCHEME
from reconbench_core.extraction.numbering import NumberingScheme
from reconbench_core.mapping import MappingConfig, MappingDocument, resolve_links
from reconbench_core.mapping.links import (
    _other_reference,
    _repair_refs_by_pool,
    _type_short_refs_by_pool,
    _typed_refs,
)
from reconbench_core.schema import Document, FieldVerification, LinkState, LinkType
from tests.unit import test_d4_matching as d4
from tests.unit.test_handwritten_cross_auto import EVIDENCE, _verify

INVOICE_ID = UUID(int=1)
PO_ID = UUID(int=2)
GRN_ID = UUID(int=10)
PO_NO = d4.PO_NO  # PO/26-27/08-081
GRN_NO = d4.GRN_NO  # GRN/BCSL/25-26/08-072
ON = MappingConfig(numbering=SCHEME, handwritten_cross_auto=True)
OFF = MappingConfig(numbering=SCHEME)


def _typed(
    ref_type: str,
    text: str,
    normalised: str | None,
    *,
    source: str = "model",
    short: str | None = None,
) -> dict[str, Any]:
    return {
        "type": ref_type,
        "text": text,
        "normalised": normalised,
        "short": short if normalised else None,
        "type_source": source,
        "steps": [],
        "page": 1,
    }


def _grn_ref(text: str = "GRN/BCSX/25-26/08-072") -> dict[str, Any]:
    # Other site letters than the real GRN: the short form names it.
    return _typed("grn", text, text, source="marker", short="08-072")


def _po_ref_failed(text: str = "PO/25-25/08-081") -> dict[str, Any]:
    # Financial year misread (not consecutive): normalised stays empty.
    return _typed("po", text, None, source="marker")


def _invoice(refs: list[dict[str, Any]], annotations: list[str] | None = None) -> Document:
    document = d4._invoice(refs)
    if annotations is not None:
        header = document.header.model_copy(
            update={"extras": {**document.header.extras, "annotation_refs": annotations}}
        )
        document = document.model_copy(update={"header": header})
    return _verify(document, "vendor_gstin", FieldVerification.SYSTEM_CHECK)


def _grn_of(number: str, *, gstin: str = d4.GSTIN, po_ref: str = PO_NO) -> Document:
    document = d4._grn_document(number=number, po_ref=po_ref, total="1180")
    if gstin == d4.GSTIN:
        return document
    field = document.header.vendor_gstin
    assert field is not None
    header = document.header.model_copy(
        update={"vendor_gstin": field.model_copy(update={"value": gstin})}
    )
    return document.model_copy(update={"header": header})


def _run(
    invoice: Document,
    *,
    config: MappingConfig = ON,
    grns: list[Document] | None = None,
    pos: list[Document] | None = None,
) -> dict[UUID, Any]:
    grn_docs = grns if grns is not None else [_grn_of(GRN_NO)]
    po_docs = pos if pos is not None else [d4._po_document()]
    documents = [d4._source(1, invoice)] + [
        d4._source(10 + i, doc) for i, doc in enumerate(grn_docs)
    ]
    purchase_orders = [d4._po(2 + i, doc) for i, doc in enumerate(po_docs)]
    result = resolve_links(documents, purchase_orders, config)
    return {item.document_id: item for item in result}


def _inv_links(results: dict[UUID, Any]) -> list[Any]:
    return [
        link
        for link in results[INVOICE_ID].links
        if link.link_type in {LinkType.INV_PO, LinkType.INV_GRN}
    ]


def _auto(results: dict[UUID, Any]) -> set[LinkType]:
    return {
        link.link_type
        for link in _inv_links(results)
        if link.state is LinkState.AUTO and EVIDENCE in link.evidence
    }


def _repair(
    invoice: Document,
    *,
    grns: list[Document] | None = None,
    pos: list[Document] | None = None,
    scheme: NumberingScheme = SCHEME,
) -> MappingDocument:
    grn_docs = grns if grns is not None else [_grn_of(GRN_NO)]
    po_docs = pos if pos is not None else [d4._po_document()]
    documents = (d4._source(1, invoice), *(d4._source(10 + i, g) for i, g in enumerate(grn_docs)))
    purchase_orders = tuple(d4._po(2 + i, doc) for i, doc in enumerate(po_docs))
    return _repair_refs_by_pool(documents, purchase_orders, scheme)[0]


def _normalised(source: MappingDocument, ref_type: str) -> list[str]:
    return [str(ref["normalised"]) for ref in _typed_refs(source.document, ref_type, pool=True)]


# --- case P: the PO number's year was misread, the short form is right --------------------


def _case_p() -> Document:
    return _invoice([_grn_ref(), _grn_ref("GRN/BCS/25-26/08-072"), _po_ref_failed()])


def test_case_p_po_repaired_and_linked_auto() -> None:
    repaired = _repair(_case_p())
    [po_ref] = _typed_refs(repaired.document, "po", pool=True)
    assert po_ref["normalised"] == PO_NO
    assert po_ref["short"] == "08-081"
    assert po_ref["repaired"] == "pool"
    assert po_ref["steps"][-1] == {
        "rule": "pool_repair",
        "before": "PO/25-25/08-081",
        "after": PO_NO,
    }
    assert _auto(_run(_case_p())) == {LinkType.INV_PO, LinkType.INV_GRN}


def test_case_p_without_d021_is_at_most_suggested() -> None:
    results = _run(_case_p(), config=OFF)
    links = _inv_links(results)
    assert links and all(link.state is LinkState.SUGGESTED for link in links)
    assert not any(EVIDENCE in link.evidence for link in links)


def test_case_p_unrepaired_stays_suggested_with_the_failed_ref() -> None:
    # Same invoice, but no GRN of this supplier cites the PO: nothing is repaired.
    results = _run(_case_p(), grns=[_grn_of(GRN_NO, po_ref="PO/26-27/08-999")])
    assert _auto(results) == set()


# --- case G: the GRN prefix was garbled, the tail is readable --------------------------------


def _case_g() -> Document:
    return _invoice(
        [_typed("po", PO_NO, PO_NO, source="marker", short="08-081")], ["GRX/B25S725-26/08-072"]
    )


def test_case_g_grn_made_from_annotation_and_linked_auto() -> None:
    repaired = _repair(_case_g())
    [grn_ref] = _typed_refs(repaired.document, "grn", pool=True)
    assert grn_ref["normalised"] == GRN_NO
    assert grn_ref["short"] == "08-072"
    assert grn_ref["type_source"] == "pool"
    assert grn_ref["repaired"] == "pool"
    assert _typed_refs(repaired.document, "po", pool=True)[0]["normalised"] == PO_NO
    assert _auto(_run(_case_g())) == {LinkType.INV_PO, LinkType.INV_GRN}


def test_case_g_other_supplier_grn_with_same_short_is_ignored() -> None:
    other = _grn_of("GRN/OTHR/25-26/08-072", gstin=d4.OTHER_GSTIN)
    repaired = _repair(_case_g(), grns=[other, _grn_of(GRN_NO)])
    assert _normalised(repaired, "grn") == [GRN_NO]
    assert _auto(_run(_case_g(), grns=[other, _grn_of(GRN_NO)])) == {
        LinkType.INV_PO,
        LinkType.INV_GRN,
    }


def test_case_g_only_other_supplier_grn_means_no_repair() -> None:
    other = _grn_of(GRN_NO, gstin=d4.OTHER_GSTIN)
    source = d4._source(1, _case_g())
    repaired = _repair(_case_g(), grns=[other])
    assert repaired.document.header.extras == source.document.header.extras
    assert _auto(_run(_case_g(), grns=[other])) == set()


def test_case_g_two_supplier_grns_with_that_short_form_mean_no_repair() -> None:
    twin = _grn_of("GRN/BCSM/25-26/08-072")
    repaired = _repair(_case_g(), grns=[_grn_of(GRN_NO), twin])
    assert _normalised(repaired, "grn") == []


def test_tail_fitting_both_forms_with_one_po_and_one_grn_of_that_short_is_ambiguous() -> None:
    # The PO and the GRN share the short form 08-072: the pool cannot type the annotation.
    po_same_short = d4._po_document(number="PO/26-27/08-072")
    invoice = _invoice(
        [_typed("po", PO_NO, PO_NO, source="marker", short="08-081")], ["GRX/B25S725-26/08-072"]
    )
    repaired = _repair(invoice, pos=[d4._po_document(), po_same_short])
    assert _normalised(repaired, "grn") == []


def test_annotation_covered_by_a_typed_reference_is_not_repaired_twice() -> None:
    covered = _invoice(
        [
            _typed("po", PO_NO, PO_NO, source="marker", short="08-081"),
            _typed("grn", "25-26/08-072", None, source="marker"),
        ],
        ["25-26/08-072"],
    )
    repaired = _repair(covered)
    # The failed typed GRN reference (candidate a) is repaired; no second reference is added.
    assert len(_typed_refs(repaired.document, "grn", pool=True)) == 1


# --- guards --------------------------------------------------------------------------------


def test_short_form_naming_two_supplier_documents_is_not_repaired() -> None:
    twin = d4._po_document(number="PO/25-26/08-081")
    repaired = _repair(_case_p(), pos=[d4._po_document(), twin])
    assert _normalised(repaired, "po") == []


def test_chain_disagreeing_is_not_repaired() -> None:
    other_po = "PO/26-27/08-999"
    repaired = _repair(_case_p(), grns=[_grn_of(GRN_NO, po_ref=other_po)])
    assert _normalised(repaired, "po") == []
    # For a repaired GRN the chain is the same: the GRN cites another PO than the typed one.
    repaired_g = _repair(_case_g(), grns=[_grn_of(GRN_NO, po_ref=other_po)])
    assert _normalised(repaired_g, "grn") == []


def test_other_supplier_po_with_the_same_short_form_alone_is_not_repaired() -> None:
    other = d4._po_document(gstin=d4.OTHER_GSTIN)
    repaired = _repair(_case_p(), pos=[other])
    assert _normalised(repaired, "po") == []


def test_only_this_suppliers_po_is_chosen_when_both_suppliers_have_the_short_form() -> None:
    other = d4._po_document(number="PO/26-27/08-081X", gstin=d4.OTHER_GSTIN)
    repaired = _repair(_case_p(), pos=[other, d4._po_document()])
    assert _normalised(repaired, "po") == [PO_NO]


def test_repaired_refs_alone_never_prove_each_other() -> None:
    invoice = _invoice(
        [_po_ref_failed(), _typed("grn", "GRN/BCSX/25-25/08-072", None, source="marker")]
    )
    repaired = _repair(invoice)
    assert _normalised(repaired, "po") == []
    assert _normalised(repaired, "grn") == []


def test_a_pool_made_partner_does_not_prove_a_repair() -> None:
    # The only GRN partner is itself a pool-retyped or repaired reference.
    partner = {**_grn_ref(), "retyped": "pool"}
    repaired = _repair(_invoice([partner, _po_ref_failed()]))
    assert _normalised(repaired, "po") == []


def test_written_month_must_equal_the_documents_month() -> None:
    invoice = _invoice(
        [_grn_ref(), _grn_ref("GRN/BCS/25-26/08-072"), _po_ref_failed("PO/25-25/09-081")]
    )
    assert _normalised(_repair(invoice), "po") == []


def test_model_or_marker_sources_only() -> None:
    # A failed model-read GRN reference keeps the invoice a candidate, so the loop looks at
    # the pattern-read PO reference too and must leave it.
    invoice = _invoice(
        [
            _grn_ref(),
            _typed("grn", "GRN/BCSX/25-25/08-077", None, source="model"),
            _typed("po", "PO/25-25/08-081", None, source="pattern"),
        ]
    )
    assert _normalised(_repair(invoice), "po") == []


def test_empty_scheme_does_nothing() -> None:
    invoice = _case_p()
    source = d4._source(1, invoice)
    out = _repair_refs_by_pool((source,), (d4._po(2, d4._po_document()),), NumberingScheme.none())
    assert out == (source,)
    results = _run(invoice, config=MappingConfig(handwritten_cross_auto=True))
    assert _auto(results) == set()


def test_a_correct_normalised_reference_is_untouched() -> None:
    invoice = _invoice([_typed("po", PO_NO, PO_NO, source="marker", short="08-081"), _grn_ref()])
    source = d4._source(1, invoice)
    grn = d4._source(10, _grn_of(GRN_NO))
    out = _repair_refs_by_pool((source, grn), (d4._po(2, d4._po_document()),), SCHEME)
    assert out[0] is source and out[1] is grn


def test_repair_changes_only_typed_refs_never_printed_fields() -> None:
    before = _case_p()
    after = _repair(before).document
    assert after.header.po_refs == before.header.po_refs
    assert {k: v for k, v in after.header.extras.items() if k != "typed_refs"} == {
        k: v for k, v in before.header.extras.items() if k != "typed_refs"
    }
    assert after.lines == before.lines


def test_repair_does_not_feed_the_d026_retype() -> None:
    repaired = _repair(_case_g())
    out = _type_short_refs_by_pool(
        (repaired, d4._source(10, _grn_of(GRN_NO))), (d4._po(2, d4._po_document()),), SCHEME
    )
    assert _typed_refs(out[0].document, "grn", pool=True) == _typed_refs(
        repaired.document, "grn", pool=True
    )


def test_other_reference_does_not_newly_block_for_the_repaired_pair() -> None:
    repaired = _repair(_case_p())
    po = d4._po(2, d4._po_document())
    grn = d4._source(10, _grn_of(GRN_NO))
    assert _other_reference(repaired, po, grn, (repaired, grn), (po,), SCHEME) is False
    # An unrepaired failed ref (normalised empty) is invisible to it, as before.
    plain = d4._source(1, _case_p())
    assert _other_reference(plain, po, grn, (plain, grn), (po,), SCHEME) is False


def test_other_reference_ignores_pool_refs_even_for_another_po() -> None:
    # Pool refs are invisible to _other_reference: linking another PO is not blocked by them.
    repaired = _repair(_case_p())
    other_po = d4._po(3, d4._po_document(number="PO/26-27/08-090"))
    real = d4._po(2, d4._po_document())
    grn = d4._source(10, _grn_of(GRN_NO))
    plain = d4._source(1, _case_p())
    args = (grn, (repaired, grn), (real, other_po), SCHEME)
    assert _other_reference(repaired, other_po, *args) == _other_reference(
        plain, other_po, grn, (plain, grn), (real, other_po), SCHEME
    )


# --- regression: a pool ref must not demote links that stood without it (B3h tie rule) -----

BOTH = MappingConfig(numbering=SCHEME, handwritten_cross_auto=True, handwritten_content_auto=True)


def _summary(results: dict[UUID, Any]) -> list[tuple[Any, ...]]:
    return sorted(
        (
            str(item.document_id),
            str(link.link_type),
            str(link.to_document_id),
            str(link.state),
            link.evidence,
            link.confidence,
        )
        for item in results.values()
        for link in item.links
    )


def _crun(invoice: Document, grn_total: str = "590") -> dict[UUID, Any]:
    from tests.scenarios.test_handwritten_content_auto import _run as content_run

    # The GRN total differs from the invoice total (partial delivery): D-021 cannot fire, B3h
    # (invoice total = PO total) is what makes the links AUTO.
    return content_run(invoice=invoice, grn=d4._grn_document(total=grn_total), config=BOTH)


def _b3h_invoice(shape: int) -> Document:
    from tests.scenarios.test_handwritten_content_auto import _extras
    from tests.scenarios.test_handwritten_content_auto import _invoice as content_invoice
    from tests.scenarios.test_handwritten_content_auto import _typed as content_typed

    po = content_typed("po", PO_NO, type_source="marker")
    tail = "GRX/B25S725-26/08-072"
    if shape == 1:
        # One marker PO ref; the annotations hold a PO-like text and the garbled GRN tail.
        return _extras(content_invoice([po]), annotation_refs=["PO/25-25/08-081", tail])
    # Two marker PO refs and a marker GRN ref with another site; the repair adds a pool GRN ref.
    grn = content_typed("grn", "GRN/BCS/25-26/08-072", type_source="marker", short="08-072")
    return _extras(content_invoice([po, dict(po), grn]), annotation_refs=[tail])


def test_pool_refs_leave_existing_b3h_links_exactly_as_without_the_rule(
    monkeypatch: Any,
) -> None:
    from reconbench_core.mapping import links as links_module

    for shape in (1, 2):
        invoice = _b3h_invoice(shape)
        repaired = _repair(invoice, grns=[d4._grn_document(total="590")])
        assert any(
            ref.get("repaired") == "pool"
            for ref in _typed_refs(repaired.document, "grn", pool=True)
        ), shape
        with_rule = _crun(invoice)
        with monkeypatch.context() as patch:
            patch.setattr(links_module, "_repair_refs_by_pool", lambda documents, *_: documents)
            baseline = _crun(invoice)
        assert any(link.state is LinkState.AUTO for link in _inv_links(baseline)), shape
        assert _summary(with_rule) == _summary(baseline), shape


def test_pool_refs_are_invisible_outside_the_three_way_check() -> None:
    from reconbench_core.mapping.links import _extra_values

    invoice = _b3h_invoice(2)
    repaired = _repair(invoice, grns=[d4._grn_document(total="590")]).document
    assert _typed_refs(repaired, "grn") == _typed_refs(invoice, "grn")
    assert len(_typed_refs(repaired, "grn", pool=True)) == 2
    texts = _extra_values(repaired, {"typed_refs"})
    assert "pool_repair" not in " ".join(texts)


# --- fallback only: an invoice that already has an AUTO header link is left exactly as is ----


def _shape_labeled() -> Document:
    """A marker PO ref equal to the PO number (a labeled AUTO PO link by B3h), plus an uncovered
    garbled GRN annotation that names a GRN citing that PO."""

    from tests.scenarios.test_handwritten_content_auto import _extras
    from tests.scenarios.test_handwritten_content_auto import _invoice as content_invoice
    from tests.scenarios.test_handwritten_content_auto import _typed as content_typed

    invoice = _extras(
        content_invoice([content_typed("po", PO_NO, type_source="marker")]),
        annotation_refs=["GRX/B25S725-26/08-072"],
    )
    return invoice


def _without_repair(monkeypatch: Any, invoice: Document) -> dict[UUID, Any]:
    from reconbench_core.mapping import links as links_module

    with monkeypatch.context() as patch:
        patch.setattr(links_module, "_repair_refs_by_pool", lambda documents, *_: documents)
        return _crun(invoice, "1180")


def test_an_invoice_with_an_auto_header_link_is_left_exactly_as_without_the_repair(
    monkeypatch: Any,
) -> None:
    invoice = _shape_labeled()
    # The repair would add a GRN reference here ...
    repaired = _repair(invoice, grns=[_grn_of(GRN_NO)])
    assert any(
        ref.get("repaired") == "pool" for ref in _typed_refs(repaired.document, "grn", pool=True)
    )
    baseline = _without_repair(monkeypatch, invoice)
    assert any(
        link.state is LinkState.AUTO and link.link_type is LinkType.INV_PO
        for link in _inv_links(baseline)
    )
    # ... but the invoice already links AUTO without it, so nothing changes.
    assert _summary(_crun(invoice, "1180")) == _summary(baseline)


def test_the_repair_still_applies_to_an_invoice_without_an_auto_header_link() -> None:
    results = _run(_case_p())
    assert _auto(results) == {LinkType.INV_PO, LinkType.INV_GRN}
