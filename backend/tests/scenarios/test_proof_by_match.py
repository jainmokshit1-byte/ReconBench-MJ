"""Verify-by-match (D-013): an invoice read by AI may match without a person's check of
each value only when its PO, its GRN and its own arithmetic prove the reading.

Hard zeros: every test below that breaks one leg of the proof must leave the case out of
Matched. The rule is off by default; with it off nothing changes. Synthetic documents.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from reconbench_core.extraction.merge import CROSS_CHECK_KEY
from reconbench_core.recon import ReconciliationConfig, ReconciliationSnapshot, evaluate
from reconbench_core.recon import engine as recon_engine
from reconbench_core.recon.types import ReconciliationLink
from reconbench_core.schema import (
    CaseResult,
    CaseStatus,
    DocType,
    Document,
    FieldOrigin,
    FieldSource,
    FieldValue,
    FieldVerification,
    LinkLevel,
    LinkMethod,
    LinkState,
    ReasonCode,
)
from tests.unit import test_phase4_reconciliation as recon_case

_MATCHED = {CaseStatus.MATCHED, CaseStatus.MATCHED_FLAGS}
_GSTIN = "27ZZZFZ0011Z1ZS"
_OTHER_GSTIN = "29ZZZCZ0010Z1ZV"
_ON = ReconciliationConfig(proof_by_match="on")
_LIFTED = {
    ReasonCode.AI_VALUE_UNVERIFIED,
    ReasonCode.LOW_CONFIDENCE_DATA,
    ReasonCode.LINK_INFERRED,
}
Change = Callable[[Document], Document]


def _field(value: object, like: FieldValue[Any]) -> FieldValue[Any]:
    return like.model_copy(update={"value": value})


def _header(document: Document, **values: object) -> Document:
    like = document.header.doc_no
    header = document.header.model_copy(
        update={
            name: value if isinstance(value, FieldValue) or value is None else _field(value, like)
            for name, value in values.items()
        }
    )
    return document.model_copy(update={"header": header})


def _line(document: Document, **values: object) -> Document:
    [line] = document.lines
    changed = line.model_copy(
        update={
            name: None if value is None else _field(value, getattr(line, name) or line.quantity)
            for name, value in values.items()
        }
    )
    return document.model_copy(update={"lines": (changed,)})


def _each_value(
    document: Document, change: Callable[[FieldValue[Any]], FieldValue[Any]]
) -> Document:
    header = document.header.model_copy(
        update={
            name: change(value)
            for name in type(document.header).model_fields
            if isinstance(value := getattr(document.header, name), FieldValue)
        }
    )
    lines = tuple(
        line.model_copy(
            update={
                name: change(value)
                for name in type(line).model_fields
                if isinstance(value := getattr(line, name), FieldValue)
            }
        )
        for line in document.lines
    )
    return document.model_copy(update={"header": header, "lines": lines})


def _read_by_ai(value: FieldValue[Any]) -> FieldValue[Any]:
    # As the merge leaves an AI value: capped under the gate, no verification.
    return value.model_copy(
        update={
            "origin": FieldOrigin.AI,
            "source": FieldSource.AI,
            "confidence": Decimal("0.69"),
            "verification": FieldVerification.NONE,
        }
    )


def _cross(document: Document, **outcomes: str) -> Document:
    """Record how the OCR reading compared: ``agree`` for every value unless named."""

    names = [
        f"header:{name}"
        for name in type(document.header).model_fields
        if isinstance(getattr(document.header, name), FieldValue)
    ]
    names.extend(
        f"line:{line.line_no}:{name}"
        for line in document.lines
        for name in type(line).model_fields
        if isinstance(getattr(line, name), FieldValue)
    )
    checks = [
        {"field": name, "outcome": outcomes.get(name.replace(":", "_"), "agree")} for name in names
    ]
    extras = {**document.header.extras, CROSS_CHECK_KEY: checks}
    return document.model_copy(
        update={"header": document.header.model_copy(update={"extras": extras})}
    )


def _ai_invoice(change: Change | None = None, **outcomes: str) -> Document:
    """A scanned invoice read by AI whose every value the OCR reading agrees with."""

    document = recon_case._document(recon_case._invoice_xml("INV-2201", 10), DocType.INVOICE)
    document = _header(document, vendor_gstin=_GSTIN, po_refs=("PO-100",))
    if change is not None:
        document = change(document)
    return _cross(_each_value(document, _read_by_ai), **outcomes)


def _po(change: Change | None = None) -> Document:
    document = recon_case._document(
        recon_case._po_xml().replace("20260101", "20260115"), DocType.PO
    )
    document = _header(document, vendor_gstin=_GSTIN)
    return change(document) if change is not None else document


def _downgraded_link(
    number: int, source: Any, target: Any, **changes: object
) -> ReconciliationLink:
    """The printed-reference link as mapping leaves it while AI values are unverified."""

    values: dict[str, object] = {
        "link_id": recon_case._id(number),
        "from_document_id": source,
        "to_document_id": target,
        "method": LinkMethod.LABELED,
        "state": LinkState.SUGGESTED,
        "confidence": Decimal("0.99"),
        "level": LinkLevel.HEADER,
        **changes,
    }
    return ReconciliationLink(**values)  # type: ignore[arg-type]


def _case(
    invoice: Document,
    *,
    config: ReconciliationConfig = _ON,
    po: Document | None = None,
    grn_accepted: int | None = 10,
    link: dict[str, object] | None = None,
    extra_invoices: tuple[Document, ...] = (),
    rejected: bool = False,
) -> CaseResult:
    po_record = recon_case._record(1, po or _po(), DocType.PO)
    record = recon_case._record(3, invoice, DocType.INVOICE)
    documents = [po_record, record]
    links = [_downgraded_link(11, record.document_id, po_record.document_id, **(link or {}))]
    if grn_accepted is not None:
        grn_doc = recon_case._document(
            recon_case._grn_xml(grn_accepted, accepted=grn_accepted), DocType.GRN
        )
        grn = recon_case._record(2, grn_doc, DocType.GRN)
        documents.append(grn)
        links.append(recon_case._link(10, grn.document_id, po_record.document_id))
    for offset, other in enumerate(extra_invoices):
        other_record = recon_case._record(20 + offset, other, DocType.INVOICE)
        documents.append(other_record)
        links.append(recon_case._link(30 + offset, other_record.document_id, po_record.document_id))
    snapshot = ReconciliationSnapshot(
        documents=tuple(documents),
        links=tuple(links),
        rejected_invoice_ids=frozenset({record.document_id}) if rejected else frozenset(),
    )
    results = evaluate(snapshot, config, date(2026, 2, 2))
    [result] = [item for item in results if item.invoice_id == record.document_id]
    return result


def _gaps(result: CaseResult) -> list[str]:
    return [gap for check in result.checks for gap in check.evidence.get("proof_gaps", [])]


def _proved(result: CaseResult) -> bool:
    return any(check.check_id == "s1.proved_by_match" for check in result.checks)


def _assert_not_proved(result: CaseResult, gap: str | None = None) -> None:
    assert result.status not in _MATCHED, result.status
    assert not _proved(result)
    if gap is not None:
        assert any(gap in item for item in _gaps(result)), _gaps(result)


# --- the rule is off by default, and off changes nothing ---------------------------


def test_off_by_default_an_ai_invoice_still_needs_a_person() -> None:
    assert ReconciliationConfig().proof_by_match == "off"
    result = _case(_ai_invoice(), config=ReconciliationConfig())
    assert result.status is CaseStatus.NEEDS_REVIEW
    assert ReasonCode.AI_VALUE_UNVERIFIED in result.reason_codes
    assert not _proved(result) and not _gaps(result)


def test_on_changes_nothing_for_an_invoice_with_nothing_to_lift() -> None:
    # Read by rules, verified link: Matched either way, and no proof check is added.
    rules_read = _header(
        recon_case._document(recon_case._invoice_xml("INV-2201", 10), DocType.INVOICE),
        vendor_gstin=_GSTIN,
        po_refs=("PO-100",),
    )
    auto = {"state": LinkState.AUTO}
    off = _case(rules_read, config=ReconciliationConfig(), link=auto)
    on = _case(rules_read, link=auto)
    assert off.status is CaseStatus.MATCHED
    assert on.model_dump(exclude={"rules_hash", "lines"}) == off.model_dump(
        exclude={"rules_hash", "lines"}
    )
    assert [line.model_dump(exclude={"rules_hash"}) for line in on.lines] == [
        line.model_dump(exclude={"rules_hash"}) for line in off.lines
    ]


def test_the_engine_reads_the_key_the_merge_writes() -> None:
    assert recon_engine._CROSS_CHECK_KEY == CROSS_CHECK_KEY


# --- the proof holds -----------------------------------------------------------------


def test_an_ai_invoice_proved_by_po_grn_and_arithmetic_matches_without_a_person() -> None:
    result = _case(_ai_invoice())

    assert result.status is CaseStatus.MATCHED
    assert all(line.status is CaseStatus.MATCHED for line in result.lines)
    assert not _LIFTED & set(result.reason_codes)
    # The audit record: what was lifted and which values no person checked (names only).
    [proof] = [check for check in result.checks if check.check_id == "s1.proved_by_match"]
    assert set(proof.evidence["lifted_checks"]) == {
        "s1.ai_values_verified",
        "s1.extraction_gate",
        "s2.link_confidence",
    }
    assert "grand_total" in proof.evidence["ai_values"]
    assert "line 1 quantity" in proof.evidence["ai_values"]


def test_a_value_a_person_verified_stands_in_for_a_second_reading() -> None:
    def verified_number(document: Document) -> Document:
        number = document.header.doc_no
        assert number is not None
        return _header(
            document, doc_no=number.model_copy(update={"verification": FieldVerification.USER})
        )

    # The OCR read no invoice number, but a person verified the AI's.
    invoice = verified_number(_ai_invoice(header_doc_no="ai_only"))
    assert _case(invoice).status is CaseStatus.MATCHED


def test_a_link_a_person_confirmed_needs_no_printed_reference() -> None:
    # The handwritten-number case after its one Confirm click (D-005).
    invoice = _ai_invoice(lambda document: _header(document, po_refs=None))
    confirmed = {"state": LinkState.CONFIRMED, "confidence": Decimal("0.60")}
    assert _case(invoice, link=confirmed).status is CaseStatus.MATCHED


# --- hard zeros: one broken leg, no match ---------------------------------------------


def test_a_misread_quantity_does_not_match() -> None:
    _assert_not_proved(_case(_ai_invoice(lambda document: _line(document, quantity=Decimal("9")))))


def test_a_quantity_and_amount_misread_together_do_not_match() -> None:
    # 8 x 48000 = 384000 closes the line, but not the invoice's printed totals.
    invoice = _ai_invoice(
        lambda document: _line(document, quantity=Decimal("8"), amount=Decimal("384000"))
    )
    _assert_not_proved(_case(invoice))


def test_a_rate_that_is_not_the_po_rate_does_not_match() -> None:
    # Every sum on the invoice closes at the lower rate; only the PO says it is wrong.
    def cheaper(document: Document) -> Document:
        document = _line(document, rate=Decimal("47000"), amount=Decimal("470000"))
        return _header(
            document,
            taxable_total=Decimal("470000"),
            igst=Decimal("84600"),
            grand_total=Decimal("554600"),
        )

    _assert_not_proved(_case(_ai_invoice(cheaper)), "amount is not quantity x PO rate")


def test_a_higher_rate_does_not_match() -> None:
    def dearer(document: Document) -> Document:
        document = _line(document, rate=Decimal("49000"), amount=Decimal("490000"))
        return _header(
            document,
            taxable_total=Decimal("490000"),
            igst=Decimal("88200"),
            grand_total=Decimal("578200"),
        )

    _assert_not_proved(_case(_ai_invoice(dearer)))


def test_a_grand_total_that_does_not_close_does_not_match() -> None:
    invoice = _ai_invoice(lambda document: _header(document, grand_total=Decimal("566900")))
    _assert_not_proved(_case(invoice))


@pytest.mark.parametrize("outcome", ["disagree", "ai_only"])
@pytest.mark.parametrize(
    "anchor", ["header_doc_no", "header_doc_date", "header_vendor_gstin", "header_grand_total"]
)
def test_an_anchor_only_the_ai_read_does_not_match(anchor: str, outcome: str) -> None:
    result = _case(_ai_invoice(**{anchor: outcome}))
    _assert_not_proved(result, "rests on one unchecked reading")


@pytest.mark.parametrize(
    "value", ["header_taxable_total", "header_igst", "line_1_quantity", "line_1_amount"]
)
def test_a_payment_value_the_readers_disagree_on_does_not_match(value: str) -> None:
    _assert_not_proved(_case(_ai_invoice(**{value: "disagree"})), "the readers disagree on")


def test_an_invalid_supplier_gstin_does_not_match() -> None:
    invoice = _ai_invoice(lambda document: _header(document, vendor_gstin="27ZZZFZ0011Z1ZX"))
    _assert_not_proved(_case(invoice))


def test_a_missing_supplier_gstin_does_not_match() -> None:
    invoice = _ai_invoice(lambda document: _header(document, vendor_gstin=None))
    _assert_not_proved(_case(invoice), "supplier GSTIN is missing or invalid")


def test_a_po_of_another_supplier_gstin_does_not_match() -> None:
    other_po = _po(lambda document: _header(document, vendor_gstin=_OTHER_GSTIN))
    _assert_not_proved(_case(_ai_invoice(), po=other_po))


def test_a_handwritten_only_reference_keeps_its_confirm_click() -> None:
    # No printed PO number; the link is the handwritten suggestion (D-005).
    invoice = _ai_invoice(lambda document: _header(document, po_refs=None))
    handwritten = {"confidence": Decimal("0.60")}
    _assert_not_proved(_case(invoice, link=handwritten), "link needs a person")


def test_a_lower_auto_link_threshold_does_not_let_a_handwritten_link_through() -> None:
    invoice = _ai_invoice(lambda document: _header(document, po_refs=None))
    lenient = ReconciliationConfig(proof_by_match="on", link_auto_accept=Decimal("0.50"))
    result = _case(invoice, config=lenient, link={"confidence": Decimal("0.60")})
    _assert_not_proved(result, "not a printed reference both readers read")


def test_a_printed_reference_to_another_po_does_not_match() -> None:
    invoice = _ai_invoice(lambda document: _header(document, po_refs=("PO-999",)))
    _assert_not_proved(_case(invoice), "not a printed reference both readers read")


def test_a_po_reference_only_the_ai_read_does_not_match() -> None:
    result = _case(_ai_invoice(header_po_refs="ai_only"))
    _assert_not_proved(result, "not a printed reference both readers read")


def test_a_content_only_link_never_matches_by_proof() -> None:
    result = _case(_ai_invoice(), link={"method": LinkMethod.CONTENT})
    _assert_not_proved(result, "link needs a person")


def test_lines_the_ai_left_out_do_not_match() -> None:
    def missing(document: Document) -> Document:
        return document.model_copy(
            update={"reason_codes": (*document.reason_codes, ReasonCode.AI_LINES_MISSING)}
        )

    _assert_not_proved(_case(_ai_invoice(missing)), "open check s1.ai_lines_read")


def test_an_unreadable_scan_does_not_match() -> None:
    def unreadable(document: Document) -> Document:
        return document.model_copy(
            update={"reason_codes": (*document.reason_codes, ReasonCode.NO_TEXT_LAYER)}
        )

    _assert_not_proved(_case(_ai_invoice(unreadable)))


def test_a_duplicate_invoice_does_not_match() -> None:
    earlier = _header(
        recon_case._document(recon_case._invoice_xml("INV-2201", 10), DocType.INVOICE),
        vendor_gstin=_GSTIN,
        doc_date=date(2026, 1, 20),
    )
    result = _case(_ai_invoice(), extra_invoices=(earlier,))
    assert result.status not in _MATCHED and not _proved(result)


def test_goods_not_fully_received_do_not_match() -> None:
    _assert_not_proved(_case(_ai_invoice(), grn_accepted=5))


def test_no_grn_does_not_match() -> None:
    _assert_not_proved(_case(_ai_invoice(), grn_accepted=None))


def test_billing_more_than_ordered_does_not_match() -> None:
    def twelve(document: Document) -> Document:
        document = _line(document, quantity=Decimal("12"), amount=Decimal("576000"))
        return _header(
            document,
            taxable_total=Decimal("576000"),
            igst=Decimal("103680"),
            grand_total=Decimal("679680"),
        )

    _assert_not_proved(_case(_ai_invoice(twelve)))


def test_a_po_that_itself_needs_a_check_proves_nothing() -> None:
    scanned_po = _each_value(_po(), _read_by_ai)
    _assert_not_proved(_case(_ai_invoice(), po=scanned_po), "PO or GRN itself needs a check")


def test_a_po_still_waiting_for_verification_proves_nothing() -> None:
    # Read by OCR below the gate, not by AI: it is not independent evidence either.
    unverified_po = _po().model_copy(update={"needs_verification": True})
    result = _case(_ai_invoice(), po=unverified_po)
    _assert_not_proved(result, "PO or GRN itself needs a check")


def test_a_line_without_a_quantity_does_not_match() -> None:
    invoice = _ai_invoice(lambda document: _line(document, quantity=None, rate=None))
    _assert_not_proved(_case(invoice))


def test_an_invoice_a_person_rejected_does_not_match() -> None:
    result = _case(_ai_invoice(), rejected=True)
    assert result.status not in _MATCHED


# --- second reading: the OCR missed a value, then read the same text in its area ------


def _second(document: Document, field: str, outcome: str) -> Document:
    """Record the outcome of the OCR re-read of one value's printed area."""

    entries = [
        {**item, "second_reading": outcome} if item["field"] == field else item
        for item in document.header.extras[CROSS_CHECK_KEY]
    ]
    extras = {**document.header.extras, CROSS_CHECK_KEY: entries}
    return document.model_copy(
        update={"header": document.header.model_copy(update={"extras": extras})}
    )


