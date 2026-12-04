"""D-024 B3i: a GRN's printed PO number is system-checked on one-to-one line evidence and on
receipt capacity (not invoice billing), so the GRN-to-PO link can turn AUTO.

Every broken condition keeps the link suggested (hard zero: no false auto link). Synthetic
documents only.
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any
from uuid import UUID

from reconbench_core.mapping import MappingConfig, MappingDocument, MappingPO, resolve_links
from reconbench_core.mapping.links import (
    OPENING_SUPPORT,
    _direct_grn_po_amount,
    _strict_one_to_one_pairs,
)
from reconbench_core.schema import (
    DocType,
    Document,
    FieldOrigin,
    FieldSource,
    FieldVerification,
    LinkState,
    LinkType,
)
from tests.unit import test_d4_matching as d4

GRN_ID = UUID(int=5)
PO_ID = UUID(int=2)
OTHER_GRN = UUID(int=6)
CONFIG = MappingConfig()

GOODS = (("Cotton gloves large", 4, 100), ("Cotton gloves small", 3, 80))


def _po_doc(
    lines: Sequence[tuple[str, int, int]] = GOODS,
    *,
    number: str = d4.PO_NO,
    gstin: str = d4.GSTIN,
    status: str | None = None,
) -> Document:
    rows = "".join(
        f"<Line><Description>{desc}</Description><Qty>{qty}</Qty><Rate>{rate}</Rate>"
        f"<Amount>{qty * rate}</Amount></Line>"
        for desc, qty, rate in lines
    )
    state = f"<Status>{status}</Status>" if status else ""
    return d4._document(
        f"<PurchaseOrder><OrderNo>{number}</OrderNo><OrderDate>20260801</OrderDate>"
        f"<Supplier>Acme Supplies</Supplier><SupplierGSTIN>{gstin}</SupplierGSTIN>{state}"
        f"<TaxableTotal>1000</TaxableTotal><GrandTotal>1180</GrandTotal>{rows}"
        "</PurchaseOrder>",
        DocType.PO,
    )


def _grn_doc(
    lines: Sequence[tuple[str, int, int]] = GOODS,
    *,
    po_ref: str = d4.PO_NO,
    gstin: str = d4.GSTIN,
) -> Document:
    rows = "".join(
        f"<Line><Description>{desc}</Description><Qty>{qty}</Qty><Rate>{rate}</Rate>"
        f"<Amount>{qty * rate}</Amount></Line>"
        for desc, qty, rate in lines
    )
    total = sum(qty * rate for _, qty, rate in lines)
    return d4._document(
        f"<GRN><GRNNo>{d4.GRN_NO}</GRNNo><GRNDate>20260810</GRNDate>"
        f"<Supplier>Acme Supplies</Supplier><SupplierGSTIN>{gstin}</SupplierGSTIN>"
        f"<PORef>{po_ref}</PORef><GrandTotal>{total}</GrandTotal>{rows}</GRN>",
        DocType.GRN,
    )


def _po(
    document: Document,
    *,
    billed_out: bool = False,
    received: dict[UUID, dict[int, Decimal]] | None = None,
    vendor: UUID = d4.VENDOR,
    number: int = 2,
) -> MappingPO:
    """``billed_out``: invoices used every line up (open balance 0). ``received``: receipts."""

    left = Decimal("0") if billed_out else Decimal("100")
    return MappingPO(
        document_id=UUID(int=number),
        vendor_id=vendor,
        document=document,
        open_balance=Decimal("0") if billed_out else Decimal("1000"),
        open_qty_by_line={line.line_no: left for line in document.lines},
        grn_support_qty_by_line={},
        open_grn_qty_by_line={},
        grn_support_by_source={},
        received_by_source=received,
    )


def _link(grn: Document, *pos: MappingPO) -> Any:
    source = MappingDocument(document_id=GRN_ID, natural_key="5", vendor_id=d4.VENDOR, document=grn)
    [resolution] = resolve_links([source], list(pos), CONFIG)
    return resolution


def _is_auto(grn: Document, *pos: MappingPO) -> bool:
    resolution = _link(grn, *pos)
    return any(
        link.state is LinkState.AUTO and link.link_type is LinkType.GRN_PO
        for link in resolution.links
    )


def _source(grn: Document) -> MappingDocument:
    return MappingDocument(document_id=GRN_ID, natural_key="5", vendor_id=d4.VENDOR, document=grn)


# --- Fix A: one-to-one line evidence ----------------------------------------------------


def test_distinct_descriptions_pair_one_to_one_and_the_link_is_auto() -> None:
    po = _po(_po_doc())
    assert _strict_one_to_one_pairs(_source(_grn_doc()), po, CONFIG) is not None
    assert _direct_grn_po_amount(_source(_grn_doc()), po, CONFIG)
    assert _is_auto(_grn_doc(), po)


def test_a_duplicate_description_on_the_po_gives_no_strict_pairing() -> None:
    doc = _po_doc((("Cotton gloves large", 4, 100), ("Cotton gloves large", 3, 100)))
    grn = _grn_doc((("Cotton gloves large", 3, 100),))
    assert _strict_one_to_one_pairs(_source(grn), _po(doc), CONFIG) is None


def test_two_grn_lines_on_one_po_line_give_no_strict_pairing() -> None:
    grn = _grn_doc((("Cotton gloves large", 1, 100), ("Cotton gloves large", 1, 100)))
    assert _strict_one_to_one_pairs(_source(grn), _po(_po_doc()), CONFIG) is None


def test_a_grn_quantity_above_the_ordered_quantity_gives_no_strict_pairing() -> None:
    grn = _grn_doc((("Cotton gloves large", 5, 100), ("Cotton gloves small", 3, 80)))
    assert _strict_one_to_one_pairs(_source(grn), _po(_po_doc()), CONFIG) is None


def test_a_rate_one_rupee_off_gives_no_strict_pairing() -> None:
    grn = _grn_doc((("Cotton gloves large", 4, 101), ("Cotton gloves small", 3, 80)))
    assert _strict_one_to_one_pairs(_source(grn), _po(_po_doc()), CONFIG) is None
    near = _grn_doc((("Cotton gloves large", 4, 100), ("Cotton gloves small", 3, 80)))
    assert _strict_one_to_one_pairs(_source(near), _po(_po_doc()), CONFIG) is not None


def test_a_grn_line_without_a_description_gives_no_strict_pairing() -> None:
    grn = _grn_doc((("Cotton gloves large", 4, 100), ("", 3, 80)))
    assert _strict_one_to_one_pairs(_source(grn), _po(_po_doc()), CONFIG) is None


def test_a_description_the_po_does_not_have_gives_no_strict_pairing() -> None:
    grn = _grn_doc((("Cotton gloves large", 4, 100), ("Safety boots", 3, 80)))
    assert _strict_one_to_one_pairs(_source(grn), _po(_po_doc()), CONFIG) is None


def test_serial_numbers_printed_beside_the_item_do_not_break_strict_pairing() -> None:
    # D-025: a digit run of 8 or more is a serial number, not the item (as in align).
    grn = _grn_doc(
        (
            ("Cotton gloves large 1700132001175 1700132001051", 4, 100),
            ("Cotton gloves small", 3, 80),
        )
    )
    po = _po(_po_doc(), billed_out=True, received={GRN_ID: {1: Decimal("4"), 2: Decimal("3")}})
    assert _strict_one_to_one_pairs(_source(grn), po, CONFIG) is not None
    assert _is_auto(grn, po)


def test_a_short_number_in_the_description_still_breaks_strict_pairing() -> None:
    grn = _grn_doc((("Cotton gloves large 1234567", 4, 100), ("Cotton gloves small", 3, 80)))
    assert _strict_one_to_one_pairs(_source(grn), _po(_po_doc()), CONFIG) is None


def test_po_lines_equal_without_their_serials_make_the_pairing_ambiguous() -> None:
    doc = _po_doc(
        (("Cotton gloves large 11112222", 4, 100), ("Cotton gloves large 33334444", 3, 100))
    )
    grn = _grn_doc((("Cotton gloves large 11112222", 3, 100),))
    assert _strict_one_to_one_pairs(_source(grn), _po(doc), CONFIG) is None


def test_a_conflicting_item_code_gives_no_strict_pairing() -> None:
    grn = _grn_doc(GOODS)
    po = _po_doc()
    coded = []
    for index, line in enumerate(po.lines):
        code = line.description.model_copy(update={"value": f"CODE{index}X"})  # type: ignore[union-attr]
        coded.append(line.model_copy(update={"item_code": code}))
    grn_lines = [
        line.model_copy(
            update={"item_code": line.description.model_copy(update={"value": "OTHER9"})}  # type: ignore[union-attr]
        )
        for line in grn.lines
    ]
    assert (
        _strict_one_to_one_pairs(
            _source(grn.model_copy(update={"lines": tuple(grn_lines)})),
            _po(po.model_copy(update={"lines": tuple(coded)})),
            CONFIG,
        )
        is None
    )


def test_a_grn_without_lines_stays_suggested() -> None:
    grn = _grn_doc(())
    assert not _is_auto(grn, _po(_po_doc()))
    assert not _is_auto(grn, _po(_po_doc(), billed_out=True, received={}))


def test_a_grn_line_that_fails_one_condition_stays_suggested() -> None:
    bad = _grn_doc((("Cotton gloves large", 4, 101), ("Cotton gloves small", 3, 80)))
    assert not _is_auto(bad, _po(_po_doc()))


# --- vendor, status, identity -----------------------------------------------------------


def test_a_different_vendor_or_gstin_gives_no_auto_link() -> None:
    other = UUID(int=999)
    assert not _is_auto(_grn_doc(), _po(_po_doc(), vendor=other))
    assert not _is_auto(_grn_doc(), _po(_po_doc(), vendor=other, billed_out=True, received={}))


def test_two_pos_with_the_same_number_for_different_vendors_link_only_the_same_vendor() -> None:
    a = _po(_po_doc(), number=2)
    b = _po(_po_doc(), number=3, vendor=UUID(int=998))
    autos = [
        link.to_document_id
        for link in _link(_grn_doc(), a, b).links
        if link.state is LinkState.AUTO
    ]
    assert autos == [UUID(int=2)]
    only_other = [link for link in _link(_grn_doc(), b).links if link.state is LinkState.AUTO]
    assert not only_other


def test_a_closed_or_cancelled_po_stays_suggested() -> None:
    for status in ("closed", "cancelled"):
        po = _po(_po_doc(status=status), received={})
        assert not _is_auto(_grn_doc(), po)
        assert not _is_auto(_grn_doc(), _po(_po_doc(status=status), billed_out=True, received={}))


# --- Fix B': receipt capacity ----------------------------------------------------------


def test_a_po_billed_out_by_invoices_still_evidences_a_grn_that_fits() -> None:
    received = {OTHER_GRN: {1: Decimal("0")}}
    billed = _po(_po_doc(), billed_out=True, received=received)
    assert _is_auto(_grn_doc(), billed)
    # Without the receipt snapshot nothing changes: the billed-out PO is not open.
    assert not _is_auto(_grn_doc(), _po(_po_doc(), billed_out=True, received=None))


def test_a_po_already_received_by_another_grn_stays_suggested() -> None:
    received = {OTHER_GRN: {1: Decimal("3"), 2: Decimal("0")}}
    assert not _is_auto(_grn_doc(), _po(_po_doc(), billed_out=True, received=received))
    opening = {OPENING_SUPPORT: {2: Decimal("1")}}
    assert not _is_auto(_grn_doc(), _po(_po_doc(), billed_out=True, received=opening))


def test_the_grns_own_receipt_never_uses_up_its_own_capacity() -> None:
    own = {GRN_ID: {1: Decimal("4"), 2: Decimal("3")}}
    assert _is_auto(_grn_doc(), _po(_po_doc(), billed_out=True, received=own))


def test_receipts_that_leave_exactly_enough_still_fit() -> None:
    left = {OTHER_GRN: {1: Decimal("0"), 2: Decimal("0")}}
    assert _is_auto(_grn_doc(), _po(_po_doc(), billed_out=True, received=left))
    full = {OTHER_GRN: {1: Decimal("1")}}
    assert not _is_auto(_grn_doc(), _po(_po_doc(), billed_out=True, received=full))


# --- R1: unverified AI values never auto ------------------------------------------------


def test_an_ai_read_po_reference_is_never_system_checked() -> None:
    grn = _grn_doc()
    field = grn.header.po_refs
    ai = field.model_copy(
        update={
            "source": FieldSource.AI,
            "origin": FieldOrigin.AI,
            "verification": FieldVerification.NONE,
        }
    )
    grn = grn.model_copy(update={"header": grn.header.model_copy(update={"po_refs": ai})})
    assert not _is_auto(grn, _po(_po_doc()))
    assert not _is_auto(grn, _po(_po_doc(), billed_out=True, received={}))


# --- end to end: the AUTO GRN link unlocks the invoice's content promotion (B3h) ----------


def _invoice_states(grn: Document, po: MappingPO) -> tuple[set[LinkType], set[LinkType]]:
    from tests.scenarios import test_handwritten_content_auto as hw

    grn = hw._with_uom(grn)
    po = po.model_copy(update={"document": hw._with_uom(po.document)})

    invoice = hw._invoice([d4._ref("po", d4.PO_NO), hw._typed("grn", d4.GRN_NO)], total="640")
    documents = [d4._source(1, invoice), d4._source(10, grn)]
    results = {
        item.document_id: item
        for item in resolve_links(documents, [po], MappingConfig(handwritten_content_auto=True))
    }
    links = [
        link
        for link in results[UUID(int=1)].links
        if link.link_type in {LinkType.INV_PO, LinkType.INV_GRN}
    ]
    auto = {link.link_type for link in links if link.state is LinkState.AUTO}
    return auto, {link.link_type for link in links}


def test_an_auto_grn_po_link_lets_the_invoice_links_be_promoted() -> None:
    auto, seen = _invoice_states(_grn_doc(), _po(_po_doc()))
    assert seen == {LinkType.INV_PO, LinkType.INV_GRN}
    assert auto == {LinkType.INV_PO, LinkType.INV_GRN}


def test_without_the_grn_evidence_the_invoice_links_stay_suggested() -> None:
    # Same total as the good GRN, but a rate one rupee off on one line: no GRN-to-PO evidence.
    bad = _grn_doc((("Cotton gloves large", 4, 101), ("Cotton gloves small", 3, 79)))
    assert not _is_auto(bad, _po(_po_doc()))
    auto, seen = _invoice_states(bad, _po(_po_doc()))
    assert seen and not auto
