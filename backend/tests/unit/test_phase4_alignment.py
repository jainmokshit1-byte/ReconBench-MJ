"""Deterministic weighted item alignment and its quantity/rate-independent scores."""

from __future__ import annotations

from decimal import Decimal

import pytest
from reconbench_core.align import (
    AlignmentConfig,
    AlignmentResult,
    AlignmentWeights,
    _line_similarity,
    align_lines,
    is_serial_like,
    spec_tokens_conflict,
)
from reconbench_core.normalize import normalize_item_text
from reconbench_core.schema import (
    AlignmentState,
    DocLine,
    FieldEvidence,
    FieldSource,
    FieldValue,
    LineType,
)


def _field[T](value: T) -> FieldValue[T]:
    return FieldValue(
        value=value,
        confidence=Decimal("1"),
        source=FieldSource.RULE,
        evidence=FieldEvidence(snippet=str(value)),
    )


def _line(
    line_no: int,
    description: str,
    *,
    code: str | None = None,
    hsn: str | None = None,
    uom: str | None = None,
    quantity: str | None = None,
    rate: str | None = None,
    line_type: LineType = LineType.GOODS,
) -> DocLine:
    return DocLine(
        line_no=line_no,
        line_type=_field(line_type),
        description=_field(description),
        item_code=_field(code) if code is not None else None,
        hsn_sac=_field(hsn) if hsn is not None else None,
        uom=_field(uom) if uom is not None else None,
        quantity=_field(Decimal(quantity)) if quantity is not None else None,
        rate=_field(Decimal(rate)) if rate is not None else None,
    )


def _config() -> AlignmentConfig:
    return AlignmentConfig(
        weights={"desc": "0.55", "code": "0.20", "hsn": "0.15", "uom": "0.10"},
        item_aligned="0.80",
        item_review="0.60",
        item_single_line_explicit="0.50",
        spec_conflict_cap="0.60",
        uom_aliases={"PCS": "NOS", "KGS": "KG", "M": "MTR"},
    )


def test_conflicting_product_specs_cap_description_similarity() -> None:
    invoice = _line(1, "Acer laptop A515-58 16GB RAM")
    po = _line(1, "Acer laptop A315-58 8GB RAM")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.score == Decimal("0.6000")
    assert result.score < Decimal("0.80")
    assert result.state is AlignmentState.UNSURE


def test_rate_and_quantity_do_not_change_similarity_or_threshold_result() -> None:
    baseline = _line(1, "Acer laptop A515-58 16GB", quantity="1", rate="100")
    changed_price = _line(1, "Acer laptop A515-58 16GB", quantity="20", rate="900")
    po = _line(7, "Acer laptop A515-58 16GB", quantity="1", rate="100")

    baseline_result = align_lines((baseline,), (po,), _config())[0]
    changed_result = align_lines((changed_price,), (po,), _config())[0]

    assert baseline_result.score == changed_result.score == Decimal("1.0000")
    assert baseline_result.state is changed_result.state is AlignmentState.ALIGNED


def test_shuffle_of_input_lines_does_not_change_assignment() -> None:
    invoice_lines = (
        _line(2, "Laptop Acer A315-58 8GB RAM", code="A2", hsn="8471", uom="PCS"),
        _line(1, "Laptop Acer A515-58 16GB RAM", code="A1", hsn="8471", uom="NOS"),
    )
    po_lines = (
        _line(22, "Laptop Acer A315-58 8GB RAM", code="A2", hsn="8471", uom="NOS"),
        _line(11, "Laptop Acer A515-58 16GB RAM", code="A1", hsn="8471", uom="PCS"),
    )

    normal = align_lines(invoice_lines, po_lines, _config())
    shuffled = align_lines(tuple(reversed(invoice_lines)), tuple(reversed(po_lines)), _config())

    assert normal == shuffled
    assert [(row.invoice_line_no, row.po_line_no) for row in normal] == [(1, 11), (2, 22)]
    assert all(row.state is AlignmentState.ALIGNED for row in normal)


def test_unassigned_invoice_lines_can_share_a_po_line_after_global_assignment() -> None:
    invoices = (
        _line(1, "Acer laptop A515-58 16GB", code="A1", hsn="8471", uom="NOS"),
        _line(2, "Acer laptop A515-58 16GB", code="A1", hsn="8471", uom="NOS"),
    )
    po_lines = (_line(10, "Acer laptop A515-58 16GB", code="A1", hsn="8471", uom="PCS"),)

    results = align_lines(invoices, po_lines, _config())

    assert [result.po_line_no for result in results] == [10, 10]
    assert all(result.state is AlignmentState.ALIGNED for result in results)


