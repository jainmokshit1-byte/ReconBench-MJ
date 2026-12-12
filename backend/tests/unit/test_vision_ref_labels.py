"""An AI ``po_ref``/``grn_ref`` whose own printed label says it is not one (synthetic data only).

The value becomes an ``other_ref`` (counted, never a header ``po_refs``/``grn_refs`` value) and
is listed under ``extras.non_po_refs``, which links may only use to BLOCK an auto link when it
equals another real PO/GRN number. An unlabelled or ambiguous label changes nothing.
"""

from __future__ import annotations

from typing import Any

import pytest
from reconbench_core.extraction.vision import (
    Box,
    SentPage,
    VisionField,
    VisionReading,
    check_reading,
    reference_label_verdict,
    vision_document,
)
from reconbench_core.mapping import MappingConfig
from reconbench_core.mapping.links import _reference_score
from reconbench_core.schema import DocType, LinkMethod, LinkState, LinkType
from tests.scenarios.test_handwritten_content_auto import (
    OFF,
    ON,
    PO2_NO,
    _assert_promoted,
    _assert_suggested,
    _extras,
    _inv_links,
    _invoice,
    _po,
    _po_doc,
    _run,
)
from tests.unit import test_d4_matching as d4

PAGES = {1: SentPage(1, (Box(400, 50, 420, 300),))}
BOX = (100, 100, 120, 300)
PO_NUMBER = "PO/26-27/04-901"
OTHER_NUMBER = "SYN/26-27/0042"


def _check(name: str, text: str, label: str | None) -> Any:
    reading = VisionReading("invoice", fields=(VisionField(name, text, 1, BOX, label),))
    return check_reading(reading, pages=PAGES)


def _names(check: Any) -> list[str]:
    return [item.name for item in check.fields]


# --- the reader-level rule -----------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        "PO No",
        "P.O. No.",
        "Purchase Order",
        "Order No",
        "Buyer's Order No",
        "Cust PO",
        "Customer PO Number",
    ],
)
def test_a_po_label_keeps_the_po_ref(label: str) -> None:
    check = _check("po_ref", PO_NUMBER, label)
    assert _names(check) == ["po_ref"]
    assert "po_ref_non_po_label" not in check.dropped
    assert vision_document(check, DocType.INVOICE).header.po_refs is not None


@pytest.mark.parametrize(
    "label",
    [
        "Other References",
        "Other Reference(s)",
        "OTHER REF.",
        "Reference No.",
        "Ref No",
        "Delivery Note",
        "Dispatch Doc No.",
        "e-Way Bill No",
        "Invoice No",
        "Supplier's Ref.",
        "Sales Order No",
    ],
)
def test_a_clear_non_po_label_moves_the_value_out_of_po_refs(label: str) -> None:
    check = _check("po_ref", OTHER_NUMBER, label)
    assert _names(check) == ["other_ref"]
    assert check.fields[0].moved_from == "po_ref"
    assert check.dropped["po_ref_non_po_label"] == 1
    document = vision_document(check, DocType.INVOICE)
    assert document.header.po_refs is None
    assert document.header.extras["vision"]["other_fields"]["other_ref"] == [OTHER_NUMBER]
    assert document.header.extras["non_po_refs"] == [OTHER_NUMBER]


@pytest.mark.parametrize("label", [None, "", "   ", "Your Ref", "Ref. / PO", "Some unknown label"])
def test_no_label_or_an_ambiguous_one_changes_nothing(label: str | None) -> None:
    check = _check("po_ref", PO_NUMBER, label)
    assert _names(check) == ["po_ref"]
    assert "po_ref_non_po_label" not in check.dropped
    assert "non_po_refs" not in vision_document(check, DocType.INVOICE).header.extras


def test_po_wording_beats_a_non_po_phrase() -> None:
    # "Other Reference / Buyer's Order": names an order too, so it stays a po_ref.
    assert _names(_check("po_ref", PO_NUMBER, "Other Reference / Buyer's Order")) == ["po_ref"]


@pytest.mark.parametrize(
    "label", ["GRN No", "MRN", "Goods Receipt Note", "Receipt Note No", "Inward No"]
)
def test_a_grn_label_keeps_the_grn_ref(label: str) -> None:
    check = _check("grn_ref", "GRN/26-27/0007", label)
    assert _names(check) == ["grn_ref"]
    assert "grn_ref_non_grn_label" not in check.dropped
    assert vision_document(check, DocType.INVOICE).header.grn_refs is not None


