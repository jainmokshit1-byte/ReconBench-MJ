"""Merge the AI reading of a scanned invoice with its rules reading (PD-2e, policy ``arb.llm``).

With the switch on AI the reader leads (D103, DEP-5): its checked value becomes the
field's value and the rules (OCR) reading of the same file stays beside it as a visible
cross-check. A disagreement is flagged ``LLM_DISAGREEMENT`` with both values; the OCR
value is never substituted for a value the AI read. Every AI value enters with origin AI,
unverified and below the review floor, so nothing here is accepted without a person.

Guards (accuracy plan §4.10): a value that failed a standalone check or was picked among
conflicting pages is a suggestion only and never leads (MG-3); a value from a page of
another document is never taken (MG-11); a value a person typed or verified is never
replaced (MG-7); AI confidence is capped below the review floor (MG-2); the document
always needs a person's check (MG-4, MG-10); a ``po_refs`` set gathered from several
pages is flagged (MG-5). HSN/SAC values read by AI must have a valid shape (WI-V1).
Pure: no I/O, no clock, Decimal only.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from reconbench_core.align import shared_product_word
from reconbench_core.extraction.consensus import (
    LINE_VALUE_KINDS,
    VALUE_KINDS,
    CropNeed,
    CropOutcome,
    FieldKey,
    values_agree,
    vision_readings,
)
from reconbench_core.extraction.extract import fold_lookalikes
from reconbench_core.extraction.numbering import NumberingScheme
from reconbench_core.extraction.values import has_lookalike
from reconbench_core.extraction.vision import (
    FOREIGN_PAGES,
    VISION_HEADER_FIELDS,
    VISION_REF_FIELDS,
    VISION_TYPE_FIELDS,
    AcceptedCell,
    AcceptedField,
    AcceptedLine,
    VisionCheck,
    align_lines,
    vision_document,
)
from reconbench_core.normalize.text import canonicalize_document_number
from reconbench_core.parsers.types import BuyerEntityHint
from reconbench_core.schema import (
    DocLine,
    DocType,
    Document,
    FieldEvidence,
    FieldOrigin,
    FieldSource,
    FieldValue,
    FieldVerification,
    ReasonCode,
)

ARB_LLM = "arb.llm"
LLM_DISAGREEMENT = "LLM_DISAGREEMENT"
CROSS_CHECK_KEY = "cross_check"
"""``header.extras`` key: one entry per field the merge compared."""
OCR_READING_KEY = "ocr_reading"
"""``header.extras`` key: the OCR reading of each header field, as text (PD-2h guard)."""

Outcome = Literal["agree", "disagree", "ai_only", "ocr_kept", "person_kept", "ocr_only_line"]

_HSN_SHAPE = re.compile(r"\d{4}|\d{6}|\d{8}")
# Page kinds that belong to another document (MG-11; the S05 page-3 case).
_FOREIGN_PAGES = FOREIGN_PAGES
_NOT_FIELDS = frozenset({"doc_type", "extras", "line_no"})


@dataclass(frozen=True, slots=True)
class MergePolicy:
    """Stored as data so a change is visible and versioned (accuracy plan §4.3)."""

    name: str = ARB_LLM
    ai_confidence_cap: Decimal = Decimal("0.69")
    """MG-2: below the 0.70 review floor; only a person's check makes the value count."""


POLICY_ARB_LLM = MergePolicy()


@dataclass(frozen=True, slots=True)
class CrossCheck:
    field: str
    """``header:<name>`` or ``line:<n>:<name>`` (line numbers of the merged version)."""
    outcome: Outcome
    ai: str | None
    ocr: str | None
    reason: str | None = None
    second_reading: str | None = None
    """Set by the merge itself only where a second printed reading settled the value."""
    second_reading_source: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        entry: dict[str, str | None] = {
            "field": self.field,
            "outcome": self.outcome,
            "ai": self.ai,
            "ocr": self.ocr,
            "reason": self.reason,
        }
        if self.second_reading is not None:
            entry["second_reading"] = self.second_reading
            entry["second_reading_source"] = self.second_reading_source
        return entry


