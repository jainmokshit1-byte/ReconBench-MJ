"""Rows of an item table that are not goods: a group/subtotal row and a bank-account row.

One decision serves both readers (the AI reading and the rules/OCR reading), like
``copy_pages``. It takes plain line tuples and the header numbers that were read (each
may have several candidates). Every rule is tight; in any doubt the row stays, so a person
sees it instead of a risky silent drop.

* subtotal row: no quantity and no rate; at least two other lines with quantity, rate and
  amount (and no line with quantity and rate but no amount); its amount equals (Rs 1) their
  sum, their sum plus the read taxes, or a read grand total that those lines explain (sum
  x (1 + a GST rate), or sum + read taxes);
* bank row: no quantity, rate or HSN, bank-account words in the description, an amount,
  and an amount the totals do not need: the other lines alone close a read taxable total,
  or the amount equals a read tax amount or round-off (and adding it to the other lines
  does not close the taxable total instead).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from decimal import Decimal

TOLERANCE = Decimal("1")
_EXACT = Decimal("0.01")
_GST_RATES = tuple(Decimal(rate) for rate in (5, 12, 18, 28))

# A bank/payment block or a totals row read as an item line (no quantity, no rate).
BANK_TEXT = re.compile(
    r"\b(BANK|IFSC|A\s*/?\s*C\s*NO|ACCOUNT\s*(?:NO|NUMBER)|BRANCH|UPI|SWIFT)\b", re.IGNORECASE
)
# A totals phrase after the item's own words; the tail must be only totals words, charge
# words, brackets and numbers (an item name such as "Total Station Kit" is never cut).
_TOTALS_TAIL = re.compile(
    r"\s+(?=(?:ROUND\s*OFF|ROUNDED\s*OFF|GROSS\s+TOTAL|GRAND\s+TOTAL|TOTAL|AMOUNT\s+IN\s+WORDS)\b)",
    re.IGNORECASE,
)
_TOTALS_WORDS = frozenset(
    {"ROUND", "ROUNDED", "OFF", "ROUNDOFF", "GROSS", "GRAND", "SUB", "TOTAL", "TAXABLE", "VALUE"}
)
# Charge words may follow a totals phrase in a merged tail ("Round Off(P) Freight"); they
# are only allowed after the totals phrase, never in the item's own words.
_TAIL_CHARGE_WORDS = frozenset(
    {"FREIGHT", "PACKING", "INSURANCE", "HANDLING", "DISCOUNT", "CHARGE", "CHARGES"}
)


@dataclass(frozen=True, slots=True)
class JunkLine:
    quantity: Decimal | None
    rate: Decimal | None
    amount: Decimal | None
    hsn: str | None = None
    description: str | None = None


def strip_totals_tail(text: str) -> str | None:
    """The description without a trailing totals phrase, or None when nothing is cut."""
    for match in _TOTALS_TAIL.finditer(text):
        head, tail = text[: match.start()].rstrip(), text[match.end() :]
        if not head:
            continue
        if re.match(r"(?i)amount\s+in\s+words\b", tail):
            return head
        words = re.findall(r"[A-Za-z]+|\d+(?:[.,]\d+)*", tail)
        if all(
            word.upper() in _TOTALS_WORDS
            or word.upper() in _TAIL_CHARGE_WORDS
            or word[0].isdigit()
            or word.upper() == "P"
            for word in words
        ):
            return head
    return None


def closes(quantity: Decimal | None, rate: Decimal | None, amount: Decimal | None) -> bool:
    """Quantity x rate equals the amount within Rs 1 (all three read), the rate taken as
    printed or as a GST-inclusive rate (5, 12, 18 or 28%) over a pre-tax amount."""
    if quantity is None or rate is None or amount is None:
        return False
    gross = quantity * rate
    return abs(gross - amount) <= TOLERANCE or any(
        abs(gross / (1 + gst / 100) - amount) <= TOLERANCE for gst in _GST_RATES
    )


def _bare(line: JunkLine) -> bool:
    return line.quantity is None and line.rate is None


def junk_rows(
    lines: Sequence[JunkLine],
    *,
    taxable: Collection[Decimal] = (),
    tax_amounts: Collection[Decimal] = (),
    tax_totals: Collection[Decimal] = (),
    round_off: Collection[Decimal] = (),
    grand: Collection[Decimal] = (),
) -> dict[int, str]:
    """Index of each junk line mapped to ``"subtotal"`` or ``"bank"``.

    ``tax_amounts`` are the single tax amounts read (CGST, SGST, IGST); ``tax_totals`` the
    possible sums of the taxes of the invoice."""

    junk: dict[int, str] = {}
    with_qty_rate = [
        i for i, line in enumerate(lines) if line.quantity is not None and line.rate is not None
    ]
    priced = [i for i in with_qty_rate if lines[i].amount is not None]
    if len(priced) >= 2 and len(priced) == len(with_qty_rate):
        total = sum((lines[i].amount or Decimal("0") for i in priced), Decimal("0"))
        explained = [total, *(total + tax for tax in tax_totals if tax)]
        for i, line in enumerate(lines):
            amount = line.amount
            if amount is None or not _bare(line):
                continue
            hit = any(abs(amount - value) <= TOLERANCE for value in explained)
            if not hit:
                hit = any(
                    abs(amount - value) <= TOLERANCE
                    and total < value
                    and (
                        any(
                            abs(total * (1 + rate / 100) - value) <= TOLERANCE
                            for rate in _GST_RATES
                        )
                        or any(abs(total + tax - value) <= TOLERANCE for tax in tax_totals)
                    )
                    for value in grand
                )
            if hit:
                junk[i] = "subtotal"

    banks = [
        i
        for i, line in enumerate(lines)
        if i not in junk
        and _bare(line)
        and line.amount is not None
        and line.hsn is None
        and line.description is not None
        and BANK_TEXT.search(line.description)
    ]
    if banks:
        rest = [line.amount for i, line in enumerate(lines) if i not in junk and i not in banks]
        known = [value for value in rest if value is not None]
        all_read = bool(rest) and len(known) == len(rest)
        rest_sum = sum(known, Decimal("0"))
        others_close = all_read and any(abs(rest_sum - value) <= TOLERANCE for value in taxable)
        elsewhere = [*tax_amounts, *round_off]
        for i in banks:
            amount = lines[i].amount
            if amount is None:
                continue
            needed = all_read and any(
                abs(rest_sum + amount - value) <= TOLERANCE for value in taxable
            )
            if others_close or (
                not needed and any(abs(amount - value) <= _EXACT for value in elsewhere)
            ):
                junk[i] = "bank"
    return junk
