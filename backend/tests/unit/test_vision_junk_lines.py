"""Bank blocks and totals rows are not item lines; a trailing totals phrase is stripped.

Synthetic placeholder values only.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from reconbench_core.extraction.vision import (
    SentPage,
    VisionField,
    VisionLine,
    VisionReading,
    check_reading,
)

PAGES = {1: SentPage(1)}
BOX = (100, 100, 120, 300)
ITEM = {"description": "Widget A", "quantity": "2", "rate": "50.00", "amount": "100.00"}


def _line(**cells: str) -> VisionLine:
    return VisionLine(1, BOX, cells)


def _check(*lines: VisionLine, fields: tuple[VisionField, ...] = ()) -> Any:
    reading = VisionReading("invoice", fields=fields, lines=lines)
    return check_reading(reading, pages=PAGES)


def _descriptions(check: Any) -> list[Any]:
    return [line.value("description") for line in check.lines]


def test_bank_block_without_quantity_or_rate_is_dropped() -> None:
    check = _check(_line(**ITEM), _line(description="Name ACME BANK - 0000"))
    assert _descriptions(check) == ["Widget A"]
    assert check.dropped["footer_line"] == 1


def test_bank_block_with_account_words_is_dropped() -> None:
    check = _check(_line(description="A/c No 0000 IFSC ACME0000000 Branch Testville"))
    assert check.lines == ()
    assert check.dropped["footer_line"] == 1


def test_bank_words_inside_real_item_with_quantity_and_rate_kept() -> None:
    check = _check(_line(**{**ITEM, "description": "Bank counter stamp"}))
    assert _descriptions(check) == ["Bank counter stamp"]
    assert "footer_line" not in check.dropped


def test_bank_line_with_quantity_only_kept() -> None:
    check = _check(_line(description="Bank charges", quantity="1"))
    assert len(check.lines) == 1


def test_totals_row_without_quantity_or_rate_dropped() -> None:
    round_off = VisionField("round_off", "0.40", 1, BOX)
    check = _check(
        _line(**ITEM), _line(description="Round Off", amount="0.40"), fields=(round_off,)
    )
    assert _descriptions(check) == ["Widget A"]
    assert check.dropped["footer_line"] == 1


def test_totals_row_without_any_amount_dropped() -> None:
    check = _check(_line(description="Grand Total"))
    assert check.lines == ()
    assert check.dropped["footer_line"] == 1


def test_totals_row_with_amount_equal_to_header_total_dropped() -> None:
    grand = VisionField("grand_total", "118.00", 1, BOX)
    check = _check(_line(description="Gross Total", amount="118.00"), fields=(grand,))
    assert check.lines == ()
    assert check.dropped["footer_line"] == 1


def test_footer_word_row_with_unrelated_amount_kept() -> None:
    check = _check(_line(description="Total", amount="77.00"))
    assert len(check.lines) == 1


def test_description_total_with_quantity_and_rate_kept() -> None:
    check = _check(_line(**{**ITEM, "description": "Total"}))
    assert _descriptions(check) == ["Total"]
    assert "footer_line" not in check.dropped


def test_trailing_totals_text_stripped() -> None:
    check = _check(_line(**{**ITEM, "description": "Widget A Round Off(P) Gross Total"}))
    line = check.lines[0]
    assert line.value("description") == "Widget A"
    assert line.value("amount") == Decimal("100.00")
    assert line.value("quantity") == Decimal("2")
    assert check.dropped["footer_text_stripped"] == 1


def test_trailing_amount_in_words_and_rest_stripped() -> None:
    check = _check(_line(**{**ITEM, "description": "Widget A Amount in words Rupees One Only"}))
    assert _descriptions(check) == ["Widget A"]


def test_total_inside_item_name_not_stripped() -> None:
    check = _check(_line(**{**ITEM, "description": "Total Station Prism Kit"}))
    assert _descriptions(check) == ["Total Station Prism Kit"]
    assert "footer_text_stripped" not in check.dropped


def test_description_only_totals_phrase_not_emptied() -> None:
    check = _check(_line(**{**ITEM, "description": "Round Off"}))
    assert _descriptions(check) == ["Round Off"]


def test_bank_word_in_item_with_amount_equal_to_total_is_kept() -> None:
    from reconbench_core.extraction.vision import _is_footer_line

    assert not _is_footer_line(
        "Power bank 10000 mAh", {"amount": Decimal("999.00")}, {Decimal("999.00")}
    )
    assert _is_footer_line("Name EXAMPLE BANK - 0000", {}, set())