@dataclass(frozen=True, slots=True)
class MergeResult:
    policy: str
    document: Document
    cross_checks: tuple[CrossCheck, ...]
    left_out: Mapping[str, int]
    """Values of the answer that were not used, by reason (suggestions only)."""

    @property
    def usable(self) -> bool:
        """Whether the AI read at least one value that the merged version carries."""

        return any(item.outcome in {"agree", "disagree", "ai_only"} for item in self.cross_checks)

    @property
    def disagreements(self) -> tuple[CrossCheck, ...]:
        return tuple(item for item in self.cross_checks if item.outcome == "disagree")


def hsn_shape_ok(text: str) -> bool:
    """V-HSN (WI-V1): a 4-, 6- or 8-digit HSN code, or a 6-digit SAC code."""

    return _HSN_SHAPE.fullmatch("".join(text.split())) is not None


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (tuple, list)):
        return ";".join(str(item) for item in value)
    if isinstance(value, date):
        return value.isoformat()
    return str(getattr(value, "value", value))


def _plain(field: FieldValue[Any] | None) -> Any:
    return field.value if field is not None else None


def _held_by_person(field: FieldValue[Any] | None) -> bool:
    return field is not None and (
        field.source is FieldSource.MANUAL
        or field.origin is FieldOrigin.MANUAL
        or field.verification is FieldVerification.USER
    )


def _usable_reading(
    check: VisionCheck, doc_type: DocType
) -> tuple[VisionCheck, dict[str, str], Counter[str]]:
    """The answer without values that may only be suggestions, and why each one left."""

    foreign = {
        item.page for item in check.page_kinds if item.kind in _FOREIGN_PAGES.get(doc_type, ())
    }
    reasons: dict[str, str] = {}
    left_out: Counter[str] = Counter()

    def why(item: AcceptedField | AcceptedLine) -> str | None:
        if item.page in foreign:
            return "other_document_page"
        if "page_conflict" in item.check_failed:
            return "page_conflict"
        if item.check_failed:
            return "check_failed:" + ",".join(sorted(item.check_failed))
        return None

    fields: list[AcceptedField] = []
    for field_item in check.fields:
        reason = why(field_item)
        if reason is None:
            fields.append(field_item)
        else:
            reasons.setdefault(field_item.name, reason)
            left_out[reason.split(":")[0]] += 1
    lines: list[AcceptedLine] = []
    for line in check.lines:
        reason = why(line)
        if reason is not None:
            left_out[reason.split(":")[0]] += 1
            continue
        cells: list[AcceptedCell] = []
        for cell in line.cells:
            if cell.name == "hsn_sac" and not hsn_shape_ok(cell.text):
                left_out["hsn_shape"] += 1
                continue
            cells.append(cell)
        lines.append(replace(line, index=len(lines) + 1, cells=tuple(cells)))
    return replace(check, fields=tuple(fields), lines=tuple(lines)), reasons, left_out


def _from_ocr(field: FieldValue[Any]) -> FieldValue[Any]:
    """A rules value kept in the AI version says it was read by OCR, never by AI."""

    if field.origin is None and field.source is FieldSource.RULE:
        return field.model_copy(update={"origin": FieldOrigin.OCR})
    return field


def _from_ai(field: FieldValue[Any], policy: MergePolicy) -> FieldValue[Any]:
    confidence = field.confidence if field.confidence is not None else policy.ai_confidence_cap
    return field.model_copy(
        update={
            "confidence": min(confidence, policy.ai_confidence_cap),
            "source": FieldSource.AI,
            "origin": FieldOrigin.AI,
            "verification": FieldVerification.NONE,
            "verified_by": None,
            "verified_at": None,
        }
    )


