"""Second look at numbers that pen ink crossed on a scanned page.

Staff tick, slash and underline printed figures by pen. Where a stroke crosses a number,
the page reading returns junk for its first digits. Small strips around such numbers are
read again, as one line at 2x, twice: as they are, and as their print layer (ink whose
core is about as dark as the page's own print; ballpoint ink is lighter at its core than
toner). A re-read word replaces page words only under strict rules, see ``word_swaps``.

A repaired word never counts as confidently read: its confidence stays below
``SUSPECT_CONF``, so only arithmetic or a person can confirm the value it carries.

Strips come from two triggers:
  - a word read with low confidence that holds a digit or touches a word with a digit;
  - ink no word explains (after grid-line removal) touching a word with a digit.
All strips of a page are read with two Tesseract calls (raw and print layer, stacked).
Measured on 27 owner-labelled scans (lab, 16 Nov 2026): 8 printed values more read
correctly, 1 document number read worse (a letter/digit look-alike, still flagged).
"""

from __future__ import annotations

import csv
import io
import os
import subprocess
import tempfile
from dataclasses import replace

import numpy as np
from PIL import Image
from reconbench_core.extraction.layout import PageLayout, Word
from scipy import ndimage  # type: ignore[import-untyped]

INK = 185
SUSPECT_CONF = 80
GAIN = 10
SWAP_GAIN = 30
POOR_CONF = 60
CAP = SUSPECT_CONF - 1
_TIMEOUT_SECONDS = 120

ReadWord = tuple[str, int, int, int, int, int]
Box = tuple[int, int, int, int]


def print_level(gray: np.ndarray, words: tuple[Word, ...]) -> float | None:
    """Gray level of the page's print: median over confidently read words of their
    25th-percentile ink value. ``None`` when fewer than five such words exist."""

    levels = []
    for word in words:
        if word.conf < 90 or len(word.text) < 3:
            continue
        ink = gray[word.y0 : word.y1, word.x0 : word.x1]
        ink = ink[ink < INK]
        if ink.size >= 30:
            levels.append(float(np.percentile(ink, 25)))
    return float(np.median(levels)) if len(levels) >= 5 else None


def print_layer(crop: np.ndarray, level: float, text_height: int) -> np.ndarray:
    """``crop`` with ink much lighter than the print removed; dots and commas kept."""

    ink = crop < INK
    threshold = max(40.0, min(110.0, level + 15.0))
    keep = crop < threshold
    for _ in range(2):
        keep = ndimage.binary_dilation(keep) & ink
    labels, count = ndimage.label(ink)
    if count:
        small = max(3, int(text_height * 0.35))
        for index, found in enumerate(ndimage.find_objects(labels), start=1):
            if found is None:
                continue
            rows, cols = found
            if rows.stop - rows.start <= small and cols.stop - cols.start <= small:
                keep[found] |= labels[found] == index
    return np.where(keep, crop, 255).astype(np.uint8)


def _tesseract_tsv(path: str, languages: tuple[str, ...]) -> str:
    completed = subprocess.run(  # noqa: S603 - fixed binary, controlled arguments
        ["tesseract", path, "-", "--psm", "6", "-l", "+".join(languages), "tsv"],
        capture_output=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )
    return completed.stdout.decode("utf-8", "replace")


def read_stack(strips: list[np.ndarray], languages: tuple[str, ...]) -> list[list[ReadWord]]:
    """Read many strips with one call: stacked at 2x with white gaps. Each word goes back
    to the strip its centre falls in, in that strip's coordinates."""

    if not strips:
        return []
    width = max(strip.shape[1] for strip in strips)
    gap = max(40, max(strip.shape[0] for strip in strips))
    offsets: list[int] = []
    y = gap
    for strip in strips:
        offsets.append(y)
        y += strip.shape[0] + gap
    canvas = np.full((y, width + 2 * gap), 255, np.uint8)
    for strip, top in zip(strips, offsets, strict=True):
        canvas[top : top + strip.shape[0], gap : gap + strip.shape[1]] = strip
    image = Image.fromarray(canvas)
    image = image.resize((image.width * 2, image.height * 2), Image.Resampling.LANCZOS)
    with tempfile.TemporaryDirectory(prefix="reconbench-pen-") as directory:
        path = os.path.join(directory, "stack.png")
        image.save(path)
        try:
            tsv = _tesseract_tsv(path, languages)
        except subprocess.TimeoutExpired:
            return [[] for _ in strips]
    found: list[list[ReadWord]] = [[] for _ in strips]
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        text = (row.get("text") or "").strip()
        if row.get("level") != "5" or not text:
            continue
        left, top = int(row["left"]) // 2, int(row["top"]) // 2
        right, bottom = left + int(row["width"]) // 2, top + int(row["height"]) // 2
        centre = (top + bottom) / 2
        for index, (strip, start) in enumerate(zip(strips, offsets, strict=True)):
            if start <= centre < start + strip.shape[0]:
                conf = max(0, min(100, round(float(row["conf"]))))
                found[index].append(
                    (text, left - gap, top - start, right - gap, bottom - start, conf)
                )
                break
    return found


