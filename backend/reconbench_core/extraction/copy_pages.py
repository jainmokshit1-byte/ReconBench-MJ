"""Which pages of a scan are a printed duplicate copy of an earlier page.

A scan often holds the same invoice twice (original and duplicate copy). Both the AI
reading and the rules reading take the goods lines page by page, so a copy would double
the invoice's quantity. One decision serves both readers: a later page is a copy only
when every condition below holds; in any doubt its lines stay, so a person sees the
doubled quantity instead of a risky silent drop.

* identity: the same document number was read on both pages (one reading per page), and
  every other identity value (date, grand total) read on both pages is equal;
* lines: the later page has the same multiset of lines as the earlier page (equal
  quantity, rate and amount, an amount or a rate present, no contradicting HSN, no
  contradicting description);
* totals: no total read reaches twice the earlier page's line amounts, and one taxable
  total read equals their sum (within Rs 1); with only grand totals read, one must be
  at least their sum (a really repeated row gives twice or more). With no total read
  identity and the equal line set decide.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from difflib import SequenceMatcher

_DESCRIPTION_RATIO = 0.85
_TOLERANCE = Decimal("1")
_NON_ALNUM = re.compile(r"[^0-9A-Z]")


def fold(value: object) -> str:
    return _NON_ALNUM.sub("", str(value).upper())


@dataclass(frozen=True, slots=True)
class CopyLine:
    page: int
    quantity: Decimal | None
    rate: Decimal | None
    amount: Decimal | None
    hsn: str | None = None
    description: str | None = None


def _text(value: str | None) -> str:
    return " ".join((value or "").upper().split())


def _same_text(left: str | None, right: str | None) -> bool:
    if not _text(left) or not _text(right):
        return True  # one side did not read it: nothing contradicts
    first, second = _text(left), _text(right)
    return first == second or SequenceMatcher(None, first, second).ratio() >= _DESCRIPTION_RATIO


def _same_line(left: CopyLine, right: CopyLine) -> bool:
    if (left.quantity, left.rate, left.amount) != (right.quantity, right.rate, right.amount):
        return False
    if left.amount is None and left.rate is None:
        return False
    if left.hsn and right.hsn and fold(left.hsn) != fold(right.hsn):
        return False
    return _same_text(left.description, right.description)


def _same_line_set(left: Sequence[CopyLine], right: Sequence[CopyLine]) -> bool:
    if not left or len(left) != len(right):
        return False
    unused = list(right)
    for line in left:
        found = next((item for item in unused if _same_line(line, item)), None)
        if found is None:
            return False
        unused.remove(found)
    return True


def _same_identity(
    identity: Mapping[int, Mapping[str, frozenset[str]]], earlier: int, later: int
) -> bool:
    first, second = identity.get(earlier, {}), identity.get(later, {})
    # One reading per page: a page that read two different numbers is not a clear copy.
    if any(len(values) != 1 for values in (*first.values(), *second.values())):
        return False
    if "doc_no" not in first or "doc_no" not in second:
        return False
    return all(first[name] == second[name] for name in first.keys() & second.keys())


def _totals_close(
    lines: Sequence[CopyLine], taxable: Collection[Decimal], grand: Collection[Decimal]
) -> bool:
    amounts = [line.amount for line in lines]
    if any(amount is None for amount in amounts):
        return not (taxable or grand)
    line_sum = sum((a for a in amounts if a is not None), Decimal("0"))
    # A really repeated row puts every total at twice the earlier page's lines or more,
    # so no total read may reach that. A reader may also place a second, wrong value
    # under the taxable label (the grand total, say); one taxable value closing to the
    # lines is then enough, as long as no total contradicts the copy.
    if any(value >= 2 * line_sum - _TOLERANCE for value in (*taxable, *grand)):
        return False
    if taxable:
        return any(abs(value - line_sum) <= _TOLERANCE for value in taxable)
    if grand:
        # The rules reader offers several grand-total candidates (tax amounts among
        # them); one must fit a total of these lines plus tax, below twice the lines.
        return any(value >= line_sum - _TOLERANCE for value in grand)
    return True


def copy_pages(
    lines: Sequence[CopyLine],
    identity: Mapping[int, Mapping[str, frozenset[str]]],
    *,
    taxable: Collection[Decimal] = (),
    grand: Collection[Decimal] = (),
) -> set[int]:
    """Page numbers whose lines are a duplicate copy of an earlier kept page.

    ``identity`` maps a page to its folded identity readings (``doc_no`` required, any
    others such as ``doc_date`` and ``grand_total`` compared when both pages have them).
    ``taxable`` and ``grand`` are the printed totals read for the document."""

    by_page: dict[int, list[CopyLine]] = {}
    for line in lines:
        by_page.setdefault(line.page, []).append(line)
    skipped: set[int] = set()
    for page in sorted(by_page):
        for earlier in sorted(number for number in by_page if number < page):
            if earlier in skipped:
                continue
            if (
                _same_line_set(by_page[page], by_page[earlier])
                and _same_identity(identity, earlier, page)
                and _totals_close(by_page[earlier], taxable, grand)
            ):
                skipped.add(page)
                break
    return skipped


__all__ = ["CopyLine", "copy_pages", "fold"]