def _merge_field(
    key: str,
    kind: str,
    ocr: FieldValue[Any] | None,
    ai: FieldValue[Any] | None,
    policy: MergePolicy,
    *,
    left_out_reason: str | None = None,
) -> tuple[FieldValue[Any] | None, CrossCheck | None]:
    if ocr is None and ai is None:
        return None, None
    ocr_text, ai_text = _text(_plain(ocr)), _text(_plain(ai))
    if _held_by_person(ocr):
        # MG-7: a value a person typed or verified stays; the AI value is shown only.
        return ocr, CrossCheck(key, "person_kept", ai_text, ocr_text)
    if ai is None:
        assert ocr is not None
        return _from_ocr(ocr), CrossCheck(
            key, "ocr_kept", None, ocr_text, left_out_reason or "not_read"
        )
    merged = _from_ai(ai, policy)
    if ocr is None or not ocr_text:
        return merged, CrossCheck(key, "ai_only", ai_text, None)
    if values_agree(kind, _plain(ocr), _plain(ai)):
        return merged, CrossCheck(key, "agree", ai_text, ocr_text)
    return merged, CrossCheck(key, "disagree", ai_text, ocr_text, LLM_DISAGREEMENT)


def _line_rows(document: Document) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for line in document.lines:
        quantity = _plain(line.quantity) or _plain(line.received_qty) or _plain(line.accepted_qty)
        rows.append(
            {
                "line_no": line.line_no,
                "amount": _plain(line.amount),
                "quantity": quantity,
                "rate": _plain(line.rate),
                "description": _plain(line.description) or "",
            }
        )
    return rows


LINES_VS_TAXABLE = "lines_vs_taxable"
FILL_REASON = "filled_from_ai_line:" + LINES_VS_TAXABLE
_FILL_FIELDS = ("quantity", "received_qty", "uom")


def _fill_source_lines(check: VisionCheck, doc_type: DocType) -> tuple[AcceptedLine, ...]:
    """AI lines the merge left out only because the line amounts missed the taxable total.

    A line with any other mark (``page_conflict``, ``line_arithmetic``, ...) or on a page of
    another document is not a source."""

    foreign = {
        item.page for item in check.page_kinds if item.kind in _FOREIGN_PAGES.get(doc_type, ())
    }
    return tuple(
        line
        for line in check.lines
        if line.check_failed == (LINES_VS_TAXABLE,) and line.page not in foreign
    )


def _fill_empty_fields(
    ocr_lines: Sequence[DocLine], sources: Sequence[DocLine], policy: MergePolicy
) -> tuple[tuple[DocLine, ...], list[CrossCheck]]:
    """The rules lines, with an empty field filled from the one AI line that pairs with it.

    The rules lines stay the base: amounts, rates and descriptions are never replaced. An
    AI line pairs with a rules line when the rates are equal and either the amounts are
    equal or the descriptions share a product word; a rules line with no rate needs both an
    equal amount and a shared product word. A pairing counts only when neither side has
    another partner. A field that holds a value is never overwritten."""

    pairs: set[tuple[int, int]] = set()
    for i, source in enumerate(sources):
        rate, amount = _plain(source.rate), _plain(source.amount)
        for j, line in enumerate(ocr_lines):
            same_amount = amount is not None and amount == _plain(line.amount)
            words = shared_product_word(
                str(_plain(source.description) or ""), str(_plain(line.description) or "")
            )
            if _plain(line.rate) is None:
                # The rules read no rate to compare: equal amount and a shared product
                # word are both needed.
                if same_amount and words:
                    pairs.add((i, j))
            elif rate is not None and _plain(line.rate) == rate and (same_amount or words):
                pairs.add((i, j))
    filled: dict[int, dict[str, FieldValue[Any]]] = {}
    checks: list[CrossCheck] = []
    for i, j in sorted(pairs, key=lambda pair: (pair[1], pair[0])):
        if sum(1 for p in pairs if p[0] == i) != 1 or sum(1 for p in pairs if p[1] == j) != 1:
            continue
        line, source = ocr_lines[j], sources[i]
        for name in _FILL_FIELDS:
            ai_value = getattr(source, name)
            ocr_value = getattr(line, name)
            if ai_value is None or _plain(ai_value) in (None, ""):
                continue
            if ocr_value is not None and _plain(ocr_value) not in (None, ""):
                continue
            filled.setdefault(j, {})[name] = _from_ai(ai_value, policy)
            checks.append(
                CrossCheck(
                    f"line:{line.line_no}:{name}",
                    "ai_only",
                    _text(_plain(ai_value)),
                    None,
                    FILL_REASON,
                )
            )
    merged = tuple(
        line.model_copy(update=filled.get(position, {})) for position, line in enumerate(ocr_lines)
    )
    return merged, checks