_ANCHORS = ["doc_no", "doc_date", "vendor_gstin", "grand_total", "po_refs"]


@pytest.mark.parametrize("anchor", _ANCHORS)
def test_an_anchor_the_second_reading_confirms_matches(anchor: str) -> None:
    invoice = _second(_ai_invoice(**{f"header_{anchor}": "ai_only"}), f"header:{anchor}", "agree")
    assert _case(invoice).status is CaseStatus.MATCHED


@pytest.mark.parametrize("outcome", ["disagree", "empty", "masked", "unavailable"])
@pytest.mark.parametrize("anchor", _ANCHORS)
def test_an_anchor_the_second_reading_does_not_confirm_does_not_match(
    anchor: str, outcome: str
) -> None:
    invoice = _second(_ai_invoice(**{f"header_{anchor}": "ai_only"}), f"header:{anchor}", outcome)
    _assert_not_proved(_case(invoice))


def test_a_second_reading_never_overrules_a_disagreement() -> None:
    # The first OCR reading differed from the AI's: a re-read cannot settle that.
    invoice = _second(_ai_invoice(header_grand_total="disagree"), "header:grand_total", "agree")
    _assert_not_proved(_case(invoice), "rests on one unchecked reading")


def _eway(document: Document, field: str, source: str) -> Document:
    """The e-way bill page printed the chosen reader's number (D-031)."""

    entries = [
        {**item, "second_reading": "agree", "second_reading_source": source}
        if item["field"] == field
        else item
        for item in document.header.extras[CROSS_CHECK_KEY]
    ]
    extras = {**document.header.extras, CROSS_CHECK_KEY: entries}
    return document.model_copy(
        update={"header": document.header.model_copy(update={"extras": extras})}
    )


