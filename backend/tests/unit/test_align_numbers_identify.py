"""D-022: quantity, rate and amount that pick out one PO line align a poorly read line."""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.align import AlignmentConfig, align_lines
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
    quantity: str | None,
    rate: str | None,
    amount: str | None,
) -> DocLine:
    return DocLine(
        line_no=line_no,
        line_type=_field(LineType.GOODS),
        description=_field(description),
        quantity=_field(Decimal(quantity)) if quantity is not None else None,
        rate=_field(Decimal(rate)) if rate is not None else None,
        amount=_field(Decimal(amount)) if amount is not None else None,
    )


def _config() -> AlignmentConfig:
    return AlignmentConfig(
        weights={"desc": "0.55", "code": "0.20", "hsn": "0.15", "uom": "0.10"},
        item_aligned="0.80",
        item_review="0.60",
        item_single_line_explicit="0.50",
        spec_conflict_cap="0.60",
    )


PO_LINES = (
    _line(1, "Acmegate AG-450 security appliance with rack kit", "1", "1000.00", "1000.00"),
    _line(2, "Acmegate AG-450 threat subscription bundle three years", "1", "2500.00", "2500.00"),
    _line(3, "Acmegate AG-450 premium support three years", "1", "700.00", "700.00"),
)


def _align(
    invoice: tuple[DocLine, ...],
    po: tuple[DocLine, ...] = PO_LINES,
    *,
    explicit: bool = True,
    numbers: bool = True,
) -> dict[int, tuple[AlignmentState, int | None]]:
    return {
        result.invoice_line_no: (result.state, result.po_line_no)
        for result in align_lines(
            invoice, po, _config(), explicit_link=explicit, numbers_identify=numbers
        )
    }


def test_cut_off_descriptions_align_by_unique_numbers() -> None:
    invoice = (
        _line(1, "ACMEGATE FOR UP TO TWO", "1", "2500.00", "2500.00"),
        _line(2, "ACMEGATE SUPPORT", "1", "700.00", "700.00"),
    )
    result = _align(invoice)
    assert result[1] == (AlignmentState.ALIGNED, 2)
    assert result[2] == (AlignmentState.ALIGNED, 3)


def test_reworded_item_with_shared_word_aligns() -> None:
    po = (
        _line(1, "RFID asset tags", "100", "45.00", "4500.00"),
        _line(2, "Combi card LF UHF", "50", "30.00", "1500.00"),
    )
    invoice = (_line(1, "RFID mount on metal labels 70x30", "100", "45.00", "4500.00"),)
    assert _align(invoice, po)[1] == (AlignmentState.ALIGNED, 1)


def test_off_by_default_and_without_a_referenced_link() -> None:
    invoice = (_line(1, "ACMEGATE FOR UP TO TWO", "1", "2500.00", "2500.00"),)
    assert _align(invoice, numbers=False)[1][0] is not AlignmentState.ALIGNED
    assert _align(invoice, explicit=False)[1][0] is not AlignmentState.ALIGNED


def test_different_product_with_equal_numbers_stays_not_on_po() -> None:
    # SCN-08: no shared product word, so equal numbers prove nothing.
    po = (_line(1, "Completely different product", "10", "48000", "480000"),)
    invoice = (_line(1, "Widget model A", "10", "48000", "480000"),)
    assert _align(invoice, po)[1][0] is AlignmentState.NOT_ON_PO


def _unchanged_and_not_aligned(invoice: tuple[DocLine, ...], po: tuple[DocLine, ...]) -> None:
    before = _align(invoice, po, numbers=False)
    assert all(state is not AlignmentState.ALIGNED for state, _ in before.values())
    assert _align(invoice, po) == before


CONTEXT = (
    _line(7, "Zentro hub controller", "3", "900.00", "2700.00"),
    _line(8, "Zentro wall bracket", "6", "80.00", "480.00"),
)


def test_two_po_lines_with_the_same_numbers_do_not_align() -> None:
    po = (
        _line(1, "Acmegate patch lead blue shielded", "2", "100.00", "200.00"),
        _line(2, "Acmegate patch lead red shielded", "2", "100.00", "200.00"),
        *CONTEXT,
    )
    _unchanged_and_not_aligned((_line(1, "ACMEGATE PL", "2", "100.00", "200.00"),), po)


def test_two_invoice_lines_with_the_same_numbers_do_not_align() -> None:
    invoice = (
        _line(1, "ACMEGATE THING", "1", "700.00", "700.00"),
        _line(2, "ACMEGATE OTHER", "1", "700.00", "700.00"),
    )
    _unchanged_and_not_aligned(invoice, (*PO_LINES, *CONTEXT))


def test_amount_differs_or_missing_does_not_align() -> None:
    po = (*PO_LINES, *CONTEXT)
    _unchanged_and_not_aligned((_line(1, "ACMEGATE FOR UP TO TWO", "1", "2500.00", "2501.00"),), po)
    _unchanged_and_not_aligned((_line(1, "ACMEGATE FOR UP TO TWO", "1", "2500.00", None),), po)


def test_quantity_or_rate_missing_does_not_align() -> None:
    po = (*PO_LINES, *CONTEXT)
    _unchanged_and_not_aligned(
        (_line(1, "ACMEGATE FOR UP TO TWO", None, "2500.00", "2500.00"),), po
    )
    _unchanged_and_not_aligned((_line(1, "ACMEGATE FOR UP TO TWO", "1", None, "2500.00"),), po)


def test_only_generic_shared_words_do_not_align() -> None:
    po = (_line(1, "Steel bracket for rack two units", "4", "50.00", "200.00"), *CONTEXT)
    _unchanged_and_not_aligned((_line(1, "Mains lead for two units", "4", "50.00", "200.00"),), po)


def test_spec_conflict_blocks_the_lift() -> None:
    po = (_line(1, "Acmegate memory module 16GB server grade", "2", "100.00", "200.00"), *CONTEXT)
    _unchanged_and_not_aligned((_line(1, "ACMEGATE RAM 32GB", "2", "100.00", "200.00"),), po)