ZERO_TAXABLE_REASON = "zero_taxable_unconfirmed"


def _zero_taxable_unconfirmed(
    header_update: Mapping[str, Any], cross_checks: Sequence[CrossCheck]
) -> bool:
    """The merge would keep an OCR taxable total of exactly 0 beside a positive grand total."""

    if not any(
        item.field == "header:taxable_total" and item.outcome == "ocr_kept" for item in cross_checks
    ):
        return False
    taxable, grand = (
        _plain(header_update.get("taxable_total")),
        _plain(header_update.get("grand_total")),
    )
    if not isinstance(taxable, Decimal) or not isinstance(grand, Decimal):
        return False
    return taxable == 0 and grand > 0


OCR_BREAKS_ARITHMETIC = "ocr_breaks_arithmetic"
DERIVED_FROM_LINES = "derived_from_lines"
_DERIVE_TOLERANCE = Decimal("1.00")
"""Rupees: the closing sum of the lines (the same tolerance as the AI line checks)."""
_SAME_TAX = Decimal("0.02")
_LINE_TAX_FIELDS = {"cgst": "cgst_amount", "sgst": "sgst_amount", "igst": "igst_amount"}
_MONEY_STEP = Decimal("0.01")


def _ai_amount(field: FieldValue[Any] | None) -> Decimal | None:
    """A line value the AI read (an OCR-kept value does not count here)."""

    if field is None or field.origin is not FieldOrigin.AI or not isinstance(field.value, Decimal):
        return None
    return field.value


def _derived_field(
    value: Decimal, base: FieldValue[Any] | None, policy: MergePolicy, note: str
) -> FieldValue[Any]:
    """A header value computed from the AI lines: an AI value, never verified."""

    evidence = FieldEvidence(
        page=base.evidence.page if base is not None else None,
        bbox=base.evidence.bbox if base is not None else None,
        snippet=note,
    )
    return FieldValue[Decimal](
        value=value,
        confidence=policy.ai_confidence_cap,
        source=FieldSource.AI,
        evidence=evidence,
        origin=FieldOrigin.AI,
    )


def _derive_from_lines(
    header_update: dict[str, Any],
    lines: Sequence[DocLine],
    cross_checks: list[CrossCheck],
    policy: MergePolicy,
) -> list[str]:
    """Header taxes only the OCR read, that break the invoice's own sum, from the AI lines.

    The OCR header tax (a rupee sign read as a leading digit) is left out and replaced by
    the sum of the AI lines' own tax amounts of that kind, only when the lines plus their
    taxes (plus a round-off read) close within :data:`_DERIVE_TOLERANCE` on a grand total
    both readers read the same (or a person checked), and the OCR taxes do not close it.
    The new value is an AI value a person still has to verify. Returns the names changed.
    """

    by_field = {item.field: item for item in cross_checks}
    grand_cross = by_field.get("header:grand_total")
    grand = _plain(header_update.get("grand_total"))
    if (
        grand_cross is None
        or grand_cross.outcome not in {"agree", "person_kept"}
        or not isinstance(grand, Decimal)
        or not lines
    ):
        return []
    amounts = [_ai_amount(line.amount) for line in lines]
    if any(amount is None for amount in amounts):
        return []
    line_sum = sum((a for a in amounts if a is not None), Decimal("0"))
    kind_sums: dict[str, Decimal] = {}
    taxes_total = Decimal("0")
    for line in lines:
        present = {
            name: tax
            for name, attr in _LINE_TAX_FIELDS.items()
            if (tax := _ai_amount(getattr(line, attr))) is not None
        }
        if not present:
            return []  # a line without a tax amount: the sum proves nothing
        for name, tax in present.items():
            kind_sums[name] = kind_sums.get(name, Decimal("0")) + tax
            taxes_total += tax
    round_off = _plain(header_update.get("round_off"))
    round_off = round_off if isinstance(round_off, Decimal) else Decimal("0")
    if abs(line_sum + taxes_total + round_off - grand) > _DERIVE_TOLERANCE:
        return []
    header_taxes = {
        name: tax
        for name in _LINE_TAX_FIELDS
        if isinstance(tax := _plain(header_update.get(name)), Decimal)
    }
    if abs(line_sum + sum(header_taxes.values(), Decimal("0")) + round_off - grand) <= (
        _DERIVE_TOLERANCE
    ):
        return []  # the header taxes as read already close the sum
    changed: list[str] = []
    for name, header_tax in header_taxes.items():
        cross = by_field.get(f"header:{name}")
        derived = kind_sums.get(name)
        if (
            cross is None
            or cross.outcome != "ocr_kept"
            or derived is None
            or not all(
                _ai_amount(getattr(line, _LINE_TAX_FIELDS[name])) is not None for line in lines
            )
            or abs(header_tax - derived) <= _SAME_TAX
        ):
            continue
        header_update[name] = _derived_field(
            derived.quantize(_MONEY_STEP), header_update.get(name), policy, "sum of the line taxes"
        )
        index = cross_checks.index(cross)
        cross_checks[index] = replace(cross, reason=OCR_BREAKS_ARITHMETIC)
        changed.append(name)
    if not changed:
        return []
    taxable_cross = by_field.get("header:taxable_total")
    taxable = _plain(header_update.get("taxable_total"))
    marked = (
        taxable_cross is not None
        and taxable_cross.outcome == "ocr_kept"
        and "lines_vs_taxable" in (taxable_cross.reason or "")
    )
    if (taxable is None and taxable_cross is None) or (
        marked and isinstance(taxable, Decimal) and abs(taxable - line_sum) > _DERIVE_TOLERANCE
    ):
        header_update["taxable_total"] = _derived_field(
            line_sum.quantize(_MONEY_STEP),
            header_update.get("taxable_total"),
            policy,
            "sum of the line amounts",
        )
        entry = CrossCheck(
            "header:taxable_total",
            "ocr_kept",
            None,
            _text(taxable),
            OCR_BREAKS_ARITHMETIC if taxable is not None else DERIVED_FROM_LINES,
        )
        if taxable_cross is not None:
            cross_checks[cross_checks.index(taxable_cross)] = entry
        else:
            cross_checks.append(entry)
        changed.append("taxable_total")
    return changed