def test_an_invoice_number_the_eway_page_settles_matches() -> None:
    invoice = _eway(_ai_invoice(header_doc_no="disagree"), "header:doc_no", "eway_page")
    assert _case(invoice).status is CaseStatus.MATCHED


def test_an_invoice_number_disagreement_without_the_eway_page_does_not_match() -> None:
    invoice = _eway(_ai_invoice(header_doc_no="disagree"), "header:doc_no", "crop")
    _assert_not_proved(_case(invoice))


def test_the_eway_page_settles_no_other_disagreed_value() -> None:
    invoice = _eway(_ai_invoice(header_grand_total="disagree"), "header:grand_total", "eway_page")
    _assert_not_proved(_case(invoice))


# --- arithmetic settles a number the two readers disagree on --------------------------


def _disagreed(document: Document, **ocr_numbers: str | None) -> Document:
    """The OCR read another number for each named value (``None``: its reading was not kept)."""

    by_field = {
        name.replace("header_", "header:").replace("line_1_", "line:1:"): number
        for name, number in ocr_numbers.items()
    }
    entries = [
        {**item, "outcome": "disagree", "ocr": by_field[item["field"]]}
        if item["field"] in by_field
        else item
        for item in document.header.extras[CROSS_CHECK_KEY]
    ]
    extras = {**document.header.extras, CROSS_CHECK_KEY: entries}
    return document.model_copy(
        update={"header": document.header.model_copy(update={"extras": extras})}
    )