def _has_digit(text: str) -> bool:
    return any(char.isdigit() for char in text)


def _digits(text: str) -> str:
    return "".join(char for char in text if char.isdigit())


def _punctuation_to_letter(old: str, new: str) -> bool:
    """True when ``new`` is ``old`` with a separator (/ - .) turned into a letter or digit,
    as in "SCPL/26" re-read as "SCPLI26": a document-number separator lost."""

    old, new = "".join(old.split()), "".join(new.split())
    if len(old) != len(new):
        return False
    return any(a in "/-." and b.isalnum() for a, b in zip(old, new, strict=True))


def _same_line(a: Word, b: Word) -> bool:
    return min(a.y1, b.y1) - max(a.y0, b.y0) >= 0.4 * min(a.y1 - a.y0, b.y1 - b.y0)


def _gap(a: Word, b: Word) -> int:
    return max(a.x0 - b.x1, b.x0 - a.x1, 0)


def _x_overlap(a: Word, b: Word) -> bool:
    shared = min(a.x1, b.x1) - max(a.x0, b.x0)
    return shared > 0.3 * min(a.x1 - a.x0, b.x1 - b.x0)


def _mean_conf(words: list[Word]) -> float:
    chars = sum(len(word.text) for word in words)
    return sum(len(word.text) * word.conf for word in words) / chars if chars else 0.0


def _merge(boxes: list[Box]) -> list[Box]:
    merged: list[list[int]] = []
    for box in sorted(boxes):
        for item in merged:
            if box[0] <= item[2] and item[0] <= box[2] and box[1] <= item[3] and item[1] <= box[3]:
                item[:] = [
                    min(item[0], box[0]),
                    min(item[1], box[1]),
                    max(item[2], box[2]),
                    max(item[3], box[3]),
                ]
                break
        else:
            merged.append(list(box))
    return [(a, b, c, d) for a, b, c, d in merged]


def suspect_strips(words: tuple[Word, ...], cleaned: np.ndarray, height: int) -> list[Box]:
    boxes: list[Box] = []
    for word in words:
        if word.conf >= SUSPECT_CONF:
            continue
        near = [
            o for o in words if o is not word and _same_line(o, word) and _gap(o, word) <= height
        ]
        if _has_digit(word.text) or any(_has_digit(o.text) for o in near):
            group = [word, *(o for o in near if _has_digit(o.text) or o.conf < SUSPECT_CONF)]
            boxes.append(
                (
                    min(g.x0 for g in group),
                    min(g.y0 for g in group),
                    max(g.x1 for g in group),
                    max(g.y1 for g in group),
                )
            )
    covered = np.zeros(cleaned.shape, bool)
    for word in words:
        covered[max(0, word.y0 - 2) : word.y1 + 2, max(0, word.x0 - 2) : word.x1 + 2] = True
    labels, count = ndimage.label((cleaned < INK) & ~covered)
    if count:
        for index, found in enumerate(ndimage.find_objects(labels), start=1):
            if found is None:
                continue
            rows, cols = found
            if (labels[found] == index).sum() < 40 or max(
                rows.stop - rows.start, cols.stop - cols.start
            ) < 0.5 * height:
                continue
            for word in words:
                if not _has_digit(word.text):
                    continue
                overlap_y = min(rows.stop, word.y1) - max(rows.start, word.y0) > 0
                close_x = max(word.x0 - cols.stop, cols.start - word.x1, 0) <= 0.6 * height
                if overlap_y and close_x:
                    boxes.append(
                        (min(cols.start, word.x0), word.y0, max(cols.stop, word.x1), word.y1)
                    )
    return _merge(boxes)


