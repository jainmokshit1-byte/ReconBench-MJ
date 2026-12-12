"""Copies of one PO or GRN in the pool (D-030): an ERP voucher and a scan of the same paper.

Pure and deterministic. ``find_copies`` names the PO and GRN documents that are only a poorer
reading of a document the pool already holds, so linking and reconciliation can work with
the richer reading alone. It only ever names a copy when everything it can compare agrees;
any doubt (another vendor, number, date, line or total, two equally rich readings) keeps both
documents. It never reads or changes stored data: the caller decides what to do with a copy.

Lives in ``normalize`` so ``mapping`` and ``recon`` can both use it (siblings may not import
each other).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from reconbench_core.normalize.gstin import validate_gstin
from reconbench_core.normalize.text import canonicalize_document_number
from reconbench_core.schema import DocLine, DocType, Document, FieldOrigin, FieldValue

# A total or an amount is the same when it differs by no more than a rupee.
TOTAL_TOLERANCE = Decimal("1")
AMOUNT_TOLERANCE = Decimal("1")
# A rate is the same within half a percent of the richer reading (floor: one paisa).
RATE_TOLERANCE_PCT = Decimal("0.5")
RATE_TOLERANCE_FLOOR = Decimal("0.01")

_COPY_DOC_TYPES = frozenset({DocType.PO, DocType.GRN})
_QUANTITY_FIELDS = ("quantity", "received_qty", "accepted_qty", "rejected_qty")
_HEADER_FIELDS = (
    "doc_no",
    "doc_date",
    "vendor_name",
    "vendor_gstin",
    "taxable_total",
    "grand_total",
)


@dataclass(frozen=True)
class CopyCandidate:
    """One PO or GRN as the pool holds it."""

    document_id: UUID
    vendor_id: UUID | None
    document: Document


@dataclass(frozen=True)
class DocumentCopy:
    """``document_id`` is a poorer reading of ``copy_of_id``; ``reason`` says why."""

    document_id: UUID
    copy_of_id: UUID
    reason: str

    @property
    def detail(self) -> str:
        """The stable text stored with the document so a person can see why it was set aside."""

        return f"duplicate_of:{self.copy_of_id}; {self.reason}"


def _value(field: FieldValue[Any] | None) -> object | None:
    return field.value if field is not None else None


def _decimal(field: FieldValue[Any] | None) -> Decimal | None:
    value = _value(field)
    return value if isinstance(value, Decimal) else None


def _structured(document: Document) -> bool:
    """True for an ERP or Tally voucher: a header value that entered by import."""

    header = document.header
    return any(
        field is not None and field.origin is FieldOrigin.ERP_IMPORT
        for field in (getattr(header, name, None) for name in _HEADER_FIELDS)
    )


def _line_numbers(line: DocLine) -> bool:
    return any(
        _decimal(getattr(line, name)) is not None for name in (*_QUANTITY_FIELDS, "rate", "amount")
    )


def _richness(document: Document) -> tuple[bool, bool, bool]:
    return (
        _structured(document),
        any(_line_numbers(line) for line in document.lines),
        _decimal(document.header.grand_total) is not None,
    )


def _same_vendor(left: CopyCandidate, right: CopyCandidate) -> bool:
    left_gstin = _gstin_text(_value(left.document.header.vendor_gstin))
    right_gstin = _gstin_text(_value(right.document.header.vendor_gstin))
    if left.vendor_id is not None and right.vendor_id is not None:
        if left.vendor_id != right.vendor_id:
            return False
        # The same vendor record never overrules two different supplier GSTINs.
        return not (left_gstin and right_gstin and left_gstin != right_gstin)
    if not left_gstin or not right_gstin or left_gstin != right_gstin:
        return False
    return validate_gstin(left_gstin).is_valid


def _gstin_text(value: object | None) -> str:
    return validate_gstin(value).normalized if isinstance(value, str) else ""


def _dates_agree(left: Document, right: Document) -> bool:
    left_date = _value(left.header.doc_date)
    right_date = _value(right.header.doc_date)
    if left_date is None or right_date is None:
        return True
    return isinstance(left_date, date) and left_date == right_date


def _totals_agree(rich: Document, poor: Document) -> bool:
    for name in ("grand_total", "taxable_total"):
        read = _decimal(getattr(poor.header, name))
        if read is None:
            continue
        reference = _decimal(getattr(rich.header, name))
        if reference is None or abs(read - reference) > TOTAL_TOLERANCE:
            return False
    return True


def _line_matches(rich: DocLine, poor: DocLine) -> bool:
    compared = 0
    for name in _QUANTITY_FIELDS:
        left, right = _decimal(getattr(rich, name)), _decimal(getattr(poor, name))
        if left is None or right is None:
            continue
        if left != right:
            return False
        compared += 1
    rate_rich, rate_poor = _decimal(rich.rate), _decimal(poor.rate)
    if rate_rich is not None and rate_poor is not None:
        limit = max(RATE_TOLERANCE_FLOOR, abs(rate_rich) * RATE_TOLERANCE_PCT / Decimal("100"))
        if abs(rate_rich - rate_poor) > limit:
            return False
        compared += 1
    amount_rich, amount_poor = _decimal(rich.amount), _decimal(poor.amount)
    if amount_rich is not None and amount_poor is not None:
        if abs(amount_rich - amount_poor) > AMOUNT_TOLERANCE:
            return False
        compared += 1
    return compared > 0


def _lines_agree(rich: Document, poor: Document) -> bool:
    """Every line of the poorer reading is a different line of the richer one."""

    unused = list(rich.lines)
    for line in poor.lines:
        for position, candidate in enumerate(unused):
            if _line_matches(candidate, line):
                del unused[position]
                break
        else:
            return False
    return True


def _is_copy(rich: CopyCandidate, poor: CopyCandidate) -> bool:
    return (
        _same_vendor(rich, poor)
        and _dates_agree(rich.document, poor.document)
        and _totals_agree(rich.document, poor.document)
        and _lines_agree(rich.document, poor.document)
    )


def find_copies(
    candidates: Iterable[CopyCandidate],
    *,
    pinned: Collection[UUID] = (),
) -> dict[UUID, DocumentCopy]:
    """Return the documents that are a poorer copy of another one, by document ID.

    Two documents are copies only when they are the same type (PO or GRN), carry the same
    canonical document number, and share a vendor (same vendor record, or the same valid
    supplier GSTIN when a record is missing); their dates, totals and lines must not
    contradict, and one must be strictly richer: an imported ERP voucher beats a scan, else
    the one with line numbers and a total. Equally rich readings are both kept. ``pinned``
    documents (a person worked on them) are never set aside.
    """

    groups: dict[tuple[DocType, str], list[CopyCandidate]] = defaultdict(list)
    for item in candidates:
        doc_type = item.document.header.doc_type
        number = _value(item.document.header.doc_no)
        if doc_type not in _COPY_DOC_TYPES or not isinstance(number, str):
            continue
        canonical = canonicalize_document_number(number)
        if canonical:
            groups[(doc_type, canonical)].append(item)

    held: dict[UUID, DocumentCopy] = {}
    for (_, canonical), members in groups.items():
        if len(members) < 2:
            continue
        ranked = sorted(
            members,
            key=lambda item: (
                tuple(not flag for flag in _richness(item.document)),
                str(item.document_id),
            ),
        )
        keepers: list[CopyCandidate] = []
        for item in ranked:
            rank = _richness(item.document)
            keeper = next(
                (
                    other
                    for other in keepers
                    if _richness(other.document) > rank and _is_copy(other, item)
                ),
                None,
            )
            if keeper is None or item.document_id in pinned:
                keepers.append(item)
                continue
            held[item.document_id] = DocumentCopy(
                document_id=item.document_id,
                copy_of_id=keeper.document_id,
                reason=(
                    f"same {item.document.header.doc_type.value.upper()} number {canonical}, "
                    "same supplier, nothing in it differs; the richer reading is used"
                ),
            )
    return held