OCR_DISCOUNT_WAS_AI_RATE = "ocr_discount_was_ai_rate"
_DISCOUNT_RATE_TOLERANCE = Decimal("0.02")


def _ocr_discount_was_ai_rate(ocr_discount: FieldValue[Any] | None, ai_line: DocLine) -> bool:
    """The rules' line discount is the AI's unit rate, and the AI's line closes without one.

    All must hold: the AI read no discount; the rules discount is positive and equals the
    AI rate; the AI quantity x rate equals the AI amount within Rs 0.02."""

    if ocr_discount is None or ai_line.discount is not None:
        return False
    discount = _plain(ocr_discount)
    rate, quantity, amount = (
        _plain(ai_line.rate),
        _plain(ai_line.quantity),
        _plain(ai_line.amount),
    )
    if not (
        isinstance(discount, Decimal)
        and isinstance(rate, Decimal)
        and isinstance(quantity, Decimal)
        and isinstance(amount, Decimal)
    ):
        return False
    return (
        discount > 0
        and discount == rate
        and abs(quantity * rate - amount) <= _DISCOUNT_RATE_TOLERANCE
    )


def _merge_lines(
    ocr: Document,
    ai: Document,
    check: VisionCheck,
    policy: MergePolicy,
    fill: Sequence[DocLine] = (),
) -> tuple[tuple[DocLine, ...], list[CrossCheck]]:
    if not ai.lines:
        kept = tuple(
            line.model_copy(
                update={
                    name: _from_ocr(value)
                    for name in DocLine.model_fields
                    if isinstance(value := getattr(line, name), FieldValue)
                }
            )
            for line in ocr.lines
        )
        if fill:
            return _fill_empty_fields(kept, fill, policy)
        return kept, []
    paired = align_lines(_line_rows(ocr), check.lines)
    ocr_by_no = {line.line_no: line for line in ocr.lines}
    names = [name for name in DocLine.model_fields if name not in _NOT_FIELDS]
    lines: list[DocLine] = []
    checks: list[CrossCheck] = []
    for ai_line, ocr_no in zip(ai.lines, paired, strict=True):
        ocr_line = ocr_by_no.get(ocr_no) if ocr_no is not None else None
        update: dict[str, Any] = {}
        for name in names:
            ocr_value = getattr(ocr_line, name, None) if ocr_line is not None else None
            value, cross = _merge_field(
                f"line:{ai_line.line_no}:{name}",
                LINE_VALUE_KINDS.get(name, "text"),
                ocr_value,
                getattr(ai_line, name),
                policy,
            )
            if name == "discount" and _ocr_discount_was_ai_rate(ocr_value, ai_line):
                # The rules read the unit rate in the discount column; the AI read the
                # line and its quantity x rate closes on its amount. Not a discount.
                value = None
                cross = CrossCheck(
                    f"line:{ai_line.line_no}:{name}",
                    "ocr_kept",
                    None,
                    _text(_plain(ocr_value)),
                    OCR_DISCOUNT_WAS_AI_RATE,
                )
            update[name] = value
            if cross is not None:
                checks.append(cross)
        extras = {**(ocr_line.extras if ocr_line is not None else {}), **ai_line.extras}
        if ocr_no is not None:
            extras["ocr_line_no"] = ocr_no
        lines.append(ai_line.model_copy(update={**update, "extras": extras}))
    for ocr_no in sorted(set(ocr_by_no) - {no for no in paired if no is not None}):
        # A line only the rules read is not carried; the person sees it here.
        checks.append(
            CrossCheck(
                f"line:{ocr_no}:*",
                "ocr_only_line",
                None,
                _text(_plain(ocr_by_no[ocr_no].amount)),
                "line_not_read_by_ai",
            )
        )
    return tuple(lines), checks