def _settled(result: CaseResult) -> list[str]:
    [check] = [item for item in result.checks if item.check_id == "s1.proved_by_match"]
    return list(check.evidence["settled_by_arithmetic"])


@pytest.mark.parametrize(
    ("value", "ocr", "name"),
    [
        ("line_1_quantity", "70", "line 1 quantity"),
        ("line_1_rate", "43000", "line 1 rate"),
        ("line_1_amount", "430000", "line 1 amount"),
        ("header_grand_total", "568400", "grand_total"),
        ("header_igst", "88400", "igst"),
        ("header_taxable_total", "430000", "taxable_total"),
    ],
)
def test_a_disagreed_number_only_the_reading_closes_the_sum_with_matches(
    value: str, ocr: str, name: str
) -> None:
    # quantity x rate = amount, taxable + tax = grand total: the other numbers of the sum
    # were read the same by both readers, and the OCR's number does not close it.
    result = _case(_disagreed(_ai_invoice(), **{value: ocr}))
    assert result.status is CaseStatus.MATCHED
    assert _settled(result) == [name]


def test_nothing_is_settled_when_the_readers_agree() -> None:
    assert _settled(_case(_ai_invoice())) == []


def test_a_disagreement_whose_other_reading_was_not_kept_is_not_settled() -> None:
    result = _case(_disagreed(_ai_invoice(), line_1_quantity=None))
    _assert_not_proved(result, "the readers disagree on line 1 quantity")