@pytest.mark.parametrize(
    "label", ["Other References", "Delivery Note", "Ref No", "PO No", "Invoice No"]
)
def test_a_grn_ref_under_a_non_grn_label_moves(label: str) -> None:
    check = _check("grn_ref", "GRN/26-27/0007", label)
    assert _names(check) == ["other_ref"]
    assert check.fields[0].moved_from == "grn_ref"
    assert check.dropped["grn_ref_non_grn_label"] == 1
    document = vision_document(check, DocType.INVOICE)
    assert document.header.grn_refs is None
    assert document.header.extras["non_po_refs"] == ["GRN/26-27/0007"]


def test_other_field_names_are_never_moved() -> None:
    assert not reference_label_verdict("other_ref", "Other References")
    assert not reference_label_verdict("sales_order_ref", "Other References")
    check = _check("sales_order_ref", "SO-12345", "Sales Order")
    assert _names(check) == ["sales_order_ref"]


def test_a_real_po_ref_beside_a_moved_one_survives() -> None:
    reading = VisionReading(
        "invoice",
        fields=(
            VisionField("po_ref", OTHER_NUMBER, 1, BOX, "Other References"),
            VisionField("po_ref", PO_NUMBER, 1, (200, 100, 220, 300), "Buyer's Order No."),
        ),
    )
    document = vision_document(check_reading(reading, pages=PAGES), DocType.INVOICE)
    assert document.header.po_refs is not None
    assert document.header.po_refs.value == (PO_NUMBER,)
    assert document.header.extras["non_po_refs"] == [OTHER_NUMBER]


def test_a_moved_value_that_is_not_a_reference_is_still_counted_and_dropped() -> None:
    check = _check("po_ref", "no digits here", "Other References")
    assert check.fields == ()
    assert check.dropped["po_ref_non_po_label"] == 1
    assert check.dropped["bad_value"] == 1


# --- the link-level behaviour (links.py) ---------------------------------------------------


def _other_po() -> Any:
    return _po(3, _po_doc(PO2_NO, total="5900", lines=(("Other work", 5, 1000),)))


def test_a_moved_value_equal_to_no_pool_po_does_not_block() -> None:
    invoice = _extras(_invoice([d4._ref("po", d4.PO_NO)]), non_po_refs=[OTHER_NUMBER])
    _assert_promoted(_run(invoice=invoice, extra_pos=[_other_po()]), LinkType.INV_PO)


def test_a_moved_value_equal_to_another_pool_po_still_blocks() -> None:
    invoice = _extras(_invoice([d4._ref("po", d4.PO_NO)]), non_po_refs=[PO2_NO])
    _assert_suggested(_run(invoice=invoice, extra_pos=[_other_po()]))


def test_a_moved_value_equal_to_another_pool_grn_still_blocks() -> None:
    other_grn = d4._source(11, d4._grn_document("GRN/BCSL/25-26/08-099", total="999"))
    invoice = _extras(_invoice([d4._ref("po", d4.PO_NO)]), non_po_refs=["GRN/BCSL/25-26/08-099"])
    _assert_suggested(_run(invoice=invoice, extra_docs=[other_grn]))


@pytest.mark.parametrize("config", [ON, OFF])
def test_a_moved_value_equal_to_the_pos_own_number_names_nothing(config: MappingConfig) -> None:
    # The only PO "reference" is a value printed under a non-PO label: it must not create
    # an automatic link (no printed or typed reference exists to stand on).
    invoice = _extras(_invoice([]), non_po_refs=[d4.PO_NO])
    results = _run(invoice=invoice, refs=[], config=config)
    for link in _inv_links(results):
        assert link.state is not LinkState.AUTO, link


def test_a_moved_value_gives_no_reference_score_only_the_old_text_scan_suggestion() -> None:
    # Pre-existing behaviour: every extras value is text-scanned when no source text is
    # stored, and that reverse match is forced to "suggested" (never AUTO).
    moved = _run(invoice=_extras(_invoice([]), non_po_refs=[d4.PO_NO]), refs=[], config=ON)
    assert (
        _reference_score(
            d4._source(1, _extras(_invoice([]), non_po_refs=[d4.PO_NO])), _po(2, _po_doc())
        )
        == 0
    )
    for link in _inv_links(moved):
        assert link.state is LinkState.SUGGESTED
        assert link.method is LinkMethod.REVERSE


def test_grn_wording_beats_a_non_grn_phrase() -> None:
    for label in ("GRN / Delivery Note", "Goods Receipt Note (Invoice No)", "MRN Ref No"):
        assert _names(_check("grn_ref", "GRN/26-27/0007", label)) == ["grn_ref"], label
