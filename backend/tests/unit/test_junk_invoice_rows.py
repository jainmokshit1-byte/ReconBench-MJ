"""Group/subtotal rows and bank-footer rows are not item lines (AI reading).

Synthetic placeholder values only.
"""

from __future__ import annotations

from typing import Any

from reconbench_core.extraction.vision import (
    SentPage,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
)
from reconbench_core.normalize import classify_line_type

PAGES = {1: SentPage(1)}
BOX = (100, 100, 120, 300)


def _line(**cells: str) -> VisionLine:
    return VisionLine(1, BOX, cells)


def _field(name: str, text: str) -> VisionField:
    return VisionField(name, text, 1, BOX)


def _check(*lines: VisionLine, fields: tuple[VisionField, ...] = ()) -> Any:
    return check_reading(VisionReading("invoice", fields=fields, lines=lines), pages=PAGES)


def _descriptions(check: Any) -> list[Any]:
    return [line.value("description") for line in check.lines]


ITEM_2 = _line(
    description="Item Two", hsn_sac="84714100", quantity="1", rate="400.00", amount="400.00"
)
ITEM_3 = _line(
    description="Item Three", hsn_sac="84714100", quantity="1", rate="600.00", amount="600.00"
)


def _group(amount: str) -> VisionLine:
    return _line(description="Group Heading Of Products", hsn_sac="84714100", amount=amount)


def test_group_row_equal_to_grand_total_dropped_without_header_taxes() -> None:
    check = _check(_group("1180.00"), ITEM_2, ITEM_3, fields=(_field("grand_total", "1180.00"),))
    assert _descriptions(check) == ["Item Two", "Item Three"]
    assert check.dropped["junk_subtotal_row"] == 1
    assert [line.index for line in check.lines] == [1, 2]


def test_group_row_equal_to_grand_total_dropped_with_header_taxes() -> None:
    fields = (
        _field("taxable_total", "1000.00"),
        _field("igst_total", "180.00"),
        _field("grand_total", "1180.00"),
    )
    check = _check(_group("1180.00"), ITEM_2, ITEM_3, fields=fields)
    assert _descriptions(check) == ["Item Two", "Item Three"]


def test_group_row_equal_to_sum_of_other_lines_dropped() -> None:
    check = _check(_group("1000.00"), ITEM_2, ITEM_3)
    assert _descriptions(check) == ["Item Two", "Item Three"]
    assert check.dropped["junk_subtotal_row"] == 1


def test_group_row_unexplained_grand_total_kept() -> None:
    check = _check(_group("1500.00"), ITEM_2, ITEM_3, fields=(_field("grand_total", "1500.00"),))
    assert len(check.lines) == 3


def test_single_lump_sum_line_kept() -> None:
    check = _check(_group("1180.00"), fields=(_field("grand_total", "1180.00"),))
    assert len(check.lines) == 1
    assert "junk_subtotal_row" not in check.dropped


def test_one_other_line_only_kept() -> None:
    check = _check(_group("400.00"), ITEM_2)
    assert len(check.lines) == 2


def test_no_quantity_line_with_unrelated_amount_kept() -> None:
    check = _check(_group("777.00"), ITEM_2, ITEM_3, fields=(_field("grand_total", "1180.00"),))
    assert len(check.lines) == 3


def _item_with_tail(description: str) -> VisionLine:
    return _line(
        description=description, hsn_sac="84714100", quantity="2", rate="500.00", amount="1000.00"
    )


BANK = "Name EXAMPLE BANK - 0000"
BANK_FIELDS = (
    _field("taxable_total", "1000.00"),
    _field("cgst_total", "90.00"),
    _field("sgst_total", "90.00"),
    _field("round_off", "0.20"),
    _field("grand_total", "1180.00"),
)


def test_bank_row_equal_to_tax_dropped_and_item_tail_trimmed() -> None:
    item = _item_with_tail("Widget Alpha Round Off(P) Gross Total Freight")
    check = _check(item, _line(description=BANK, amount="90.00"), fields=BANK_FIELDS)
    assert _descriptions(check) == ["Widget Alpha"]
    assert check.dropped["junk_bank_row"] == 1
    assert classify_line_type(check.lines[0].value("description")).value == "goods"


def test_bank_row_dropped_when_other_lines_close_taxable() -> None:
    check = _check(
        _item_with_tail("Widget Alpha"),
        _line(description=BANK, amount="55.00"),
        fields=(_field("taxable_total", "1000.00"),),
    )
    assert _descriptions(check) == ["Widget Alpha"]


def test_bank_row_kept_when_no_totals_or_taxes_read() -> None:
    check = _check(_item_with_tail("Widget Alpha"), _line(description=BANK, amount="90.00"))
    assert len(check.lines) == 2


def test_bank_row_kept_when_amount_needed_for_taxable() -> None:
    check = _check(
        _item_with_tail("Widget Alpha"),
        _line(description=BANK, amount="55.00"),
        fields=(_field("taxable_total", "1055.00"),),
    )
    assert len(check.lines) == 2


def test_bank_word_line_with_quantity_and_rate_kept() -> None:
    row = _line(description="Power bank", quantity="1", rate="90.00", amount="90.00")
    check = _check(_item_with_tail("Widget Alpha"), row, fields=BANK_FIELDS)
    assert len(check.lines) == 2


def test_real_freight_line_still_typed_charge() -> None:
    assert classify_line_type("Freight outward").value == "charge"
    check = _check(
        _item_with_tail("Widget Alpha"),
        _line(description="Freight charges", quantity="1", rate="50.00", amount="50.00"),
    )
    assert _descriptions(check) == ["Widget Alpha", "Freight charges"]


def test_item_name_with_charge_word_before_summary_not_changed() -> None:
    check = _check(_item_with_tail("Handling Tray Total Station"))
    assert _descriptions(check) == ["Handling Tray Total Station"]
