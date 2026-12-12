"""D-024 part T: proof-field trust and look-alike helpers (synthetic data only)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from reconbench_core.normalize.trust import (
    HANDWRITTEN_CONTENT_EVIDENCE,
    HANDWRITTEN_CROSS_EVIDENCE,
    handwritten_link_proved,
    has_lookalike,
    lookalike_key,
    untrusted_proof_fields,
)
from reconbench_core.schema import (
    DocLine,
    Document,
    FieldEvidence,
    FieldOrigin,
    FieldSource,
    FieldValue,
    FieldVerification,
    GRNHeader,
    POHeader,
    POStatus,
    ReasonCode,
)

GSTIN = "29AAAAA0000A1Z5"


def _fv(value: Any, **kw: Any) -> FieldValue[Any]:
    kw.setdefault("source", FieldSource.RULE)
    kw.setdefault("confidence", Decimal("0.95"))
    return FieldValue(value=value, evidence=FieldEvidence(), **kw)


def _ai(value: Any, **kw: Any) -> FieldValue[Any]:
    return _fv(value, source=FieldSource.AI, origin=FieldOrigin.AI, **kw)


def _po_line(no: int = 1, **over: Any) -> DocLine:
    base: dict[str, Any] = {
        "description": _fv("Widget"),
        "quantity": _fv(Decimal("5")),
        "rate": _fv(Decimal("10")),
        "uom": _fv("NOS"),
    }
    return DocLine(line_no=no, **{**base, **over})


def _po(
    *,
    lines: tuple[DocLine, ...] | None = None,
    extras: dict[str, Any] | None = None,
    reasons: tuple[ReasonCode, ...] = (),
    **over: Any,
) -> Document:
    base: dict[str, Any] = {
        "doc_no": _fv("PO/26-27/08-213"),
        "doc_date": _fv(date(2026, 8, 1)),
        "vendor_gstin": _fv(GSTIN),
        "extras": extras or {},
    }
    return Document(
        header=POHeader(**{**base, **over}),
        lines=(_po_line(),) if lines is None else lines,
        reason_codes=reasons,
    )


def _grn_line(no: int = 1, **over: Any) -> DocLine:
    base: dict[str, Any] = {"accepted_qty": _fv(Decimal("5"))}
    return DocLine(line_no=no, **{**base, **over})


def _grn(
    *, lines: tuple[DocLine, ...] | None = None, extras: dict[str, Any] | None = None, **over: Any
) -> Document:
    base: dict[str, Any] = {
        "doc_no": _fv("GRN/BCSL/25-26/08-119"),
        "doc_date": _fv(date(2026, 8, 5)),
        "vendor_gstin": _fv(GSTIN),
        "po_refs": _fv(("PO/26-27/08-213",)),
        "extras": extras or {},
    }
    return Document(
        header=GRNHeader(**{**base, **over}),
        lines=(_grn_line(),) if lines is None else lines,
    )


def _po_bad(doc: Document, role: str = "po", used: tuple[int, ...] = (1,)) -> tuple[str, ...]:
    return untrusted_proof_fields(doc, role=role, used_line_nos=used)  # type: ignore[arg-type]


# ---- clean documents ------------------------------------------------------------------


def test_clean_po_and_grn_are_trusted() -> None:
    assert _po_bad(_po()) == ()
    assert _po_bad(_grn(), "grn") == ()


def test_unknown_role_is_refused() -> None:
    with pytest.raises(ValueError):
        _po_bad(_po(), "invoice")


# ---- PO header ------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["doc_no", "doc_date", "vendor_gstin"])
def test_po_missing_header_field(name: str) -> None:
    assert _po_bad(_po(**{name: None})) == (name,)


@pytest.mark.parametrize("name", ["doc_no", "doc_date", "vendor_gstin"])
def test_po_review_listed_header_field(name: str) -> None:
    assert _po_bad(_po(extras={"review_fields": [name]})) == (name,)


def test_po_review_vendor_alias_means_gstin() -> None:
    assert _po_bad(_po(extras={"review_fields": ["vendor"]})) == ("vendor_gstin",)


def test_po_ai_unverified_header_value() -> None:
    assert _po_bad(_po(doc_no=_ai("PO-1"))) == ("doc_no",)


def test_po_ai_verified_by_person_or_system_is_trusted() -> None:
    person = _ai("PO-1", verification=FieldVerification.USER)
    system = _ai("PO-1", verification=FieldVerification.SYSTEM_CHECK)
    assert _po_bad(_po(doc_no=person)) == ()
    assert _po_bad(_po(doc_no=system)) == ()


def test_po_rules_value_above_gate_is_trusted_even_if_low_confidence_is_not_checked_here() -> None:
    assert _po_bad(_po(doc_no=_fv("PO-1", confidence=Decimal("0.9")))) == ()


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (None, ()),
        (_fv(POStatus.OPEN), ()),
        (_fv(POStatus.CLOSED), ("po_status",)),
        (_fv(POStatus.CANCELLED), ("po_status",)),
    ],
)
def test_po_status_only_closed_or_cancelled_is_untrusted(status: Any, expected: Any) -> None:
    assert _po_bad(_po(status=status)) == expected


# ---- PO lines -------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["description", "quantity", "rate"])
def test_po_line_missing_value(name: str) -> None:
    doc = _po(lines=(_po_line(**{name: None}),))
    assert _po_bad(doc) == (f"line 1 {name}",)


@pytest.mark.parametrize("uom", [None, _fv("")])
def test_po_line_without_a_unit_is_not_untrusted(uom: Any) -> None:
    # D-025: a unit the PO never had is nothing to trust; quantity and rate still are.
    doc = _po(lines=(_po_line(uom=uom),))
    assert _po_bad(doc) == ()


def test_po_line_ai_read_unit_unverified_is_still_untrusted() -> None:
    doc = _po(lines=(_po_line(uom=_ai("BOX")),))
    assert _po_bad(doc) == ("line 1 uom",)


def test_po_line_without_a_unit_listed_in_review_is_untrusted() -> None:
    doc = _po(lines=(_po_line(uom=None),), extras={"review_fields": ["line 1"]})
    assert "line 1 uom" in _po_bad(doc)


def test_handwritten_link_proved_reads_both_markers_only() -> None:
    assert handwritten_link_proved(f"x; {HANDWRITTEN_CONTENT_EVIDENCE}")
    assert handwritten_link_proved(f"x; {HANDWRITTEN_CROSS_EVIDENCE}")
    assert not handwritten_link_proved("Handwritten PO reference; verification required")
    assert not handwritten_link_proved(None)
    assert not handwritten_link_proved("")


def test_po_line_ai_unverified_and_verified() -> None:
    doc = _po(lines=(_po_line(quantity=_ai(Decimal("5"))),))
    assert _po_bad(doc) == ("line 1 quantity",)
    ok = _po(lines=(_po_line(quantity=_ai(Decimal("5"), verification=FieldVerification.USER)),))
    assert _po_bad(ok) == ()


def test_po_line_listed_in_review_taints_all_its_proof_values() -> None:
    doc = _po(extras={"review_fields": ["line 1"]})
    assert _po_bad(doc) == (
        "line 1 description",
        "line 1 quantity",
        "line 1 rate",
        "line 1 uom",
    )


def test_used_line_nos_limits_the_lines() -> None:
    doc = _po(lines=(_po_line(1), _po_line(2, rate=None)))
    assert _po_bad(doc, used=(1,)) == ()
    assert _po_bad(doc, used=(2,)) == ("line 2 rate",)
    assert _po_bad(doc, used=()) == ()
    assert _po_bad(doc, used=(3,)) == ("line 3 missing",)


# ---- GRN ------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["doc_no", "doc_date", "vendor_gstin", "po_refs"])
def test_grn_missing_header_field(name: str) -> None:
    assert _po_bad(_grn(**{name: None}), "grn") == (name,)


def test_grn_empty_po_refs_is_missing() -> None:
    assert _po_bad(_grn(po_refs=_fv(())), "grn") == ("po_refs",)


def test_grn_review_listed_and_ai_unverified() -> None:
    assert _po_bad(_grn(extras={"review_fields": ["po_refs"]}), "grn") == ("po_refs",)
    assert _po_bad(_grn(po_refs=_ai(("PO-1",))), "grn") == ("po_refs",)
    ok = _grn(po_refs=_ai(("PO-1",), verification=FieldVerification.SYSTEM_CHECK))
    assert _po_bad(ok, "grn") == ()


def test_grn_line_uses_accepted_quantity_when_present() -> None:
    doc = _grn(lines=(_grn_line(accepted_qty=_ai(Decimal("5"))),))
    assert _po_bad(doc, "grn") == ("line 1 accepted_qty",)
    doc = _grn(lines=(_grn_line(accepted_qty=None),))
    assert _po_bad(doc, "grn") == ("line 1 received_qty",)


def test_grn_line_falls_back_to_received_and_rejected() -> None:
    line = DocLine(line_no=1, received_qty=_fv(Decimal("5")), rejected_qty=_ai(Decimal("1")))
    assert _po_bad(_grn(lines=(line,)), "grn") == ("line 1 rejected_qty",)
    ok = DocLine(line_no=1, received_qty=_fv(Decimal("5")))
    assert _po_bad(_grn(lines=(ok,)), "grn") == ()


def test_grn_ignores_line_description_and_rate() -> None:
    doc = _grn(lines=(_grn_line(description=None, rate=None),))
    assert _po_bad(doc, "grn") == ()


# ---- whole-document taints ------------------------------------------------------------


def test_unconfirmed_page_split_is_untrusted_confirmed_is_not() -> None:
    proposed = _po(extras={"page_split": {"state": "proposed", "pages": [1]}})
    confirmed = _po(extras={"page_split": {"state": "confirmed", "pages": [1]}})
    assert _po_bad(proposed) == ("page_split",)
    assert _po_bad(confirmed) == ()


def test_no_text_layer_is_untrusted() -> None:
    assert _po_bad(_po(reasons=(ReasonCode.NO_TEXT_LAYER,))) == ("no_text_layer",)
    assert _po_bad(_grn(), "grn") == ()


# ---- never considered -----------------------------------------------------------------


def test_taxes_totals_vendor_name_and_extras_are_ignored() -> None:
    doc = _po(
        vendor_name=None,
        taxable_total=None,
        cgst=_ai(Decimal("9")),
        grand_total=_ai(Decimal("1")),
        extras={"review_fields": ["vendor_name", "cgst", "taxable_total", "grand_total"]},
    )
    assert _po_bad(doc) == ()


def test_gst_type_mismatch_on_tally_like_po_stays_trusted() -> None:
    """The 4 live Tally POs: only a cgst review mark (GST_TYPE_MISMATCH), needs_verification."""

    doc = _po(extras={"review_fields": ["cgst"]}).model_copy(
        update={"needs_verification": True, "reason_codes": (ReasonCode.LOW_CONFIDENCE_DATA,)}
    )
    assert doc.needs_verification
    assert _po_bad(doc) == ()


# ---- look-alike helpers ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("INV-0O12", "1NV12"),  # I of INV folds too; zero run dropped
        ("INV/1O23", "1NV1023"),
        ("INV-I23", "1NV123"),
        ("INV-L23", "1NV123"),
        ("INV-|23", "1NV123"),
        ("INV-S4", "1NV54"),
        ("INV-B7", "1NV87"),
        ("INV-Z9", "1NV29"),
        ("inv-s4", "1NV54"),
        ("GRN/BCSL/25-26/08-119", "GRN8C5125268119"),
    ],
)
def test_lookalike_key_pins_todays_duplicate_key(text: str, key: str) -> None:
    assert lookalike_key(text) == key


def test_lookalike_key_equates_confusable_numbers() -> None:
    assert lookalike_key("INV-1O23") == lookalike_key("INV-1023")
    assert lookalike_key("INV-S4") == lookalike_key("INV-54")


@pytest.mark.parametrize("text", ["1O23", "INV-12S4", "0O12", "I23", "123B", "9Z", "l23", "1|2"])
def test_has_lookalike_true(text: str) -> None:
    assert has_lookalike(text)


@pytest.mark.parametrize(
    "text",
    [
        "INV-123",
        "GRN/BCSL/25-26/08-119",
        "PO/26-27/08-213",
        "SERVICEPUR/26-27/08-31",
        "",
        "ABC",
        "12345",
    ],
)
def test_has_lookalike_false(text: str) -> None:
    assert not has_lookalike(text)


# ---- D-026: a PO line ordered by amount alone ---------------------------------------------


def _amount_only(**over: Any) -> DocLine:
    values: dict[str, Any] = {"quantity": None, "rate": None, "uom": None}
    values["amount"] = _fv(Decimal("500"))
    return _po_line(**{**values, **over})


def test_an_amount_only_po_line_is_judged_by_its_amount_and_description() -> None:
    assert _po_bad(_po(lines=(_amount_only(),))) == ()


def test_an_amount_only_po_line_with_an_unchecked_ai_amount_is_untrusted() -> None:
    doc = _po(lines=(_amount_only(amount=_ai(Decimal("500"))),))
    assert _po_bad(doc) == ("line 1 amount",)


def test_a_po_line_missing_only_its_quantity_is_still_untrusted() -> None:
    doc = _po(lines=(_po_line(quantity=None, amount=_fv(Decimal("50"))),))
    assert _po_bad(doc) == ("line 1 quantity",)


def test_a_po_line_without_quantity_rate_or_amount_is_untrusted() -> None:
    doc = _po(lines=(_po_line(quantity=None, rate=None),))
    assert _po_bad(doc) == ("line 1 quantity", "line 1 rate")
