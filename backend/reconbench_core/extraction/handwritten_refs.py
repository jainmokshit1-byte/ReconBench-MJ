"""Typed handwritten references and logged misread normalisation (accuracy plan WI-Q2).

The number forms come from the workspace's numbering scheme (``numbering.py``); without one
nothing is normalised.

A handwritten or stamped PO or GRN number is an annotation, never a header field (MG-9).
This module turns one annotation into typed references (``po``, ``grn``, ``service_po``,
``other``) and repairs common misreads deterministically. Every rule that changed the
text is recorded with the text before and after (decision-log D88/D91/D92).

A normalised value must match its pattern and fit the document date: a PO (or service
PO) in the invoice's financial year or the one before, with a month no later than one
month after the invoice month; a GRN or an untyped short number within one month of the
invoice month (for a scheme of the financial year and month kind). A reference that fails
keeps its written text, ``normalised`` stays ``None`` and the matcher never uses it. A
reference whose type is unclear is ``other``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from reconbench_core.extraction.numbering import (
    CompiledForm,
    Found,
    NumberingScheme,
    fy_of,
    near_month,
    po_fits,
)

NORMALISATION_VERSION = "handwritten_refs.v1"

RefType = Literal["po", "grn", "service_po", "other"]
TypeSource = Literal["model", "marker", "pattern", "none", "pool"]
"""``pool``: made at link time from the supplier's documents (never by the reading)."""

LOOKS_TO_TYPE: Mapping[str, RefType] = {
    "po_number": "po",
    "grn_number": "grn",
    "service_po_number": "service_po",
}


@dataclass(frozen=True, slots=True)
class NormalisationStep:
    rule: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class TypedRef:
    """One reference read from one annotation."""

    type: RefType
    text: str
    """The reference as written (after whitespace cleanup only)."""
    normalised: str | None
    """Canonical form, or ``None`` when it fails the pattern or date checks."""
    short: str | None
    """The identifying ``MM-NNN`` part of ``normalised``."""
    type_source: TypeSource
    steps: tuple[NormalisationStep, ...] = ()
    page: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "text": self.text,
            "normalised": self.normalised,
            "short": self.short,
            "type_source": self.type_source,
            "steps": [
                {"rule": step.rule, "before": step.before, "after": step.after}
                for step in self.steps
            ],
            "page": self.page,
            "version": NORMALISATION_VERSION,
        }


# --------------------------------------------------------------------------- normalising


def _valid_month(value: str) -> bool:
    return value.isdigit() and 1 <= int(value) <= 12


def _apply(text: str, rule: str, pattern: str, replace: Any, steps: list[NormalisationStep]) -> str:
    after = re.sub(pattern, replace, text)
    if after != text:
        steps.append(NormalisationStep(rule, text, after))
    return after


def _slash_as_one(match: re.Match[str]) -> str:
    # "26-27108-081": the slash after the financial year was read as "1".
    return f"{match.group(1)}/{match.group(2)}-" if _valid_month(match.group(2)) else match.group(0)


def _slash_one_month(match: re.Match[str]) -> str:
    # "26-27/108-081": a stray "1" after the slash.
    month = match.group(2)
    return f"{match.group(1)}/{month}-" if _valid_month(month) else match.group(0)


def normalise_text(text: str, scheme: NumberingScheme) -> tuple[str, tuple[NormalisationStep, ...]]:
    """The annotation text with common misreads repaired, and the steps taken.

    Without a scheme nothing is repaired (only whitespace is collapsed).
    """

    steps: list[NormalisationStep] = []
    value = " ".join(text.split())
    if scheme.is_empty:
        return value, ()
    value = _apply(value, "spaces_around_separators", r"\s*([-/])\s*", r"\1", steps)
    if not scheme.repairs_year_month:
        return value, tuple(steps)
    value = _apply(value, "fy_space", r"\b(\d{2}) (\d{2})(?=[/1]\d{2}-)", r"\1-\2", steps)
    # Repair the year/month separator first: the prefix rule looks for "YY-YY/MM-".
    value = _apply(value, "slash_read_as_1", r"(\d{2}-\d{2})1(\d{2})-", _slash_as_one, steps)
    value = _apply(
        value, "stray_1_after_slash", r"(\d{2}-\d{2})/1(\d{2})-", _slash_one_month, steps
    )
    value = _apply(value, "split_serial", r"(?<=\d{2}-\d{2})-(\d)(?!\d)", r"\1", steps)
    repair = scheme.po_prefix_repair()
    if repair is not None:
        alternatives, replacement = repair
        value = _apply(
            value,
            "po_prefix",
            rf"(?<![A-Za-z0-9])(?:{alternatives})\s*[/1]?\s*(?=\d{{2}}-\d{{2}}/\d{{2}}-)",
            replacement,
            steps,
        )
    return value, tuple(steps)


# --------------------------------------------------------------------------- extraction


def _ref(
    ref_type: RefType,
    text: str,
    normalised: str | None,
    source: TypeSource,
    steps: tuple[NormalisationStep, ...],
    page: int | None,
    scheme: NumberingScheme,
) -> TypedRef:
    short = scheme.short_of(normalised) if normalised else None
    return TypedRef(ref_type, text, normalised, short, source, steps, page)