def test_two_disagreed_numbers_in_one_sum_settle_nothing() -> None:
    result = _case(_disagreed(_ai_invoice(), line_1_quantity="70", line_1_rate="43000"))
    _assert_not_proved(result, "the readers disagree on line 1 quantity")
    result = _case(_disagreed(_ai_invoice(), header_grand_total="568400", header_igst="88400"))
    _assert_not_proved(result, "grand_total rests on one unchecked reading")


@pytest.mark.parametrize("other", ["line_1_rate", "line_1_amount"])
def test_a_sum_with_a_number_only_the_ai_read_settles_nothing(other: str) -> None:
    result = _case(_disagreed(_ai_invoice(**{other: "ai_only"}), line_1_quantity="70"))
    _assert_not_proved(result, "the readers disagree on line 1 quantity")


def test_a_grand_total_is_not_settled_by_a_taxable_total_only_the_ai_read() -> None:
    invoice = _disagreed(_ai_invoice(header_taxable_total="ai_only"), header_grand_total="568400")
    _assert_not_proved(_case(invoice), "grand_total rests on one unchecked reading")


def test_a_number_both_readings_close_the_sum_with_is_not_settled() -> None:
    # Paise apart: the sum cannot tell the two readings from each other.
    result = _case(_disagreed(_ai_invoice(), header_grand_total="566400.50"))
    _assert_not_proved(result, "grand_total rests on one unchecked reading")