def test_explicit_single_line_link_relaxes_match_floor_and_charge_lines_skip_alignment() -> None:
    invoice = _line(1, "Acer laptop", line_type=LineType.GOODS)
    unrelated_po = _line(8, "Acer notebook", line_type=LineType.GOODS)
    charge = _line(2, "Freight", line_type=LineType.CHARGE)

    relaxed = align_lines((invoice,), (unrelated_po,), _config(), explicit_link=True)[0]
    charge_result = align_lines((charge,), (unrelated_po,), _config())[0]

    assert relaxed.score is not None and Decimal("0.50") <= relaxed.score < Decimal("0.60")
    assert relaxed.po_line_no == 8
    assert relaxed.state is AlignmentState.UNSURE
    assert charge_result.state is AlignmentState.CHARGE
    assert charge_result.po_line_no is None


def test_no_po_candidates_are_marked_unlinked() -> None:
    results = align_lines((_line(1, "Acer laptop"),), (), _config())

    assert results == (
        AlignmentResult(
            invoice_line_no=1,
            po_line_no=None,
            score=None,
            state=AlignmentState.UNLINKED,
        ),
    )


def test_common_uom_and_matching_quantity_rate_are_not_product_identity() -> None:
    invoice = _line(1, "", uom="NOS", quantity="1", rate="500")
    po = _line(7, "", uom="PCS", quantity="1", rate="500")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.po_line_no is None
    assert result.score == Decimal("0.0000")
    assert result.state is AlignmentState.NOT_ON_PO


def test_hsn_and_uom_without_description_or_item_code_remain_review_only() -> None:
    invoice = _line(1, "", hsn="84717090", uom="NOS")
    po = _line(7, "", hsn="84717090", uom="PCS")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.po_line_no == 7
    assert result.score == Decimal("0.7999")
    assert result.state is AlignmentState.UNSURE


def test_alignment_config_rejects_invalid_weight_and_threshold_order() -> None:
    with pytest.raises(ValueError, match="sum to 1"):
        AlignmentWeights(desc="0.4", code="0.2", hsn="0.2", uom="0.1")
    with pytest.raises(ValueError, match="thresholds must descend"):
        AlignmentConfig(
            weights=_config().weights,
            item_aligned="0.60",
            item_review="0.70",
            item_single_line_explicit="0.50",
            spec_conflict_cap="0.50",
        )
    with pytest.raises(ValueError, match="spec-conflict cap"):
        AlignmentConfig(
            weights=_config().weights,
            item_aligned="0.80",
            item_review="0.60",
            item_single_line_explicit="0.50",
            spec_conflict_cap="0.90",
        )


def test_alignment_reports_unmatched_line_when_optional_signals_disagree() -> None:
    invoice = _line(1, "", code="INVOICE-CODE", hsn="8471", uom="BOX")
    po = _line(7, "", code="PO-CODE", hsn="8471", uom="NOS")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.po_line_no is None
    assert result.score is not None and result.score < Decimal("0.60")
    assert result.state is AlignmentState.NOT_ON_PO


def test_spec_conflict_categories_cover_model_capacity_size_power_dimensions_and_color() -> None:
    left = normalize_item_text("A515-58 16GB 15inch 2kw 600x500x50mm silver")
    right = normalize_item_text("A315-58 8GB 14inch 1kw 600x400x50mm black")

    assert spec_tokens_conflict(left, right)
    assert not spec_tokens_conflict(left, left)


def _pinned(line: DocLine, po_line_no: str, source: FieldSource) -> DocLine:
    ref = _field(po_line_no).model_copy(update={"source": source})
    return line.model_copy(update={"po_line_ref": ref})


def test_a_persons_accepted_item_match_aligns_a_weak_line_to_that_po_line() -> None:
    invoice = _line(1, "", hsn="84717090", uom="NOS")
    pos = (_line(7, "", hsn="84717090", uom="PCS"), _line(8, "Unrelated chair"))

    result = align_lines((_pinned(invoice, "8", FieldSource.MANUAL),), pos, _config())[0]

    assert (result.po_line_no, result.state) == (8, AlignmentState.ALIGNED)


@pytest.mark.parametrize(("ref", "source"), [("8", FieldSource.RULE), ("99", FieldSource.MANUAL)])
def test_a_read_or_unknown_po_line_reference_does_not_pin(ref: str, source: FieldSource) -> None:
    # Only a person's value pins: never a printed or AI-read reference, nor a missing PO line.
    invoice = _line(1, "", hsn="84717090", uom="NOS")
    pos = (_line(7, "", hsn="84717090", uom="PCS"), _line(8, "Unrelated chair"))

    result = align_lines((_pinned(invoice, ref, source),), pos, _config())[0]

    assert (result.po_line_no, result.state) == (7, AlignmentState.UNSURE)