def refs_from_annotation(
    text: str,
    looks_like: str | None,
    *,
    doc_date: date | None,
    scheme: NumberingScheme,
    page: int | None = None,
) -> tuple[TypedRef, ...]:
    """Typed references in one annotation's text (``()`` when none is reference-like).

    Without a scheme no number is normalised: an annotation the model typed as a PO or GRN
    number is kept as one reference of that type with ``normalised`` ``None``.
    """

    cleaned, steps = normalise_text(text, scheme)
    model_type = LOOKS_TO_TYPE.get(looks_like or "")
    if scheme.is_empty:
        if model_type is None or not cleaned:
            return ()
        return (_ref(model_type, cleaned, None, "model", steps, page, scheme),)
    found: list[tuple[int, TypedRef]] = []
    taken: list[tuple[int, int]] = []

    def free(match: Found) -> bool:
        return all(match.end <= start or match.start >= end for start, end in taken)

    def add(match: Found, ref: TypedRef) -> None:
        found.append((match.start, ref))
        taken.append((match.start, match.end))

    service = scheme.long_service()
    if service is not None:
        for match in service.finditer(cleaned):
            ok = po_fits(match.fy, match.month, doc_date)
            value = service.render(fy=match.fy, month=match.month, serial=match.serial)
            add(
                match,
                _ref(
                    "service_po", match.text, value if ok else None, "marker", steps, page, scheme
                ),
            )
    grn = scheme.long_grn()
    if grn is not None:
        for match in grn.finditer(cleaned):
            if not free(match):
                continue
            ok = near_month(match.month, doc_date)
            value = grn.render(fy=match.fy, month=match.month, site=match.site, serial=match.serial)
            add(
                match, _ref("grn", match.text, value if ok else None, "marker", steps, page, scheme)
            )
    po_form = scheme.long_po()
    po_forms: list[tuple[CompiledForm | None, TypeSource]] = [
        (scheme.long_po(), "marker"),
        (scheme.bare_long(), "pattern"),
    ]
    for form, source in po_forms:
        if form is None or po_form is None:
            continue
        for match in form.finditer(cleaned):
            if not free(match):
                continue
            ok = po_fits(match.fy, match.month, doc_date)
            value = po_form.render(fy=match.fy, month=match.month, serial=match.serial)
            ref_type: RefType = "po"
            type_source: TypeSource = source
            if source == "pattern" and model_type in {"grn", "service_po"}:
                ref_type, type_source = "other", "none"  # the model said otherwise: unclear
            add(
                match,
                _ref(ref_type, match.text, value if ok else None, type_source, steps, page, scheme),
            )
    partial = scheme.bare_partial()
    if doc_date is not None and partial is not None and po_form is not None:
        _, invoice_end = fy_of(doc_date)
        for match in partial.finditer(cleaned):
            if not free(match) or match.year_end != invoice_end:
                continue
            start = (invoice_end - 1) % 100
            value = po_form.render(fy=(start, invoice_end), month=match.month, serial=match.serial)
            completed = (
                *steps,
                NormalisationStep("fy_completed_from_invoice_date", match.text, value),
            )
            ok = po_fits((start, invoice_end), match.month, doc_date)
            add(
                match,
                _ref("po", match.text, value if ok else None, "pattern", completed, page, scheme),
            )
    short_form = scheme.short_form()
    shorts = [match for match in short_form.finditer(cleaned) if free(match)] if short_form else []
    for match in shorts:
        ok = near_month(match.month, doc_date)
        short_value = (
            short_form.render(month=match.month, serial=match.serial)
            if ok and short_form is not None
            else None
        )
        # A short number is typed only when it is the annotation's only reference and the
        # model typed the annotation; otherwise its type is unclear (decision D88).
        if model_type is not None and not found and len(shorts) == 1:
            found.append(
                (
                    match.start,
                    _ref(model_type, match.text, short_value, "model", steps, page, scheme),
                )
            )
        else:
            found.append(
                (match.start, _ref("other", match.text, short_value, "none", steps, page, scheme))
            )
    if model_type is not None and len(found) == 1 and found[0][1].type_source == "pattern":
        only = found[0][1]
        if only.type == model_type:
            found[0] = (
                found[0][0],
                _ref(model_type, only.text, only.normalised, "model", only.steps, page, scheme),
            )
    return tuple(ref for _, ref in sorted(found, key=lambda item: item[0]))


def typed_refs(
    annotations: Iterable[Mapping[str, Any]], *, doc_date: date | None, scheme: NumberingScheme
) -> tuple[TypedRef, ...]:
    """Typed references of every handwritten or stamped annotation of one document."""

    output: list[TypedRef] = []
    for note in annotations:
        if str(note.get("kind")) not in {"handwritten", "stamp"}:
            continue
        page = note.get("page")
        output.extend(
            refs_from_annotation(
                str(note.get("text") or ""),
                str(note.get("looks_like") or ""),
                doc_date=doc_date,
                scheme=scheme,
                page=page if isinstance(page, int) else None,
            )
        )
    return tuple(output)


def short_of(document_number: str | None, scheme: NumberingScheme) -> str | None:
    """The identifying short part of a PO or GRN number (``None`` when it has none).

    Always ``None`` for a scheme without a short form.
    """

    return scheme.short_of(document_number)


__all__ = [
    "LOOKS_TO_TYPE",
    "NORMALISATION_VERSION",
    "NormalisationStep",
    "RefType",
    "TypedRef",
    "normalise_text",
    "refs_from_annotation",
    "short_of",
    "typed_refs",
]
