"""D-024 part A: single AI values the PO, GRN and arithmetic prove, without the OCR.

Policy ``ai_proof_without_ocr`` (default off). Hard zeros: every test that breaks one proof
must leave the value out of the proved list, and the case out of Matched. Synthetic data.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.recon import engine as recon_engine
from reconbench_core.schema import (
    CaseResult,
    CaseStatus,
    DocType,
    Document,
    FieldEvidence,
    FieldOrigin,
    FieldSource,
    LinkState,
    POStatus,
    ReasonCode,
)
from tests.scenarios.test_proof_by_match import (
    _GSTIN,
    _OTHER_GSTIN,
    _cross,
    _downgraded_link,
    _each_value,
    _header,
    _line,
    _po,
    _read_by_ai,
)
from tests.unit import test_phase4_reconciliation as recon_case

_MATCHED = {CaseStatus.MATCHED, CaseStatus.MATCHED_FLAGS}
_BUYER = _OTHER_GSTIN  # state 29; the supplier GSTIN is state 27, so the tax is IGST
_ON = ReconciliationConfig(
    ai_proof_without_ocr="on", descriptive_ai_values="on", buyer_entities=(_BUYER,)
)
_OFF = ReconciliationConfig(descriptive_ai_values="on", buyer_entities=(_BUYER,))
_RUN = date(2026, 2, 2)
_EVERYTHING = {
    "line 1 quantity",
    "line 1 rate",
    "line 1 amount",
    "vendor_gstin",
    "taxable_total",
    "igst",
    "grand_total",
    "po_refs",
    "doc_no",
    "doc_date",
}


def _po_doc(**changes: Any) -> Document:
    """A PO whose proof fields are all read: unit of measure on its line, GSTIN on the header."""

    return _line(_po(), uom="NOS")


def _grn_doc(accepted: int = 10) -> Document:
    grn = recon_case._document(recon_case._grn_xml(accepted, accepted=accepted), DocType.GRN)
    return _header(grn, vendor_gstin=_GSTIN)


def _invoice(change: Any = None, default: str = "ai_only", **outcomes: str) -> Document:
    """A scanned invoice every value of which only the AI read (the OCR has no reading)."""

    document = recon_case._document(recon_case._invoice_xml("INV-2201", 10), DocType.INVOICE)
    document = _header(document, vendor_gstin=_GSTIN, po_refs=("PO-100",))
    document = _line(document, tax_rate=Decimal("18"))
    rules_read = {name: getattr(document.lines[0], name) for name in ("tax_rate", "line_type")}
    if change is not None:
        document = change(document)
    document = _each_value(document, _read_by_ai)
    # The line tax rate and type stay rules values: Part A does not prove them (not in A1).
    document = document.model_copy(
        update={"lines": (document.lines[0].model_copy(update=rules_read),)}
    )
    names = [
        f"header_{name}"
        for name in type(document.header).model_fields
        if getattr(document.header, name) is not None
    ]
    return _cross(document, **{name: default for name in names} | outcomes)


def _run(
    invoice: Document,
    *,
    config: ReconciliationConfig = _ON,
    po: Document | None = None,
    grn: Document | None = None,
    link_state: LinkState = LinkState.AUTO,
    run_date: date = _RUN,
    extra_invoices: tuple[Document, ...] = (),
) -> CaseResult:
    po_record = recon_case._record(1, po or _po_doc(), DocType.PO)
    grn_record = recon_case._record(2, grn or _grn_doc(), DocType.GRN)
    record = recon_case._record(3, invoice, DocType.INVOICE)
    documents = [po_record, grn_record, record]
    links = [
        _downgraded_link(11, record.document_id, po_record.document_id, state=link_state),
        recon_case._link(10, grn_record.document_id, po_record.document_id),
    ]
    for offset, other in enumerate(extra_invoices):
        other_record = recon_case._record(20 + offset, other, DocType.INVOICE)
        documents.append(other_record)
        links.append(_downgraded_link(30 + offset, other_record.document_id, po_record.document_id))
    snapshot = ReconciliationSnapshot(documents=tuple(documents), links=tuple(links))
    results = evaluate(snapshot, config, run_date)
    [result] = [item for item in results if item.invoice_id == record.document_id]
    return result


def _check(result: CaseResult, check_id: str = "s1.ai_values_verified") -> Any:
    found = [check for check in result.checks if check.check_id == check_id]
    return found[0] if found else None


def _proved(result: CaseResult) -> set[str]:
    check = _check(result)
    return {item["field"] for item in check.evidence.get("proved", [])} if check else set()


def _misread_totals(
    document: Document,
    *,
    taxable: str = "480000",
    igst: str = "86400",
    total: str = "566400",
    **more: object,
) -> Document:
    return _header(
        document,
        taxable_total=Decimal(taxable),
        igst=Decimal(igst),
        grand_total=Decimal(total),
        **more,
    )


# --- the policy is off by default and off changes nothing -----------------------------------


def test_default_is_off() -> None:
    assert ReconciliationConfig().ai_proof_without_ocr == "off"


def test_off_never_runs_the_proof_and_keeps_every_ai_value_in_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object, **kwargs: object) -> object:
        raise AssertionError("the proof ran with the policy off")

    monkeypatch.setattr(recon_engine, "_proved_values", refuse)
    monkeypatch.setattr(recon_engine, "_source_untrusted", refuse)
    result = _run(_invoice(), config=_OFF)

    assert result.status is CaseStatus.NEEDS_REVIEW
    assert {ReasonCode.AI_VALUE_UNVERIFIED, ReasonCode.LOW_CONFIDENCE_DATA} <= set(
        result.reason_codes
    )
    check = _check(result)
    assert "proved" not in check.evidence
    assert (
        "vendor_gstin" in check.evidence["fields"] and "line 1 quantity" in check.evidence["fields"]
    )


def test_off_and_on_agree_when_nothing_is_proved() -> None:
    # A PO the proof cannot trust blocks every proof: the case is as it was with the policy off.
    def untrusted(document: Document) -> Document:
        header = document.header.model_copy(
            update={"extras": {**document.header.extras, "review_fields": ["doc_date"]}}
        )
        return document.model_copy(update={"header": header})

    off = _run(_invoice(), config=_OFF, po=untrusted(_po_doc()))
    on = _run(_invoice(), config=_ON, po=untrusted(_po_doc()))
    exclude = {"rules_hash", "lines"}
    assert on.model_dump(exclude=exclude) == off.model_dump(exclude=exclude)
    assert [line.model_dump(exclude={"rules_hash"}) for line in on.lines] == [
        line.model_dump(exclude={"rules_hash"}) for line in off.lines
    ]


# --- the proof holds: one positive per A1 row -----------------------------------------------


def test_every_a1_row_is_proved_and_the_invoice_matches_without_the_ocr() -> None:
    result = _run(_invoice())

    assert result.status is CaseStatus.MATCHED, [
        (check.check_id, check.result.value) for check in result.checks
    ]
    assert _proved(result) >= _EVERYTHING
    assert not {ReasonCode.AI_VALUE_UNVERIFIED, ReasonCode.LOW_CONFIDENCE_DATA} & set(
        result.reason_codes
    )
    check = _check(result)
    assert check.result.value == "pass"
    assert all(set(item) == {"field", "reason"} for item in check.evidence["proved"])
    # The supplier name was set aside because the proved GSTIN stands for it (D-023).
    assert "vendor_name" in {item["field"] for item in check.evidence["set_aside"]}


@pytest.mark.parametrize("name", sorted(_EVERYTHING))
def test_each_a1_row_is_proved_on_the_clean_invoice(name: str) -> None:
    assert name in _proved(_run(_invoice()))


def test_without_the_policy_the_same_invoice_still_needs_a_person() -> None:
    assert _run(_invoice(), config=_OFF).status is CaseStatus.NEEDS_REVIEW


def test_a_suggested_link_still_needs_its_click_even_when_every_value_is_proved() -> None:
    result = _run(_invoice(), link_state=LinkState.SUGGESTED)
    assert _proved(result) >= _EVERYTHING
    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.LINK_INFERRED in result.reason_codes


def test_a_disagreement_with_the_ocr_on_a_proved_value_is_recorded_not_blocking() -> None:
    result = _run(_invoice(header_grand_total="disagree"))
    assert "grand_total" in _proved(result)
    assert _check(result).evidence["ocr_disagreed"] == ["grand_total"]
    assert result.status is CaseStatus.MATCHED


def test_the_proved_values_make_the_proof_by_match_lift_without_any_ocr_agreement() -> None:
    config = _ON.model_copy(update={"proof_by_match": "on"})
    result = _run(_invoice(), config=config, link_state=LinkState.CONFIRMED)
    assert result.status is CaseStatus.MATCHED


def test_round_off_within_a_rupee_is_proved() -> None:
    invoice = _invoice(lambda d: _misread_totals(d, total="566399.60", round_off=Decimal("-0.40")))
    result = _run(invoice)
    assert {"round_off", "grand_total"} <= _proved(result)
    assert result.status is CaseStatus.MATCHED


def test_a_round_off_over_a_rupee_is_not_proved() -> None:
    invoice = _invoice(lambda d: _misread_totals(d, total="566405", round_off=Decimal("5")))
    result = _run(invoice)
    assert "round_off" not in _proved(result) and "grand_total" not in _proved(result)
    assert result.status not in _MATCHED


# --- hard zeros: line values ----------------------------------------------------------------


def test_a_misread_quantity_is_not_proved_and_not_matched() -> None:
    result = _run(_invoice(lambda d: _line(d, quantity=Decimal("9"))))
    assert "line 1 amount" not in _proved(result) and "taxable_total" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_quantity_and_amount_misread_together_close_the_line_but_not_the_totals() -> None:
    result = _run(_invoice(lambda d: _line(d, quantity=Decimal("8"), amount=Decimal("384000"))))
    assert "taxable_total" not in _proved(result) and "grand_total" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_quantity_misread_low_against_the_true_amount_is_not_proved() -> None:
    # 1 read for 10 (10 ordered and received); the printed amount is the true 10 x 48000.
    result = _run(_invoice(lambda d: _line(d, quantity=Decimal("1"))))
    assert not {"line 1 quantity", "line 1 rate", "line 1 amount"} & _proved(result)
    assert result.status not in _MATCHED
    assert ReasonCode.AI_VALUE_UNVERIFIED in result.reason_codes
    assert "line 1 quantity" in _check(result).evidence["fields"]


def test_a_quantity_without_a_printed_amount_is_not_proved() -> None:
    result = _run(_invoice(lambda d: _line(d, amount=None)))
    assert "line 1 quantity" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_quantity_tied_to_the_amount_and_po_rate_is_proved() -> None:
    # A partial billing whose quantity and amount are both consistent with the PO.
    def eight(document: Document) -> Document:
        document = _line(document, quantity=Decimal("8"), amount=Decimal("384000"))
        return _misread_totals(document, taxable="384000", igst="69120", total="453120")

    result = _run(_invoice(eight))
    assert {"line 1 quantity", "line 1 amount", "grand_total"} <= _proved(result)
    assert result.status is CaseStatus.MATCHED


def test_partial_delivery_quantity_above_what_was_received_is_not_proved() -> None:
    result = _run(_invoice(), grn=_grn_doc(accepted=6))
    assert not {"line 1 quantity", "line 1 amount", "taxable_total"} & _proved(result)
    assert result.status not in _MATCHED


def test_a_rate_that_is_not_the_po_rate_is_not_proved() -> None:
    def cheaper(document: Document) -> Document:
        document = _line(document, rate=Decimal("47000"), amount=Decimal("470000"))
        return _misread_totals(document, taxable="470000", igst="84600", total="554600")

    result = _run(_invoice(cheaper))
    assert not {"line 1 rate", "line 1 amount", "taxable_total", "grand_total"} & _proved(result)
    assert result.status not in _MATCHED


def test_a_line_with_a_discount_keeps_its_amount_unproved() -> None:
    # 10% off 480000 closes through KI-025's percent proof, but this PO line prints no percent.
    def discounted(document: Document) -> Document:
        document = _line(document, discount=Decimal("10"), amount=Decimal("432000"))
        return _misread_totals(document, taxable="432000", igst="77760", total="509760")

    result = _run(_invoice(discounted))
    assert not {"line 1 amount", "taxable_total", "grand_total"} & _proved(result)
    assert result.status not in _MATCHED


def test_an_item_the_po_does_not_list_proves_nothing_on_its_line() -> None:
    def other_item(document: Document) -> Document:
        document = _line(
            document,
            description="Gadget model Z",
            quantity=Decimal("9"),
            rate=Decimal("50000"),
            amount=Decimal("450000"),
        )
        return _misread_totals(document, taxable="450000", igst="81000", total="531000")

    result = _run(_invoice(other_item))
    assert not {"line 1 quantity", "line 1 rate", "line 1 amount"} & _proved(result)
    assert result.status not in _MATCHED


# --- hard zeros: totals, taxes ----------------------------------------------------------------


def test_a_taxable_total_that_the_lines_do_not_close_is_not_proved() -> None:
    result = _run(
        _invoice(lambda d: _misread_totals(d, taxable="479000", igst="86220", total="565220"))
    )
    assert not {"taxable_total", "igst", "grand_total"} & _proved(result)
    assert result.status not in _MATCHED


def test_a_tax_that_is_no_slab_of_the_taxable_value_is_not_proved() -> None:
    # The sum closes (480000 + 80000 = 560000) but 80000 is no GST slab of 480000.
    result = _run(_invoice(lambda d: _misread_totals(d, igst="80000", total="560000")))
    assert not {"igst", "grand_total"} & _proved(result)
    assert result.status not in _MATCHED


def test_split_tax_on_an_inter_state_invoice_is_not_proved() -> None:
    result = _run(
        _invoice(lambda d: _misread_totals(d, igst="0", cgst="43200", sgst="43200")),
    )
    assert not {"cgst", "sgst", "igst"} & _proved(result)
    assert result.status not in _MATCHED


def test_a_grand_total_that_does_not_close_is_not_proved() -> None:
    result = _run(_invoice(lambda d: _misread_totals(d, total="576400")))
    assert "grand_total" not in _proved(result)
    assert result.status not in _MATCHED


def test_taxes_are_not_proved_without_the_workspace_buyer_state() -> None:
    config = ReconciliationConfig(ai_proof_without_ocr="on", descriptive_ai_values="on")
    result = _run(_invoice(), config=config)
    assert not {"igst", "grand_total"} & _proved(result)
    assert result.status not in _MATCHED


# --- hard zeros: supplier GSTIN ------------------------------------------------------------------


def test_a_valid_gstin_of_another_vendor_is_not_proved() -> None:
    invoice = _invoice(lambda d: _header(d, vendor_gstin=_OTHER_GSTIN))
    result = _run(invoice)
    assert "vendor_gstin" not in _proved(result)
    assert result.status not in _MATCHED


def test_an_invalid_gstin_checksum_is_not_proved() -> None:
    invoice = _invoice(lambda d: _header(d, vendor_gstin="27ZZZFZ0011Z1ZW"))
    result = _run(invoice)
    assert "vendor_gstin" not in _proved(result)
    assert result.status not in _MATCHED


# --- hard zeros: the PO and GRN themselves (T1) ---------------------------------------------------


def _with_review(document: Document, *names: str) -> Document:
    header = document.header.model_copy(
        update={"extras": {**document.header.extras, "review_fields": list(names)}}
    )
    return document.model_copy(update={"header": header})


def test_a_po_with_an_untrusted_proof_field_blocks_every_proof() -> None:
    result = _run(_invoice(), po=_with_review(_po_doc(), "doc_date"))
    assert _proved(result) == set()
    assert result.status not in _MATCHED


def test_a_po_line_without_a_unit_of_measure_does_not_block_the_proof() -> None:
    # D-025: a unit the PO never had is nothing to trust; quantity and rate still are.
    with_unit = _run(_invoice(), po=_po_doc())
    without_unit = _run(_invoice(), po=_po())
    assert _proved(without_unit) == _proved(with_unit)
    assert _proved(without_unit) >= _EVERYTHING
    assert without_unit.status == with_unit.status


def test_a_po_unit_only_the_ai_read_blocks_every_proof() -> None:
    po = _po_doc()
    line = po.lines[0]
    po = po.model_copy(update={"lines": (line.model_copy(update={"uom": _read_by_ai(line.uom)}),)})
    result = _run(_invoice(), po=po)
    assert _proved(result) == set()
    assert result.status not in _MATCHED


def test_a_grn_with_an_untrusted_quantity_blocks_every_proof() -> None:
    grn = _grn_doc()
    line = grn.lines[0].model_copy(
        update={"accepted_qty": _read_by_ai(grn.lines[0].accepted_qty)}  # type: ignore[arg-type]
    )
    result = _run(_invoice(), grn=grn.model_copy(update={"lines": (line,)}))
    assert _proved(result) == set()
    assert result.status not in _MATCHED


def test_a_po_flagged_only_on_cgst_does_not_block() -> None:
    # As the 4 live Tally POs: a cgst review mark makes the PO "need verification".
    po = _with_review(_po_doc(), "cgst").model_copy(
        update={"needs_verification": True, "reason_codes": (ReasonCode.LOW_CONFIDENCE_DATA,)}
    )
    result = _run(_invoice(), po=po)
    assert _proved(result) >= _EVERYTHING
    assert result.status is CaseStatus.MATCHED
    # D-013 leg 6 reads the same trust rules when the policy is on.
    both = _ON.model_copy(update={"proof_by_match": "on"})
    assert _run(_invoice(), config=both, po=po, link_state=LinkState.CONFIRMED).status is (
        CaseStatus.MATCHED
    )


def test_a_closed_po_proves_nothing() -> None:
    po = _po_doc()
    status = po.header.status
    assert status is not None
    closed = po.header.model_copy(
        update={"status": status.model_copy(update={"value": POStatus.CLOSED})}
    )
    result = _run(_invoice(), po=po.model_copy(update={"header": closed}))
    assert _proved(result) == set()
    assert result.status not in _MATCHED


def test_an_unconfirmed_page_split_proves_nothing() -> None:
    def split(document: Document) -> Document:
        header = document.header.model_copy(
            update={"extras": {**document.header.extras, "page_split": {"state": "proposed"}}}
        )
        return document.model_copy(update={"header": header})

    result = _run(_invoice(split))
    assert _proved(result) == set()
    assert result.status not in _MATCHED


# --- the printed PO number (po_refs) ------------------------------------------------------------


def _marked(document: Document, *, field_box: tuple[int, int, int, int]) -> Document:
    """A handwritten note naming the PO, and the po_refs reading placed at ``field_box``
    (x0, y0, x1, y1 on the 0-1000 page scale)."""

    note = {
        "kind": "handwritten",
        "text": "PO-100",
        "looks_like": "po_number",
        "page": 1,
        "box": [100, 100, 150, 300],  # ymin, xmin, ymax, xmax
    }
    refs = document.header.po_refs
    assert refs is not None
    x0, y0, x1, y1 = field_box
    placed = refs.model_copy(
        update={
            "evidence": FieldEvidence(
                page=1, bbox=(Decimal(x0), Decimal(y0), Decimal(x1), Decimal(y1))
            )
        }
    )
    header = document.header.model_copy(
        update={
            "po_refs": placed,
            "extras": {**document.header.extras, "vision": {"annotations": [note]}},
        }
    )
    return document.model_copy(update={"header": header})


def test_a_po_number_printed_elsewhere_is_proved_even_when_it_is_also_written_by_hand() -> None:
    invoice = _marked(_invoice(), field_box=(500, 500, 700, 540))
    result = _run(invoice)
    assert "po_refs" in _proved(result)
    assert result.status is CaseStatus.MATCHED


def test_a_po_number_read_from_the_handwritten_mark_is_not_proved() -> None:
    invoice = _marked(_invoice(), field_box=(100, 100, 300, 150))
    result = _run(invoice)
    assert "po_refs" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_po_number_without_a_place_that_a_handwritten_mark_spells_is_not_proved() -> None:
    invoice = _marked(_invoice(), field_box=(500, 500, 700, 540))
    refs = invoice.header.po_refs
    assert refs is not None
    header = invoice.header.model_copy(
        update={"po_refs": refs.model_copy(update={"evidence": FieldEvidence()})}
    )
    result = _run(invoice.model_copy(update={"header": header}))
    assert "po_refs" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_po_number_naming_another_po_is_not_proved() -> None:
    result = _run(_invoice(lambda d: _header(d, po_refs=("PO-999",))))
    assert "po_refs" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_po_number_naming_two_pos_when_the_lines_align_to_one_is_not_proved() -> None:
    result = _run(_invoice(lambda d: _header(d, po_refs=("PO-100", "PO-999"))))
    assert "po_refs" not in _proved(result)


# --- invoice number and date (A2) -------------------------------------------------------------


def test_an_invoice_number_the_ocr_kept_is_not_proved() -> None:
    result = _run(_invoice(header_doc_no="ocr_kept"))
    assert "doc_no" not in _proved(result)
    assert result.status not in _MATCHED


def test_an_invoice_number_with_a_lookalike_character_is_not_proved() -> None:
    result = _run(_invoice(lambda d: _header(d, doc_no="INV-22O1")))
    assert "doc_no" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_duplicate_invoice_number_is_not_proved_on_either_invoice() -> None:
    twin = _invoice()
    result = _run(_invoice(), extra_invoices=(twin,))
    assert "doc_no" not in _proved(result)
    assert result.status not in _MATCHED


def test_an_invoice_number_written_by_hand_is_not_proved() -> None:
    def handwritten(document: Document) -> Document:
        number = document.header.doc_no
        assert number is not None
        note = {
            "kind": "handwritten",
            "text": "INV-2201",
            "looks_like": "invoice_number",
            "page": 1,
            "box": [10, 10, 60, 200],
        }
        placed = number.model_copy(
            update={
                "evidence": FieldEvidence(
                    page=1, bbox=(Decimal(10), Decimal(10), Decimal(200), Decimal(60))
                )
            }
        )
        header = document.header.model_copy(
            update={
                "doc_no": placed,
                "extras": {**document.header.extras, "vision": {"annotations": [note]}},
            }
        )
        return document.model_copy(update={"header": header})

    result = _run(_invoice(handwritten))
    assert "doc_no" not in _proved(result)
    assert result.status not in _MATCHED


def test_an_invoice_date_after_the_run_date_is_not_proved() -> None:
    result = _run(_invoice(), run_date=date(2026, 1, 20))
    assert "doc_date" not in _proved(result)
    assert result.status not in _MATCHED


def test_an_invoice_date_before_the_po_is_not_proved() -> None:
    result = _run(_invoice(lambda d: _header(d, doc_date=date(2026, 1, 10))))
    assert "doc_date" not in _proved(result)
    assert result.status not in _MATCHED


def test_a_date_the_ocr_kept_is_not_proved() -> None:
    result = _run(_invoice(header_doc_date="ocr_kept"))
    assert "doc_date" not in _proved(result)


# --- A3.4: a value the OCR kept no longer stands in for a second reading --------------------------


def test_an_ocr_kept_value_does_not_confirm_a_reading_when_the_policy_is_on() -> None:
    ocr_total = _read_by_ai(_invoice().header.grand_total).model_copy(  # type: ignore[arg-type]
        update={"origin": FieldOrigin.OCR, "source": FieldSource.RULE, "confidence": Decimal("0.9")}
    )
    cross = {"grand_total": "ocr_kept"}
    gate = Decimal("0.7")
    # Off (no proved mapping): the OCR confidence alone confirms it, as before.
    assert recon_engine._reading_confirmed("grand_total", ocr_total, cross, gate)
    # On: not confirmed by the OCR confidence alone, unless proved or checked by a person.
    assert not recon_engine._reading_confirmed("grand_total", ocr_total, cross, gate, {})
    assert recon_engine._reading_confirmed(
        "grand_total", ocr_total, cross, gate, {"grand_total": "proved"}
    )


def test_an_ocr_kept_invoice_number_keeps_the_click_that_the_proof_by_match_lifted() -> None:
    def ocr_number(document: Document) -> Document:
        number = document.header.doc_no
        assert number is not None
        kept = number.model_copy(
            update={
                "origin": FieldOrigin.OCR,
                "source": FieldSource.RULE,
                "confidence": Decimal("0.9"),
            }
        )
        return document.model_copy(
            update={"header": document.header.model_copy(update={"doc_no": kept})}
        )

    # The OCR agrees with every AI value but the number, which only the OCR read (kept).
    invoice = ocr_number(_invoice(default="agree", header_doc_no="ocr_kept"))
    on = _ON.model_copy(update={"proof_by_match": "on"})
    off = _OFF.model_copy(update={"proof_by_match": "on"})
    assert _run(invoice, config=off, link_state=LinkState.SUGGESTED).status in _MATCHED
    result = _run(invoice, config=on, link_state=LinkState.SUGGESTED)
    assert result.status not in _MATCHED
    assert any(
        "doc_no" in gap for check in result.checks for gap in check.evidence.get("proof_gaps", [])
    )


# --- a line at a percent discount (KI-025 percent proof, both sides) -----------------------------


def _discount_po(percent: str | None = "10", amount: str = "432000") -> Document:
    document = _po_doc()
    if percent is None:
        return _line(document, amount=Decimal(amount))
    return _line(document, discount=Decimal(percent), amount=Decimal(amount))


def _discounted_invoice(
    percent: str = "10", amount: str = "432000", *, rate: str = "48000", quantity: str = "10"
) -> Document:
    taxable = Decimal(amount)
    igst = taxable * Decimal("0.18")

    def change(document: Document) -> Document:
        document = _line(
            document,
            quantity=Decimal(quantity),
            rate=Decimal(rate),
            discount=Decimal(percent),
            amount=taxable,
        )
        return _misread_totals(
            document, taxable=str(taxable), igst=str(igst), total=str(taxable + igst)
        )

    return _invoice(change)


_LINE_VALUES = {"line 1 quantity", "line 1 rate", "line 1 amount", "line 1 discount"}


def test_equal_percents_on_the_invoice_and_the_po_prove_the_discounted_line() -> None:
    result = _run(_discounted_invoice(), po=_discount_po())
    assert _proved(result) >= _LINE_VALUES
    assert {"taxable_total", "grand_total"} <= _proved(result)
    assert result.status in _MATCHED, [(c.check_id, c.result.value) for c in result.checks]


def test_the_same_discounted_line_stays_unproved_with_the_policy_off() -> None:
    result = _run(_discounted_invoice(), po=_discount_po(), config=_OFF)
    assert not _proved(result)
    assert result.status is CaseStatus.NEEDS_REVIEW


def test_a_percent_that_differs_from_the_po_s_is_not_proved() -> None:
    # Invoice 10%; the PO prints 12.5% and its own amount (420000) closes that percent.
    result = _run(_discounted_invoice(), po=_discount_po("12.5", "420000"))
    assert not _LINE_VALUES & _proved(result)
    assert result.status not in _MATCHED


def test_a_po_line_without_a_percent_does_not_prove_a_discounted_line() -> None:
    result = _run(_discounted_invoice(), po=_discount_po(None, "480000"))
    assert not _LINE_VALUES & _proved(result)
    assert result.status not in _MATCHED


def test_a_rupee_discount_is_not_proved() -> None:
    # 480000 - 48000 = 432000: the printed 48000 closes as rupees, not as a percent.
    result = _run(_discounted_invoice("48000"), po=_discount_po("48000"))
    assert not _LINE_VALUES & _proved(result)
    assert result.status not in _MATCHED


def test_a_rate_that_differs_from_the_po_rate_is_not_proved_on_a_discounted_line() -> None:
    # 10 x 47000 less 10% = 423000, a percent line on its own, but not the PO's rate.
    result = _run(_discounted_invoice(rate="47000", amount="423000"), po=_discount_po())
    assert not _LINE_VALUES & _proved(result)
    assert result.status not in _MATCHED


def test_a_po_line_that_does_not_close_the_same_percent_is_not_proved() -> None:
    # The invoice line closes its own percent (10% of 480000 = 432000) but the PO prints
    # 431990 with 10%: the PO line proves no percent at all.
    result = _run(_discounted_invoice(), po=_discount_po("10", "431990"))
    assert not _LINE_VALUES & _proved(result)
    assert result.status not in _MATCHED


def test_the_scaled_po_amount_must_tie_to_the_invoice_amount() -> None:
    # Direct: equal percents and rates, amount 2 above the PO's printed amount x quantity ratio.
    from reconbench_core.recon.engine import _percent_discount_tie

    invoice = _discounted_invoice()
    po = _discount_po()
    line, po_line = invoice.lines[0], po.lines[0]
    ten, rate = Decimal("10"), Decimal("48000")
    assert _percent_discount_tie(line, po_line, ten, Decimal("432000"), rate, rate)
    assert not _percent_discount_tie(line, po_line, ten, Decimal("432002"), rate, rate)
    assert not _percent_discount_tie(line, po_line, ten, Decimal("432000"), Decimal("47999"), rate)
    assert _percent_discount_tie(line, po_line, ten, Decimal("432000.90"), rate, rate)