def test_a_sum_that_does_not_close_as_read_settles_nothing() -> None:
    misread = _ai_invoice(lambda document: _line(document, quantity=Decimal("7")))
    result = _case(_disagreed(misread, line_1_quantity="10"))
    _assert_not_proved(result, "the readers disagree on line 1 quantity")


def test_a_line_with_a_discount_is_not_settled() -> None:
    discounted = _ai_invoice(lambda document: _line(document, discount=Decimal("100")))
    result = _case(_disagreed(discounted, line_1_quantity="70"))
    _assert_not_proved(result, "the readers disagree on line 1 quantity")


@pytest.mark.parametrize("anchor", ["header_doc_no", "header_doc_date", "header_vendor_gstin"])
def test_a_value_outside_every_sum_is_never_settled(anchor: str) -> None:
    result = _case(_disagreed(_ai_invoice(), **{anchor: "70"}))
    _assert_not_proved(result, "rests on one unchecked reading")


# ---- D-026: a line billed by amount alone against a PO line ordered by amount alone ----------


def _lump(document: Document) -> Document:
    return _line(document, quantity=None, rate=None)


def _lump_po(amount: str = "480000") -> Document:
    return _po(lambda document: _line(_lump(document), amount=Decimal(amount)))


def test_an_amount_only_line_equal_to_its_amount_only_po_line_is_proved() -> None:
    result = _case(_ai_invoice(_lump), po=_lump_po())

    assert result.status is CaseStatus.MATCHED, _gaps(result)
    assert _proved(result)


