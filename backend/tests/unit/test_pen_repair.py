"""Pen-crossed number repair: the swap rules that keep a re-read from doing harm."""

from __future__ import annotations

import numpy as np
from reconbench_app.extraction.pen_repair import CAP, print_layer, word_swaps
from reconbench_core.extraction.layout import Word


def _w(text: str, x0: int, conf: int, width: int = 100) -> Word:
    return Word(text=text, x0=x0, y0=100, x1=x0 + width, y1=130, conf=conf)


def test_junk_from_a_tick_is_replaced_and_capped_below_trust() -> None:
    old = [_w("yr", 0, 32, 40), _w("953212", 45, 54)]
    fresh = [_w("14,953.12", 0, 92, 150)]
    removed, added = word_swaps(old, fresh)
    assert {w.text for w in removed} == {"yr", "953212"}
    assert [w.text for w in added] == ["14,953.12"]
    assert added[0].conf == CAP < 80


def test_confident_page_word_is_never_touched() -> None:
    old = [_w("PALO", 0, 97)]
    removed, added = word_swaps(old, [_w("ALTA", 0, 99)])
    assert (removed, added) == ([], [])


def test_re_read_that_loses_digits_is_refused() -> None:
    old = [_w("4,956.00", 0, 60)]
    removed, added = word_swaps(old, [_w("(78", 0, 95)])
    assert (removed, added) == ([], [])


def test_digit_swap_needs_a_wide_margin() -> None:
    old = [_w("1", 0, 50, 20)]
    assert word_swaps(old, [_w("4", 0, 75, 20)]) == ([], [])
    removed, added = word_swaps(old, [_w("4", 0, 85, 20)])
    assert [w.text for w in added] == ["4"]
    assert [w.text for w in removed] == ["1"]


def test_same_digits_change_only_when_the_page_read_was_poor() -> None:
    fair = [_w("ABC/26-27/02599", 0, 65, 300)]
    assert word_swaps(fair, [_w("ABCI26-27/02599", 0, 90, 300)]) == ([], [])
    poor = [_w("3,150,000", 0, 40)]
    removed, added = word_swaps(poor, [_w("3,150.000", 0, 70)])
    assert [w.text for w in added] == ["3,150.000"]
    assert removed == poor


def test_new_word_where_page_read_nothing_needs_a_digit() -> None:
    assert word_swaps([], [_w("EA", 0, 95)]) == ([], [])
    assert [w.text for w in word_swaps([], [_w("2", 0, 70, 20)])[1]] == ["2"]
    assert word_swaps([], [_w("2", 0, 50, 20)]) == ([], [])


def test_print_layer_drops_light_pen_stroke_and_keeps_print_and_dots() -> None:
    crop = np.full((60, 200), 255, np.uint8)
    crop[20:40, 50:54] = 30  # printed stroke, toner-dark
    crop[20:40, 60:64] = 30
    crop[37:40, 70:73] = 120  # decimal point: small and light, must stay
    for i in range(50):  # long diagonal ballpoint stroke, lighter at its core
        crop[5 + i, 10 + i : 13 + i] = 90
    out = print_layer(crop, level=30.0, text_height=20)
    assert (out[20:40, 50:54] == 30).all()
    assert (out[37:40, 70:73] == 120).all()
    assert (out[5:55, 10:45] == 255).all()


def test_separator_is_never_re_read_as_a_letter() -> None:
    old = [_w("ABCD/26-27/02599", 0, 24, 300)]
    assert word_swaps(old, [_w("ABCDI26-27/02599", 0, 70, 300)]) == ([], [])