EWAY_PRINTS_KEY = "eway_prints"
"""``header.extras`` key (rules reading): the numbers and dates printed on e-way bill pages."""
EWAY_PAGE_SOURCE = "eway_page"


def _eway_settled_doc_no(
    ocr: Document, header_update: dict[str, Any], cross_checks: list[CrossCheck]
) -> None:
    """D-031: an attached e-way bill prints the invoice number; it settles a doubtful one.

    Applies only to a document number the readers did not settle (``disagree`` or
    ``ai_only``) beside a document date both read the same. The e-way page's printed number
    must equal exactly one candidate (canonical form, no look-alike folding) and its date
    the invoice date; any other printed number that could be the same number (look-alike
    or containing one) stops the rule. Neither reader is changed: the candidate the page
    prints is selected, with its own origin, and the entry records the second reading.
    """

    position = next(
        (n for n, item in enumerate(cross_checks) if item.field == "header:doc_no"), None
    )
    date_check = next((item for item in cross_checks if item.field == "header:doc_date"), None)
    prints = ocr.header.extras.get(EWAY_PRINTS_KEY)
    if (
        position is None
        or date_check is None
        or date_check.outcome != "agree"
        or not isinstance(prints, list)
    ):
        return
    entry = cross_checks[position]
    invoice_date = _plain(header_update.get("doc_date"))
    if entry.outcome not in {"disagree", "ai_only"} or not isinstance(invoice_date, date):
        return
    candidates = [
        (side, text) for side, text in (("ai", entry.ai), ("ocr", entry.ocr)) if text is not None
    ]
    printed = [
        (canonicalize_document_number(str(item["doc_no"])), str(item["doc_no"]), item)
        for item in prints
        if isinstance(item, dict) and item.get("doc_no")
    ]
    folded = [fold_lookalikes(text) for _side, text in candidates]
    related = {
        canon
        for canon, raw, _item in printed
        if any(
            (mine := fold_lookalikes(raw)) == other or other in mine or mine in other
            for other in folded
        )
    }
    if len(related) != 1:
        return
    [canon] = related
    matching = [side for side, text in candidates if canonicalize_document_number(text) == canon]
    if len(matching) != 1:
        return
    if not any(
        canonical == canon and invoice_date.isoformat() in item.get("dates", ())
        for canonical, _raw, item in printed
    ):
        return
    if matching[0] == "ocr":
        field = ocr.header.doc_no
        if field is None or _held_by_person(field):
            return
        header_update["doc_no"] = _from_ocr(field)
    cross_checks[position] = replace(
        entry, second_reading="agree", second_reading_source=EWAY_PAGE_SOURCE
    )


