"""AI line checks mark only what they prove wrong (percent discount, foreign pages,
tax-inclusive total filed as taxable, per-line freight). Synthetic values only."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from reconbench_core.extraction.merge import merge_readings
from reconbench_core.extraction.vision import (
    SentPage,
    VisionCheck,
    VisionField,
    VisionLine,
    VisionPageKind,
    VisionReading,
    check_reading,
)
from reconbench_core.schema import Document

PAGES = {1: SentPage(1), 2: SentPage(2)}


def _reading(
    fields: dict[str, str],
    lines: tuple[dict[str, str], ...],
    *,
    line_pages: tuple[int, ...] = (),
    pages: tuple[VisionPageKind, ...] = (),
) -> VisionReading:
    return VisionReading(
        "invoice",
        pages=pages,
        fields=tuple(
            VisionField(name, text, 1, (100 + 30 * i, 600, 120 + 30 * i, 900))
            for i, (name, text) in enumerate(fields.items())
        ),
        lines=tuple(
            VisionLine(
                line_pages[i] if line_pages else 1, (400 + 30 * i, 30, 420 + 30 * i, 970), cells
            )
            for i, cells in enumerate(lines)
        ),
    )


def _fv(value: Any) -> dict[str, Any]:
    return {"value": value, "confidence": "0.80", "source": "rule", "evidence": {}}


def _ocr(*, freights: tuple[str, ...] = (), **header: Any) -> Document:
    lines = tuple(
        {
            "line_no": n,
            "description": _fv(f"Synthetic item {n}"),
            "amount": _fv("100.00"),
            "extras": {"freight": freight},
        }
        for n, freight in enumerate(freights, start=1)
    )
    return Document.model_validate(
        {
            "header": {
                "doc_type": "invoice",
                "extras": {},
                **{k: _fv(v) for k, v in header.items()},
            },
            "lines": lines,
            "needs_verification": True,
        }
    )


def _check(reading: VisionReading, ocr: Document | None = None) -> VisionCheck:
    return check_reading(reading, pages=PAGES, ocr=ocr)


def _marks(check: VisionCheck) -> dict[str, tuple[str, ...]]:
    return {item.name: item.check_failed for item in check.fields if item.check_failed}


def _line_marks(check: VisionCheck) -> list[tuple[str, ...]]:
    return [line.check_failed for line in check.lines]


# --------------------------------------------------------------- (a) percent discount

_PCT_LINE = {
    "description": "Synthetic item",
    "quantity": "10",
    "rate": "100.00",
    "discount": "5.000 %",
    "amount": "950.00",
}
_TOTALS = {"taxable_total": "950.00"}


def test_a_percent_discount_that_closes_the_line_is_kept_and_unmarked() -> None:
    check = _check(_reading(_TOTALS, (_PCT_LINE,)))
    assert _line_marks(check) == [()]
    assert check.lines[0].value("discount") == Decimal("5.000")
    assert check.dropped.get("bad_cell", 0) == 0


def test_a_percent_discount_is_not_dropped_by_the_ocr_line_cross_check() -> None:
    ocr = Document.model_validate(
        {
            "header": {"doc_type": "invoice", "extras": {}},
            "lines": [
                {
                    "line_no": 1,
                    "quantity": _fv("10"),
                    "rate": _fv("95.00"),
                    "amount": _fv("950.00"),
                }
            ],
            "needs_verification": True,
        }
    )
    check = _check(_reading(_TOTALS, (_PCT_LINE,)), ocr)
    assert check.lines[0].value("quantity") == Decimal("10")
    assert check.lines[0].value("rate") == Decimal("100.00")


def test_a_money_discount_cell_still_parses_as_money() -> None:
    line = {**_PCT_LINE, "discount": "50.00", "amount": "950.00"}
    check = _check(_reading(_TOTALS, (line,)))
    assert check.lines[0].value("discount") == Decimal("50.00")
    assert check.dropped.get("bad_cell", 0) == 0


def test_a_percent_discount_that_does_not_close_is_dropped_and_the_line_marked() -> None:
    line = {**_PCT_LINE, "amount": "900.00"}  # 10 x 100 x 0.95 is 950, not 900
    check = _check(_reading({"taxable_total": "900.00"}, (line,)))
    assert check.lines[0].cell("discount") is None
    assert check.dropped["bad_cell"] == 1
    assert _line_marks(check) == [("line_arithmetic",)]


# --------------------------------------------------------------- (b) foreign pages

_GOOD = {"quantity": "10", "rate": "100.00", "amount": "1,000.00"}
_EWAY = {"quantity": "1", "rate": "55.00", "amount": "55.00"}
_EWAY_PAGES = (VisionPageKind(1, "invoice"), VisionPageKind(2, "eway_bill"))


def test_lines_on_an_eway_page_stay_out_of_the_line_sum() -> None:
    reading = _reading(
        {"taxable_total": "1,000.00"}, (_GOOD, _EWAY), line_pages=(1, 2), pages=_EWAY_PAGES
    )
    check = _check(reading)
    assert "lines_vs_taxable" not in check.check_failed
    assert _marks(check) == {}


def test_invoice_page_lines_that_do_not_sum_are_still_marked_beside_an_eway_page() -> None:
    reading = _reading(
        {"taxable_total": "1,500.00"}, (_GOOD, _EWAY), line_pages=(1, 2), pages=_EWAY_PAGES
    )
    check = _check(reading)
    assert _marks(check) == {"taxable_total": ("lines_vs_taxable",)}
    assert _line_marks(check) == [("lines_vs_taxable",), ()]


def test_the_same_lines_without_an_eway_label_are_still_marked() -> None:
    reading = _reading({"taxable_total": "1,000.00"}, (_GOOD, _EWAY), line_pages=(1, 2))
    assert _line_marks(_check(reading)) == [("lines_vs_taxable",)] * 2


# --------------------------------------------------------------- (c) tax-inclusive total as taxable

_TAXED = ({"quantity": "10", "rate": "100.00", "amount": "1,000.00", "igst": "180.00"},)
_CONFUSED = {"taxable_total": "1,180.00", "igst_total": "180.00", "grand_total": "1,180.00"}


def test_label_confusion_that_closes_on_an_agreed_grand_total_marks_only_the_taxable() -> None:
    check = _check(_reading(_CONFUSED, _TAXED), _ocr(grand_total="1180.00"))
    assert _marks(check)["taxable_total"] == ("totals_arithmetic", "lines_vs_taxable")
    assert _line_marks(check) == [()]


def test_label_confusion_with_a_grand_total_only_the_ai_read_keeps_the_lines_marked() -> None:
    check = _check(_reading(_CONFUSED, _TAXED))
    assert _line_marks(check) == [("lines_vs_taxable",)]
    check = _check(_reading(_CONFUSED, _TAXED), _ocr(grand_total="1190.00"))
    assert _line_marks(check) == [("lines_vs_taxable",)]


def test_label_confusion_that_does_not_close_keeps_the_lines_marked() -> None:
    off = ({"quantity": "10", "rate": "100.00", "amount": "1,000.00", "igst": "150.00"},)
    check = _check(_reading(_CONFUSED, off), _ocr(grand_total="1180.00"))
    assert _line_marks(check) == [("lines_vs_taxable",)]


def test_label_confusion_needs_a_tax_amount_on_every_line() -> None:
    check = _check(_reading(_CONFUSED, (_GOOD,)), _ocr(grand_total="1180.00"))
    assert _line_marks(check) == [("lines_vs_taxable",)]


# --------------------------------------------------------------- (d) per-line freight

_LINES_2 = (
    {"quantity": "1", "rate": "100.00", "amount": "100.00"},
    {"quantity": "1", "rate": "200.00", "amount": "200.00"},
)


def test_a_freight_column_that_explains_the_gap_exactly_marks_nothing() -> None:
    check = _check(
        _reading({"taxable_total": "330.00"}, _LINES_2), _ocr(freights=("10.00", "20.00"))
    )
    assert _marks(check) == {} and _line_marks(check) == [(), ()]


def test_a_freight_column_that_misses_the_gap_keeps_the_lines_marked() -> None:
    check = _check(
        _reading({"taxable_total": "330.00"}, _LINES_2), _ocr(freights=("10.00", "19.00"))
    )
    assert _marks(check) == {"taxable_total": ("lines_vs_taxable",)}
    assert _line_marks(check) == [("lines_vs_taxable",)] * 2


def test_no_freight_reading_keeps_the_lines_marked() -> None:
    check = _check(_reading({"taxable_total": "330.00"}, _LINES_2))
    assert _line_marks(check) == [("lines_vs_taxable",)] * 2


# --------------------------------------------------------------- merge level


def test_one_bad_line_does_not_take_the_good_ai_lines_with_it() -> None:
    lines = (
        {"description": "Synthetic item A", **_GOOD},
        {"description": "Synthetic item B", "quantity": "2", "rate": "50.00", "amount": "100.00"},
        {"description": "Synthetic item C", "quantity": "3", "rate": "10.00", "amount": "99.00"},
    )
    check = _check(_reading({}, lines))
    assert _line_marks(check) == [(), (), ("line_arithmetic",)]
    result = merge_readings(_ocr(), check)
    assert [line.description.value for line in result.document.lines if line.description] == [
        "Synthetic item A",
        "Synthetic item B",
    ]


def test_percent_discount_line_survives_the_merge() -> None:
    check = _check(_reading(_TOTALS, (_PCT_LINE,)))
    result = merge_readings(_ocr(), check)
    assert len(result.document.lines) == 1
    discount = result.document.lines[0].discount
    assert discount is not None and discount.value == Decimal("5.000")
