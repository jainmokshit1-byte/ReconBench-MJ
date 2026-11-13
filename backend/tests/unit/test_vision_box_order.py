"""Box order of per-page answers (D130 follow-up): asked as yx, often answered x-first.

The company model is asked for ``[ymin, xmin, ymax, xmax]`` but often answers
``[xmin, ymin, xmax, ymax]``. Each page answer that clearly came x-first is turned to yx
when the pages are merged, so every later use of a box (crop re-read, mask check,
highlight) looks at the printed place. Synthetic answers only.
"""

from __future__ import annotations

import json
from typing import Any

from reconbench_app.ai.vision import merge_page_answers

# Printed places as yx: three header values and one table row, all wider than tall.
_YX = {
    "doc_no": [30, 540, 60, 690],
    "doc_date": [70, 540, 95, 660],
    "grand_total": [900, 700, 930, 880],
}
_ROW_YX = [400, 50, 430, 950]
_STAMP_YX = [600, 100, 800, 250]  # taller than wide: a stamp has any shape


def _xy(box: list[int]) -> list[int]:
    return [box[1], box[0], box[3], box[2]]


def _answer(page: int, *, x_first: bool, fields: dict[str, list[int]] | None = None) -> str:
    def order(box: list[int]) -> list[int]:
        return _xy(box) if x_first else box

    return json.dumps(
        {
            "doc_kind": "invoice",
            "pages": [{"page": page, "kind": "invoice", "title": ""}],
            "fields": [
                {"name": name, "text": "X", "page": page, "box_2d": order(box), "label": ""}
                for name, box in (_YX if fields is None else fields).items()
            ],
            "lines": [{"page": page, "box_2d": order(_ROW_YX), "description": "Item"}]
            if fields is None
            else [],
            "annotations": [
                {
                    "kind": "stamp",
                    "text": "PAID",
                    "looks_like": "other",
                    "page": page,
                    "box_2d": order(_STAMP_YX),
                }
            ],
            "unreadable": [],
        }
    )


def _boxes(merged: dict[str, Any], page: int) -> dict[str, list[int]]:
    found = {item["name"]: item["box_2d"] for item in merged["fields"] if item["page"] == page}
    for item in merged["lines"]:
        if item["page"] == page:
            found["row"] = item["box_2d"]
    for item in merged["annotations"]:
        if item["page"] == page:
            found["stamp"] = item["box_2d"]
    return found


_EXPECTED = {**_YX, "row": _ROW_YX, "stamp": _STAMP_YX}


def test_a_page_answered_x_first_is_turned_to_yx_with_every_box_on_it() -> None:
    merged = json.loads(merge_page_answers([_answer(1, x_first=True)], pages=[1]))
    # The stamp did not vote (it is taller than wide) but is turned with its page.
    assert _boxes(merged, 1) == _EXPECTED


def test_a_page_answered_as_asked_is_left_alone() -> None:
    merged = json.loads(merge_page_answers([_answer(1, x_first=False)], pages=[1]))
    assert _boxes(merged, 1) == _EXPECTED


def test_each_page_is_decided_on_its_own() -> None:
    texts = [_answer(1, x_first=True), _answer(2, x_first=False)]
    merged = json.loads(merge_page_answers(texts, pages=[1, 2]))
    assert _boxes(merged, 1) == _EXPECTED
    assert _boxes(merged, 2) == _EXPECTED


def test_too_few_boxes_or_square_values_keep_the_order_asked_for() -> None:
    two = {"doc_no": _xy(_YX["doc_no"]), "doc_date": _xy(_YX["doc_date"])}
    merged = json.loads(merge_page_answers([_answer(1, x_first=False, fields=two)], pages=[1]))
    assert _boxes(merged, 1)["doc_no"] == two["doc_no"]

    square = {f"extra_{n}": [100 * n, 100, 100 * n + 30, 135] for n in range(1, 5)}
    merged = json.loads(merge_page_answers([_answer(1, x_first=False, fields=square)], pages=[1]))
    assert _boxes(merged, 1)["extra_1"] == square["extra_1"]


def test_a_reader_asked_for_x_first_boxes_is_not_touched() -> None:
    text = _answer(1, x_first=True)
    merged = json.loads(merge_page_answers([text], pages=[1], box_order="xy"))
    assert _boxes(merged, 1) == {name: _xy(box) for name, box in _EXPECTED.items()}