def merge_readings(
    ocr: Document,
    check: VisionCheck,
    policy: MergePolicy = POLICY_ARB_LLM,
    *,
    buyer_entities: Sequence[BuyerEntityHint] = (),
    gst_rates: Sequence[Decimal] | None = None,
    numbering: NumberingScheme | None = None,
) -> MergeResult:
    """The candidate AI version of ``ocr`` (the rules reading of the same file)."""

    doc_type = ocr.header.doc_type
    usable, reasons, left_out = _usable_reading(check, doc_type)
    ai = vision_document(
        usable, doc_type, buyer_entities=buyer_entities, gst_rates=gst_rates, numbering=numbering
    )
    # The reader's field names for each model field, to say why a value was left out.
    reader_names: dict[str, list[str]] = {}
    for mapping in (
        VISION_HEADER_FIELDS,
        VISION_TYPE_FIELDS[doc_type],
        VISION_REF_FIELDS[doc_type],
    ):
        for source, target in mapping.items():
            reader_names.setdefault(target, []).append(source)
    cross_checks: list[CrossCheck] = []
    header_update: dict[str, Any] = {}
    for name in type(ocr.header).model_fields:
        if name in _NOT_FIELDS:
            continue
        reason = next(
            (reasons[source] for source in reader_names.get(name, ()) if source in reasons), None
        )
        value, cross = _merge_field(
            f"header:{name}",
            VALUE_KINDS.get(name, "text"),
            getattr(ocr.header, name),
            getattr(ai.header, name, None),
            policy,
            left_out_reason=reason,
        )
        if name == "po_refs" and cross is not None and cross.outcome != "person_kept":
            pages = {item.page for item in usable.fields if item.name == "po_ref"}
            if len(pages) > 1:
                # MG-5: a reference set gathered from several pages is never trusted alone.
                cross = replace(
                    cross, reason=";".join(filter(None, [cross.reason, "refs_from_several_pages"]))
                )
        header_update[name] = value
        if cross is not None:
            cross_checks.append(cross)
    _eway_settled_doc_no(ocr, header_update, cross_checks)
    fill: tuple[DocLine, ...] = ()
    if not ai.lines and (sources := _fill_source_lines(check, doc_type)):
        numbered = tuple(replace(line, index=n) for n, line in enumerate(sources, start=1))
        fill = vision_document(
            replace(check, fields=(), lines=numbered),
            doc_type,
            buyer_entities=buyer_entities,
            gst_rates=gst_rates,
            numbering=numbering,
        ).lines
    lines, line_checks = _merge_lines(ocr, ai, usable, policy, fill)
    cross_checks.extend(line_checks)

    base_extras = {**ocr.header.extras, **ai.header.extras}
    review_fields = list(base_extras.get("review_fields", []))
    if _zero_taxable_unconfirmed(header_update, cross_checks):
        # An OCR taxable of 0 beside a positive grand total is a reading of an empty
        # column, not a total: it is not kept (tax fields are not guarded: 0 tax is real).
        header_update["taxable_total"] = None
        if "taxable_total" not in review_fields:
            review_fields.append("taxable_total")
        cross_checks = [
            replace(item, reason=ZERO_TAXABLE_REASON)
            if item.field == "header:taxable_total" and item.outcome == "ocr_kept"
            else item
            for item in cross_checks
        ]

    for name in _derive_from_lines(header_update, lines, cross_checks, policy):
        # Header taxes only the OCR read that break the invoice's own sum, from the AI lines.
        if name not in review_fields:
            review_fields.append(name)

    extras = {
        **base_extras,
        **({"review_fields": review_fields} if review_fields else {}),
        "reading_policy": policy.name,
        CROSS_CHECK_KEY: [item.as_dict() for item in cross_checks],
        OCR_READING_KEY: {
            name: text
            for name in type(ocr.header).model_fields
            if name not in _NOT_FIELDS
            and (text := _text(_plain(getattr(ocr.header, name)))) is not None
        },
    }
    header = ocr.header.model_copy(update={**header_update, "extras": extras})
    read_something = any(item.outcome in {"agree", "disagree", "ai_only"} for item in cross_checks)
    reasons_out = set(ocr.reason_codes)
    if read_something:
        # The AI read the page, so it is no longer unreadable; it still needs a person.
        reasons_out.discard(ReasonCode.NO_TEXT_LAYER)
        reasons_out.add(ReasonCode.LOW_CONFIDENCE_DATA)
    if any(item.outcome == "ocr_only_line" for item in line_checks):
        # The merged version carries only the lines the AI read; say so on the document.
        reasons_out.add(ReasonCode.AI_LINES_MISSING)
    document = ocr.model_copy(
        update={
            "header": header,
            "lines": lines,
            "needs_verification": True,
            "reason_codes": tuple(sorted(reasons_out, key=lambda code: code.value)),
        }
    )
    return MergeResult(policy.name, document, tuple(cross_checks), dict(left_out))