def test_a_serial_number_beside_the_item_is_not_a_spec_conflict() -> None:
    invoice = _line(1, "Gaming RAM DDR5 16GB CL40 25476593921 25476596394")
    po = _line(1, "GAMING RAM DDR5 16GB CL40")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.state is AlignmentState.ALIGNED


def test_a_word_run_into_a_model_code_is_not_a_spec_conflict() -> None:
    spaced = normalize_item_text("Mid tower cabinet RGB 2024 compact black")
    joined = normalize_item_text("MID TOWER CABINET RGB 2024COMPACT BLACK")
    plain = normalize_item_text("Graphics card RTX 4070")

    assert not spec_tokens_conflict(spaced, joined)
    # A suffix the other side never prints is a different model.
    assert spec_tokens_conflict(normalize_item_text("Graphics card RTX4070super"), plain)


def test_a_long_title_with_equal_quantity_and_rate_is_aligned() -> None:
    title = (
        "Travel pouch organizer 8x5 inch with 1 year warranty portable storage organizer"
        " for cable charger earphone power bank hard disk gadgets travel bag"
    )
    po = _line(
        1, "TRAVEL POUCH ORGANIZER 8X5 INCH WITH 1 YEAR WARRANTY", quantity="1", rate="268.58"
    )

    same = align_lines((_line(1, title, quantity="1", rate="268.58"),), (po,), _config())[0]
    other_rate = align_lines((_line(1, title, quantity="1", rate="270"),), (po,), _config())[0]

    assert same.state is AlignmentState.ALIGNED
    assert same.score == Decimal("0.8000")
    assert other_rate.state is AlignmentState.UNSURE


def test_equal_quantity_and_rate_never_override_a_spec_conflict() -> None:
    invoice = _line(1, "Acer laptop A515-58 16GB RAM", quantity="1", rate="50000")
    po = _line(1, "Acer laptop A515-58 8GB RAM", quantity="1", rate="50000")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.state is AlignmentState.UNSURE


def test_one_line_each_side_with_a_printed_po_and_equal_qty_and_rate_is_aligned() -> None:
    # A licence billed under the reseller's product name against the buyer's own wording.
    invoice = _line(
        1, "CAD Pro 2027 ELD commercial annual subscription", quantity="1", rate="28500"
    )
    po_line = _line(
        1,
        "Licence renewal CAD Pro new commercial single user annual subscription",
        quantity="1",
        rate="28500",
    )

    result = align_lines((invoice,), (po_line,), _config(), explicit_link=True)[0]

    assert result.po_line_no == 1
    assert result.state is AlignmentState.ALIGNED


def test_one_line_each_side_needs_a_printed_po_and_exact_qty_and_rate() -> None:
    invoice = _line(1, "Vendor CAD Pro 2027 ELD annual subscription", quantity="1", rate="28500")
    po_line = _line(
        1, "License renewal CAD Pro new commercial single user", quantity="1", rate="28500"
    )
    other_rate = _line(
        1, "License renewal CAD Pro new commercial single user", quantity="1", rate="28400"
    )

    content_link = align_lines((invoice,), (po_line,), _config(), explicit_link=False)[0]
    rate_differs = align_lines((invoice,), (other_rate,), _config(), explicit_link=True)[0]

    assert content_link.state is not AlignmentState.ALIGNED
    assert rate_differs.state is not AlignmentState.ALIGNED


def test_one_line_each_side_never_aligns_a_different_product() -> None:
    invoice = _line(1, "Office chair ergonomic mesh", quantity="1", rate="28500")
    po_line = _line(1, "Network switch 24 port managed", quantity="1", rate="28500")

    result = align_lines((invoice,), (po_line,), _config(), explicit_link=True)[0]

    assert result.state is not AlignmentState.ALIGNED


def test_one_line_each_side_never_overrides_a_spec_conflict() -> None:
    invoice = _line(1, "Dell laptop 16GB RAM 512GB SSD", quantity="1", rate="60000")
    po_line = _line(1, "Dell laptop 8GB RAM 256GB SSD", quantity="1", rate="60000")

    result = align_lines((invoice,), (po_line,), _config(), explicit_link=True)[0]

    assert result.state is not AlignmentState.ALIGNED


def test_a_unit_glued_to_a_dimension_aligns_with_the_spaced_form() -> None:
    invoice = _line(1, "RF CARTRIDGE 85x300mtr Carbon", quantity="2", rate="810")
    po = _line(1, "RF CARTRIDGE 85x300 MTR CARBON", quantity="2", rate="810")

    result = align_lines((invoice,), (po,), _config())[0]

    assert result.state is AlignmentState.ALIGNED
    assert not spec_tokens_conflict(
        normalize_item_text("RF CARTRIDGE 85x300mtr"),
        normalize_item_text("RF CARTRIDGE 85x300 MTR"),
    )