def word_swaps(old: list[Word], fresh: list[Word]) -> tuple[list[Word], list[Word]]:
    """Page words to drop and re-read words to add, word by word.

    - A page word read with confidence >= SUSPECT_CONF is never touched; a re-read word
      overlapping one is ignored.
    - A re-read word replaces the weak page words it overlaps only when it beats their
      mean confidence by GAIN, reads at least as many digits, changes only letters or
      punctuation when the page read was poor (< POOR_CONF), and swaps digits only with
      a SWAP_GAIN margin. Where the page read nothing, it is added only when it holds a
      digit and scores at least 60.
    - Added words are capped at CAP: a strip read alone at 2x scores higher than the page
      read, right or wrong.
    """

    protected = [w for w in old if w.conf >= SUSPECT_CONF]
    weak = [w for w in old if w.conf < SUSPECT_CONF]
    removed: list[Word] = []
    added: list[Word] = []
    for word in fresh:
        if any(_x_overlap(word, p) for p in protected):
            continue
        covered = [w for w in weak if _x_overlap(word, w)]
        if covered:
            old_conf = _mean_conf(covered)
            if word.conf < old_conf + GAIN:
                continue
            old_digits = "".join(_digits(w.text) for w in covered)
            new_digits = _digits(word.text)
            if len(new_digits) < len(old_digits):
                continue
            if old_digits and new_digits == old_digits and old_conf >= POOR_CONF:
                continue
            if _punctuation_to_letter(" ".join(w.text for w in covered), word.text):
                continue
            if (
                old_digits
                and len(new_digits) == len(old_digits)
                and new_digits != old_digits
                and word.conf < old_conf + SWAP_GAIN
            ):
                continue
        elif not (_has_digit(word.text) and word.conf >= 60):
            continue
        removed.extend(w for w in covered if w not in removed)
        added.append(replace(word, conf=min(word.conf, CAP)))
    return removed, added


def repair_words(
    words: tuple[Word, ...],
    gray: np.ndarray,
    cleaned: np.ndarray,
    languages: tuple[str, ...],
) -> tuple[Word, ...]:
    """``words`` with pen-crossed numbers read again (see module docstring)."""

    heights = sorted(w.y1 - w.y0 for w in words if w.conf >= SUSPECT_CONF)
    if not heights:
        return words
    height = heights[len(heights) // 2]
    regions: list[Box] = []
    for x0, y0, x1, y1 in suspect_strips(words, cleaned, height):
        pad_x, pad_y = int(0.4 * height), int(0.3 * height)
        regions.append(
            (
                max(0, x0 - pad_x),
                max(0, y0 - pad_y),
                min(gray.shape[1], x1 + pad_x),
                min(gray.shape[0], y1 + pad_y),
            )
        )
    if not regions:
        return words
    crops = [cleaned[y0:y1, x0:x1] for x0, y0, x1, y1 in regions]
    level = print_level(gray, words)
    raw_reads = read_stack(crops, languages)
    print_reads = (
        read_stack([print_layer(c, level, height) for c in crops], languages)
        if level is not None
        else []
    )
    result = list(words)
    for index, (x0, y0, x1, y1) in enumerate(regions):
        inside = [
            w for w in result if x0 <= (w.x0 + w.x1) / 2 <= x1 and y0 <= (w.y0 + w.y1) / 2 <= y1
        ]
        options = [raw_reads[index]] + ([print_reads[index]] if print_reads else [])
        fresh = [
            Word(text=t, x0=x0 + a, y0=y0 + b, x1=x0 + c, y1=y0 + d, conf=conf)
            for t, a, b, c, d, conf in max(
                options, key=lambda read: _mean_conf([Word(r[0], 0, 0, 0, 0, r[5]) for r in read])
            )
        ]
        removed, added = word_swaps(inside, fresh)
        if added:
            result = [w for w in result if w not in removed] + added
    result.sort(key=lambda w: (w.y0, w.x0))
    return tuple(result)


def repair_layout(
    layout: PageLayout, gray: np.ndarray, cleaned: np.ndarray, languages: tuple[str, ...]
) -> PageLayout:
    return replace(layout, words=repair_words(layout.words, gray, cleaned, languages))


__all__ = ["print_layer", "print_level", "repair_layout", "repair_words", "word_swaps"]