# Second reading (D-013): a value only the AI read rests on one reader. Its printed
# area is read once more by OCR; when that agrees, a second reader has read the same
# text. Only the values the PO and GRN cannot prove, and the printed PO number.
SECOND_READING_FIELDS = ("doc_no", "doc_date", "vendor_gstin", "grand_total", "po_refs")
SECOND_READING_KEY = "second_reading"
"""Key on a cross-check entry: the outcome of the OCR re-read of an ``ai_only`` value."""


def second_reading_needs(merged: Document, check: VisionCheck) -> tuple[CropNeed, ...]:
    """The areas to read again: anchor values of ``merged`` that only the AI read."""

    outcomes = {
        item.get("field"): item.get("outcome")
        for item in merged.header.extras.get(CROSS_CHECK_KEY, ())
        if isinstance(item, dict)
    }
    settled = {
        item.get("field")
        for item in merged.header.extras.get(CROSS_CHECK_KEY, ())
        if isinstance(item, dict) and item.get(SECOND_READING_KEY) is not None
    }
    readings, _unpaired = vision_readings(merged, check)
    needs: list[CropNeed] = []
    for name in SECOND_READING_FIELDS:
        key = FieldKey("header", name)
        reading = readings.get(key)
        value = _plain(getattr(merged.header, name, None))
        if outcomes.get(key.text()) != "ai_only" or reading is None or value in (None, "", ()):
            continue
        if key.text() in settled:
            continue
        if reading.page is None or reading.box is None:
            continue
        kind = VALUE_KINDS[name]
        # The area must be the one the merged value was read from.
        if not values_agree(kind, value, reading.value):
            continue
        texts = value if isinstance(value, tuple) else (value,)
        if kind in {"doc_no", "refs"} and any(has_lookalike(str(text)) for text in texts):
            # O/0 or I/1 where either is plausible: two readers can share the mistake.
            continue
        needs.append(
            CropNeed(
                key,
                kind,
                reading.value,
                reading.page,
                reading.box,
                "block" if name == "grand_total" else "line",
            )
        )
    return tuple(needs)


def with_second_readings(merged: Document, outcomes: Mapping[FieldKey, CropOutcome]) -> Document:
    """Record each re-read's outcome on its cross-check entry (the outcome only, no text)."""

    by_field = {key.text(): outcome.value for key, outcome in outcomes.items()}
    if not by_field:
        return merged
    entries = [
        {**item, SECOND_READING_KEY: by_field[item["field"]]}
        if isinstance(item, dict) and item.get("field") in by_field
        else item
        for item in merged.header.extras.get(CROSS_CHECK_KEY, ())
    ]
    extras = {**merged.header.extras, CROSS_CHECK_KEY: entries}
    return merged.model_copy(update={"header": merged.header.model_copy(update={"extras": extras})})


__all__ = [
    "EWAY_PRINTS_KEY",
    "SECOND_READING_FIELDS",
    "SECOND_READING_KEY",
    "second_reading_needs",
    "with_second_readings",
    "ARB_LLM",
    "CROSS_CHECK_KEY",
    "LLM_DISAGREEMENT",
    "OCR_READING_KEY",
    "POLICY_ARB_LLM",
    "CrossCheck",
    "MergePolicy",
    "MergeResult",
    "hsn_shape_ok",
    "merge_readings",
]