def test_a_different_dimension_or_capacity_is_still_a_conflict() -> None:
    wide = normalize_item_text("RF CARTRIDGE 110x300mtr Carbon")
    base = normalize_item_text("RF CARTRIDGE 85x300 MTR CARBON")
    assert spec_tokens_conflict(wide, base)
    assert spec_tokens_conflict(normalize_item_text("RAM 16gb"), normalize_item_text("RAM 8GB"))
    invoice = _line(1, "RF CARTRIDGE 110x300mtr Carbon", quantity="2", rate="810")
    po = _line(1, "RF CARTRIDGE 85x300 MTR CARBON", quantity="2", rate="810")
    assert align_lines((invoice,), (po,), _config())[0].state is not AlignmentState.ALIGNED


_SERIALS = "AB1234CD567890 XY9876ZW543210 QR1357ST246801"


def _similarity(invoice: str, po: str, *, invoice_qty: str = "2", po_qty: str = "2") -> Decimal:
    return _line_similarity(
        _line(1, invoice, quantity=invoice_qty, rate="45000"),
        _line(1, po, quantity=po_qty, rate="45000"),
        _config(),
    )


def test_serial_codes_only_the_po_prints_are_ignored_when_quantity_and_rate_agree() -> None:
    plain = _similarity("Thermal printer roll", "Thermal printer")
    with_serials = _similarity("Thermal printer roll", f"Thermal printer {_SERIALS}")
    invoice = _line(1, "Thermal printer roll", quantity="2", rate="45000")
    po = _line(1, f"Thermal printer {_SERIALS}", quantity="2", rate="45000")

    assert with_serials == plain
    assert with_serials >= Decimal("0.80")
    assert align_lines((invoice,), (po,), _config())[0].state is AlignmentState.ALIGNED
    # The same holds the other way round (invoice prints the serials).
    assert _similarity(f"Thermal printer {_SERIALS}", "Thermal printer roll") == plain


def test_one_sided_serial_codes_count_when_quantity_or_rate_differ() -> None:
    po = f"Thermal printer {_SERIALS}"

    assert _similarity("Thermal printer roll", po, po_qty="3") == Decimal("0.6411")
    other_rate = _line_similarity(
        _line(1, "Thermal printer roll", quantity="2", rate="45000"),
        _line(1, po, quantity="2", rate="44000"),
        _config(),
    )
    assert other_rate == Decimal("0.6411")


def test_a_model_code_only_the_invoice_prints_counts_when_quantity_differs() -> None:
    # A marketplace item id is serial-like: only equal quantity and rate may set it aside.
    invoice = "Business laptop 15 inch MK2LL4AB9X"
    baseline = _similarity(invoice, "Laptop 15 inch business class", po_qty="3")
    assert baseline == _line_similarity(
        _line(1, invoice, quantity="2", rate="45000"),
        _line(1, "Laptop 15 inch business class", quantity="3", rate="45000"),
        _config(),
    )
    assert baseline < _similarity("Business laptop 15 inch", "Laptop 15 inch business class")
    assert baseline < _similarity(invoice, "Laptop 15 inch business class")


def test_different_serial_codes_on_both_sides_still_count_against_the_match() -> None:
    different = _similarity("Thermal printer roll AB1234CD567890", "Thermal printer XY9876ZW543210")
    # Quantity differs, so the rule cannot apply: the same score proves nothing was set aside.
    unchanged = _similarity(
        "Thermal printer roll AB1234CD567890", "Thermal printer XY9876ZW543210", po_qty="3"
    )

    assert different == unchanged
    assert different < _similarity("Thermal printer roll", "Thermal printer")


def test_a_serial_code_is_kept_when_setting_it_aside_would_empty_a_side() -> None:
    kept = _similarity("AB1234CD567890", "Thermal printer")

    assert kept == _similarity("AB1234CD567890", "Thermal printer", po_qty="3")
    assert kept < Decimal("0.80")


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("ab1234cd567890", True),
        ("ab123456", True),
        ("ab12345", False),  # 7 characters
        ("refurbished", False),  # letters only
        ("25476593921", False),  # digits only: the older digit-run rule covers it
    ],
)
def test_serial_like_tokens_are_eight_plus_letters_and_digits(token: str, expected: bool) -> None:
    assert is_serial_like(token) is expected


def test_short_letters_only_and_digits_only_codes_are_not_set_aside() -> None:
    plain = _similarity("Thermal printer roll", "Thermal printer")
    for extra in ("AB12345", "Refurbished", "25476593921"):
        assert _similarity("Thermal printer roll", f"Thermal printer {extra} {extra}") != plain
