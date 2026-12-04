"""Shared trust rules for the values a reconciliation proof reads (D-024 part T).

Pure and deterministic. ``untrusted_proof_fields`` names the values of a PO or GRN that
may not serve as an independent source; the look-alike helpers give one definition of
"a character an OCR or AI reader confuses with a digit" for the duplicate check and for
the proof rules built on top of it.

Lives in ``normalize`` and not in ``schema``: the look-alike key needs
``canonicalize_document_number``, and ``schema`` is the lowest layer (it may not import
``normalize``). ``mapping`` and ``recon`` may both import ``normalize``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, Literal

from reconbench_core.normalize.text import canonicalize_document_number
from reconbench_core.schema import (
    DocLine,
    Document,
    FieldOrigin,
    FieldSource,
    FieldValue,
    FieldVerification,
    POHeader,
    POStatus,
    ReasonCode,
)

ProofRole = Literal["po", "grn"]

# Evidence suffix of a link the linker promoted to AUTO because a handwritten PO or GRN number
# and the invoice's content agree (D-024 B3h). The reconciliation snapshot carries it as a flag.
HANDWRITTEN_CONTENT_EVIDENCE = "handwritten number and content agree (D-024 B3h)"
# Evidence suffix of a link pair the linker promoted to AUTO because the invoice's handwritten
# PO and GRN numbers, its verified GSTIN and total, and the GRN's own PO reference agree (D-021).
HANDWRITTEN_CROSS_EVIDENCE = "three-way handwritten agreement (D-021)"


def handwritten_link_proved(evidence: str | None) -> bool:
    """The linker proved a handwritten link without a person: D-024 B3h or D-021 (D-025).

    Read only for an AUTO link; a suggested link with either marker is never proved.
    """

    text = evidence or ""
    return HANDWRITTEN_CONTENT_EVIDENCE in text or HANDWRITTEN_CROSS_EVIDENCE in text


# Letters read for digits: the duplicate check's fold table, unchanged.
_LOOKALIKE_FOLD = str.maketrans(
    {"O": "0", "I": "1", "L": "1", "|": "1", "S": "5", "B": "8", "Z": "2"}
)
_LOOKALIKE_NEXT_TO_DIGIT = re.compile(r"[OILSBZ|](?=\d)|(?<=\d)[OILSBZ|]", re.IGNORECASE)

_HEADER_FIELDS: dict[str, tuple[str, ...]] = {
    "po": ("doc_no", "doc_date", "vendor_gstin"),
    "grn": ("doc_no", "doc_date", "vendor_gstin", "po_refs"),
}
_PO_LINE_FIELDS = ("description", "quantity", "rate", "uom")
# ``review_fields`` names the supplier by "vendor" as well as "vendor_gstin" (qr.py).
_REVIEW_ALIASES = {"vendor": "vendor_gstin"}


def lookalike_key(text: str) -> str:
    """The duplicate-check key: look-alike letters folded to digits, then canonicalised."""

    return canonicalize_document_number(text.upper().translate(_LOOKALIKE_FOLD))


def has_lookalike(text: str) -> bool:
    """A look-alike letter (O I L | S B Z) directly before or after a digit.

    Letters in a prefix such as ``INV-123`` or ``GRN/BCSL/25-26/08-119`` touch no digit.
    """

    return _LOOKALIKE_NEXT_TO_DIGIT.search(text) is not None


def read_by_ai(field: FieldValue[object]) -> bool:
    """Its origin or its source says AI (PD-2a)."""

    return field.origin is FieldOrigin.AI or field.source is FieldSource.AI


def checked_by_a_person(field: FieldValue[object]) -> bool:
    """A value a person verified, or typed in as a correction (PD-2b), or a value read by
    AI that the system verified because the OCR reading of the same file read the same
    (D-016: two independent readers agree)."""

    return (
        field.verification is FieldVerification.USER
        or (field.source is FieldSource.MANUAL and not read_by_ai(field))
        or (field.verification is FieldVerification.SYSTEM_CHECK and read_by_ai(field))
    )


def page_split_unconfirmed(document: Document) -> bool:
    """The document came from a proposed split that no person has accepted yet."""

    marker = document.header.extras.get("page_split")
    return isinstance(marker, dict) and marker.get("state") != "confirmed"


def _missing(field: FieldValue[Any] | None) -> bool:
    return field is None or field.value in (None, "", ())


def _untrusted(field: FieldValue[Any] | None) -> bool:
    return _missing(field) or (
        field is not None and read_by_ai(field) and not checked_by_a_person(field)
    )


def _grn_quantity_fields(line: DocLine) -> tuple[str, ...]:
    """The quantity values the ledger reads: accepted, else received (less rejected)."""

    if line.accepted_qty is not None:
        return ("accepted_qty",)
    if line.rejected_qty is not None and not _missing(line.rejected_qty):
        return ("received_qty", "rejected_qty")
    return ("received_qty",)


def untrusted_proof_fields(
    document: Document, *, role: ProofRole, used_line_nos: Iterable[int]
) -> tuple[str, ...]:
    """Values of a PO or GRN the proof reads that cannot be trusted, named readably.

    A value is untrusted when it is missing, listed in the document's review fields
    (``header.extras["review_fields"]``), or read by AI and not checked by a person or the
    system. An unconfirmed page split and a file without a text layer taint the whole
    document. A missing PO status counts as open; it is untrusted only when closed or
    cancelled. Taxes, totals, vendor name, addresses and ``GST_TYPE_MISMATCH`` are never
    considered.
    """

    if role not in _HEADER_FIELDS:
        raise ValueError(f"no proof rules for role {role!r}")
    header = document.header
    raw_review = header.extras.get("review_fields", ())
    review = {
        _REVIEW_ALIASES.get(str(item), str(item))
        for item in (raw_review if isinstance(raw_review, (list, tuple)) else ())
    }
    names: list[str] = []
    if page_split_unconfirmed(document):
        names.append("page_split")
    if ReasonCode.NO_TEXT_LAYER in document.reason_codes:
        names.append("no_text_layer")
    for name in _HEADER_FIELDS[role]:
        value = getattr(header, name, None)
        if _untrusted(value) or name in review:
            names.append(name)
    if role == "po" and isinstance(header, POHeader):
        status = header.status.value if header.status is not None else None
        if status in {POStatus.CLOSED, POStatus.CANCELLED}:
            names.append("po_status")
    lines = {line.line_no: line for line in document.lines}
    for line_no in sorted(set(used_line_nos)):
        line = lines.get(line_no)
        if line is None:
            names.append(f"line {line_no} missing")
            continue
        listed = f"line {line_no}" in review
        fields = _PO_LINE_FIELDS if role == "po" else _grn_quantity_fields(line)
        if (
            role == "po"
            and _missing(line.quantity)
            and _missing(line.rate)
            and not _missing(line.amount)
        ):
            # D-026: a PO line ordered by amount alone (a service or lump sum). Its amount is
            # the proof value; a quantity and rate it never had are nothing to trust.
            fields = ("description", "amount")
        # A line sent to review as a whole taints every proof value of that line.
        names.extend(
            f"line {line_no} {name}"
            for name in fields
            if listed
            or (
                _untrusted(getattr(line, name))
                and not (name == "uom" and _missing(getattr(line, name)))
            )
        )
    return tuple(names)