def test_an_amount_only_line_against_an_itemised_po_line_is_not_proved() -> None:
    _assert_not_proved(_case(_ai_invoice(_lump)), "has no quantity, amount or PO rate")


def test_amounts_more_than_a_rupee_apart_are_not_proved() -> None:
    result = _case(_ai_invoice(_lump), po=_lump_po("479990"))

    _assert_not_proved(result, "has no quantity, amount or PO rate")


def test_two_invoices_billing_one_amount_only_po_line_are_not_proved() -> None:
    other = recon_case._document(recon_case._invoice_xml("INV-2202", 10), DocType.INVOICE)
    result = _case(_ai_invoice(_lump), po=_lump_po(), extra_invoices=(_lump(other),))

    _assert_not_proved(result, "has no quantity, amount or PO rate")


def test_an_amount_only_line_stays_with_a_person_when_the_rule_is_off() -> None:
    result = _case(_ai_invoice(_lump), po=_lump_po(), config=ReconciliationConfig())

    _assert_not_proved(result)


# --- D-029 B: a zero-value line needs no PO line ---------------------------------------


def _with_second_line(**values: str | None) -> Change:
    """Add a line 2 to the invoice: only the given values are printed on it."""

    def change(document: Document) -> Document:
        [first] = document.lines
        template = first.amount
        assert template is not None
        fields = (
            "quantity",
            "rate",
            "discount",
            "amount",
            "tax_rate",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
        )
        update: dict[str, Any] = {
            name: None if values.get(name) is None else _field(Decimal(str(values[name])), template)
            for name in fields
        }
        second = first.model_copy(
            update={
                "line_no": 2,
                "description": _field("Shipping charges", first.description),  # type: ignore[arg-type]
                **update,
            }
        )
        return document.model_copy(update={"lines": (first, second)})

    return change


_SHIPPING_FREE = {"quantity": "1", "rate": "100", "discount": "-100", "amount": "0"}


def _line_two_gap(result: CaseResult) -> bool:
    return any("line 2 has no PO line" in item for item in _gaps(result))


def test_a_fully_discounted_shipping_line_needs_no_po_line() -> None:
    result = _case(_ai_invoice(_with_second_line(**_SHIPPING_FREE)))

    assert result.status is CaseStatus.MATCHED, _gaps(result)
    [proof] = [check for check in result.checks if check.check_id == "s1.proved_by_match"]
    assert proof.evidence["zero_value_lines"] == [2]


@pytest.mark.parametrize(
    "line",
    [
        {"amount": "0"},
        {"rate": "100", "discount": "100", "amount": "0"},
        {"quantity": "2", "rate": "100", "discount": "-200", "amount": "0"},
        {"rate": "100", "discount": "-100", "amount": "0", "cgst_amount": "0"},
        {"rate": "100", "discount": "-100.01", "amount": "0.004"},
    ],
)
def test_other_zero_value_shapes_need_no_po_line(line: dict[str, str]) -> None:
    result = _case(_ai_invoice(_with_second_line(**line)))

    assert result.status is CaseStatus.MATCHED, _gaps(result)


@pytest.mark.parametrize(
    "line",
    [
        {**_SHIPPING_FREE, "cgst_amount": "9"},
        {**_SHIPPING_FREE, "igst_amount": "0.01"},
        {**_SHIPPING_FREE, "amount": "0.01"},
        {"quantity": "1", "rate": "100", "discount": "-50", "amount": "0"},
        {"quantity": "1", "rate": "100", "amount": "0"},
        {"quantity": "3", "amount": "0"},
        {**_SHIPPING_FREE, "discount": "-99.95"},
    ],
)
def test_a_line_that_is_not_fully_zero_value_still_needs_a_po_line(line: dict[str, str]) -> None:
    result = _case(_ai_invoice(_with_second_line(**line)))

    _assert_not_proved(result)
    assert _line_two_gap(result), _gaps(result)


def test_a_zero_value_line_with_an_open_check_is_not_exempt() -> None:
    document = _with_second_line(**_SHIPPING_FREE)(_ai_invoice())
    [first, second] = document.lines
    assert recon_engine._is_zero_value_line(second)
    assert not recon_engine._is_zero_value_line(first)


def test_a_single_line_invoice_of_nothing_is_never_exempt() -> None:
    def nothing(document: Document) -> Document:
        return _line(
            document,
            amount=Decimal("0"),
            rate=Decimal("100"),
            discount=Decimal("-100"),
            quantity=Decimal("1"),
        )

    document = nothing(_ai_invoice())
    assert recon_engine._is_zero_value_line(document.lines[0])
    assert recon_engine._zero_value_lines(document) == frozenset()
    _assert_not_proved(_case(_ai_invoice(nothing)))


def test_an_invoice_of_only_zero_value_lines_is_never_exempt() -> None:
    document = _with_second_line(**_SHIPPING_FREE)(_ai_invoice())
    both_zero = document.model_copy(
        update={"lines": (document.lines[1].model_copy(update={"line_no": 1}), document.lines[1])}
    )

    assert recon_engine._zero_value_lines(both_zero) == frozenset()
    assert recon_engine._zero_value_lines(document) == frozenset({2})
