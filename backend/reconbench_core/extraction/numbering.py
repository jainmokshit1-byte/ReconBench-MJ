"""A buyer's document numbering scheme: how its PO, service PO and GRN numbers are written.

A scheme is configuration, never code (workspace setting ``engine.numbering``). A new workspace
has no scheme: ``NumberingScheme.none()``. Then no handwritten or stamped number is normalised
or named by a short form, and no rule that depends on a numbering shape fires.

A number form is a template of literal text and tokens:

* ``{fy}``    a financial year as ``YY-YY`` (consecutive years)
* ``{mm}``    a two-digit month (checked 01..12)
* ``{site}``  letters naming the receiving site
* ``{nK}``    exactly K serial digits, ``{nK-L}`` K to L serial digits (exactly one per template)

The template must end with the serial. Whether a number fits the document date is decided from
the tokens it has: a ``{fy}`` and ``{mm}`` fit the invoice's financial year (or the one before)
and a month no later than one after the invoice month; a lone ``{mm}`` is within one month.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Self

from pydantic import model_validator

from reconbench_core.schema import FrozenModel

_TOKEN = re.compile(r"\{([^{}]*)\}")
_SERIAL = re.compile(r"n(\d{1,2})(?:-(\d{1,2}))?")
_LEFT_WORD = "(?<![A-Za-z0-9])"
_LEFT_BARE = "(?<![A-Za-z0-9/-])"


@dataclass(frozen=True, slots=True)
class _Part:
    kind: str  # "lit" | "fy" | "ye" | "mm" | "site" | "n"
    text: str = ""
    low: int = 0
    high: int = 0


def _parse(template: str) -> tuple[_Part, ...]:
    parts: list[_Part] = []
    position = 0
    for match in _TOKEN.finditer(template):
        if match.start() > position:
            parts.append(_Part("lit", template[position : match.start()]))
        name = match.group(1)
        serial = _SERIAL.fullmatch(name)
        if name in {"fy", "mm", "site"}:
            parts.append(_Part(name))
        elif serial:
            low = int(serial.group(1))
            high = int(serial.group(2) or low)
            if not 1 <= low <= high <= 12:
                raise ValueError(f"serial token {{{name}}} needs 1 <= K <= L <= 12 digits")
            parts.append(_Part("n", low=low, high=high))
        else:
            raise ValueError(f"unknown token {{{name}}} in numbering template {template!r}")
        position = match.end()
    if position < len(template):
        parts.append(_Part("lit", template[position:]))
    if any(part.kind == "lit" and ("{" in part.text or "}" in part.text) for part in parts):
        raise ValueError(f"unbalanced braces in numbering template {template!r}")
    kinds = [part.kind for part in parts]
    if kinds.count("n") != 1 or kinds[-1] != "n":
        raise ValueError("a numbering template needs exactly one serial token, at its end")
    for single in ("fy", "mm", "site"):
        if kinds.count(single) > 1:
            raise ValueError(f"numbering template {template!r} repeats {{{single}}}")
    if parts[0].kind == "lit" and not parts[0].text.strip():
        raise ValueError("a numbering template must not start with blanks")
    return tuple(parts)


def _regex(parts: tuple[_Part, ...], *, left: str, lenient_serial: bool = False) -> str:
    pieces = [left]
    for part in parts:
        if part.kind == "lit":
            pieces.append(re.escape(part.text))
        elif part.kind == "fy":
            pieces.append(r"(?P<fy1>\d{2})-(?P<fy2>\d{2})")
        elif part.kind == "ye":
            pieces.append(r"(?P<fy2>\d{2})")
        elif part.kind == "mm":
            pieces.append(r"(?P<mm>\d{2})")
        elif part.kind == "site":
            pieces.append(r"(?P<site>[A-Z]+)")
        else:
            digits = r"\d{1,4}" if lenient_serial else rf"\d{{{part.low},{part.high}}}"
            pieces.append(f"(?P<n>{digits})")
    return "".join(pieces)


@dataclass(frozen=True, slots=True)
class Found:
    """One match of a form in a text, with its parts read."""

    text: str
    start: int
    end: int
    fy: tuple[int, int] | None
    year_end: int | None
    """Second half of the financial year (also when the text has only that half)."""
    month: int | None
    site: str | None
    serial: str

    def month_ok(self) -> bool:
        return self.month is None or 1 <= self.month <= 12


class CompiledForm:
    """A compiled template."""

    def __init__(
        self,
        parts: tuple[_Part, ...],
        *,
        left: str,
        ignore_case: bool,
        lenient_serial: bool = False,
    ) -> None:
        self.parts = parts
        flags = re.IGNORECASE if ignore_case else 0
        self.pattern = re.compile(
            _regex(parts, left=left, lenient_serial=lenient_serial) + r"(?!\d)", flags
        )

    def finditer(self, text: str) -> list[Found]:
        return [_found(match) for match in self.pattern.finditer(text)]

    def render(
        self,
        *,
        fy: tuple[int, int] | None = None,
        month: int | None = None,
        site: str | None = None,
        serial: str = "",
    ) -> str:
        out: list[str] = []
        for part in self.parts:
            if part.kind == "lit":
                out.append(part.text)
            elif part.kind == "fy" and fy is not None:
                out.append(f"{fy[0]:02d}-{fy[1]:02d}")
            elif part.kind == "ye" and fy is not None:
                out.append(f"{fy[1]:02d}")
            elif part.kind == "mm" and month is not None:
                out.append(f"{month:02d}")
            elif part.kind == "site" and site is not None:
                out.append(site.upper())
            elif part.kind == "n":
                out.append(serial)
        return "".join(out)

    @property
    def has_fy(self) -> bool:
        return any(part.kind in {"fy", "ye"} for part in self.parts)

    @property
    def has_month(self) -> bool:
        return any(part.kind == "mm" for part in self.parts)


def _found(match: re.Match[str]) -> Found:
    groups = match.groupdict()
    fy1, fy2 = groups.get("fy1"), groups.get("fy2")
    return Found(
        text=match.group(0),
        start=match.start(),
        end=match.end(),
        fy=(int(fy1), int(fy2)) if fy1 is not None and fy2 is not None else None,
        year_end=int(fy2) if fy2 is not None else None,
        month=int(groups["mm"]) if groups.get("mm") is not None else None,
        site=groups.get("site"),
        serial=groups["n"],
    )


@lru_cache(maxsize=256)
def _compiled(template: str, ignore_case: bool, left_boundary: bool, bare: str) -> CompiledForm:
    """``bare``: "" the form itself, "long" without its literal prefix, "partial" without the
    prefix and with only the financial year's second half."""

    parts = _parse(template)
    if bare == "":
        return CompiledForm(
            parts, left=_LEFT_WORD if left_boundary else "", ignore_case=ignore_case
        )
    rest = parts[1:] if parts[0].kind == "lit" else parts
    if bare == "partial":
        rest = tuple(_Part("ye") if part.kind == "fy" else part for part in rest)
    return CompiledForm(rest, left=_LEFT_BARE, ignore_case=ignore_case)


@lru_cache(maxsize=64)
def _short_form(template: str) -> CompiledForm:
    return CompiledForm(_parse(template), left=_LEFT_BARE, ignore_case=False)


@lru_cache(maxsize=64)
def _identity(template: str) -> re.Pattern[str]:
    """Pattern of the identifying short part in a document number: serial of 1 to 4 digits."""

    parts = _parse(template)
    return re.compile(_regex(parts, left="", lenient_serial=True) + "$")


@lru_cache(maxsize=64)
def _identity_whole(template: str) -> re.Pattern[str]:
    parts = _parse(template)
    return re.compile(_regex(parts, left="", lenient_serial=True))


@lru_cache(maxsize=64)
def _short_at_end(template: str) -> re.Pattern[str]:
    """The short form as the last thing in a text, not glued to a longer digit run."""

    return re.compile(
        _regex(_parse(template), left=r"(?<!\d)") + r"\s*$",
    )


@lru_cache(maxsize=64)
def _tail_at_end(template: str) -> re.Pattern[str] | None:
    """A long form without its prefix (and site) as the last thing in a text.

    The tail starts at the first financial-year or month token; ``None`` when the form has no
    month (its tail could not be compared with a short form).
    """

    parts = _parse(template)
    at = next((i for i, part in enumerate(parts) if part.kind in {"fy", "ye", "mm"}), None)
    if at is None or not any(part.kind == "mm" for part in parts[at:]):
        return None
    return re.compile(_regex(parts[at:], left="") + r"\s*$")


@dataclass(frozen=True, slots=True)
class TailEnding:
    """A text that ends with the tail of a long form."""

    kind: str  # "po" | "grn"
    short: str
    start: int
    end: int


class RefForm(FrozenModel):
    """One number form: template plus how it is matched in free text."""

    template: str
    ignore_case: bool = False
    left_boundary: bool = True
    """Require a non-alphanumeric character before the form (a prefix never glued to a word)."""

    @model_validator(mode="after")
    def _check(self) -> Self:
        _parse(self.template)
        return self

    def compiled(self) -> CompiledForm:
        return _compiled(self.template, self.ignore_case, self.left_boundary, "")


class NumberingScheme(FrozenModel):
    """The number forms of one buyer. All empty: no scheme."""

    po: RefForm | None = None
    service_po: RefForm | None = None
    grn: RefForm | None = None
    short: str | None = None
    """The identifying part shared by a number and its short form, e.g. ``{mm}-{n3}``; needs
    ``{mm}``. A short number in text has exactly the serial digits; in a document number 1 to 4."""
    bare_forms: bool = False
    """Also read a PO number written without its prefix (``fy/mm-serial``, and with only the
    year's second half, which is completed from the invoice date). Needs a PO form with
    ``{fy}`` and ``{mm}``."""
    po_prefix_misreads: tuple[str, ...] = ()
    """Wrong readings of the PO prefix repaired to the prefix of the PO template."""

    @classmethod
    def none(cls) -> NumberingScheme:
        return cls()

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.short is not None:
            parts = _parse(self.short)
            if not any(part.kind == "mm" for part in parts) or any(
                part.kind in {"fy", "site"} for part in parts
            ):
                raise ValueError("the short form needs {mm} and a serial, and nothing else")
        if self.bare_forms:
            if self.po is None:
                raise ValueError("bare forms need a PO form")
            kinds = {part.kind for part in _parse(self.po.template)}
            if not {"fy", "mm"} <= kinds:
                raise ValueError("bare forms need a PO form with {fy} and {mm}")
        if self.po_prefix_misreads:
            if self.po is None:
                raise ValueError("prefix misreads need a PO form")
            first = _parse(self.po.template)[0]
            if first.kind != "lit" or not any(
                part.kind == "fy" for part in _parse(self.po.template)
            ):
                raise ValueError("prefix misreads need a PO form with a literal prefix and {fy}")
            if any(not item.strip() or "{" in item for item in self.po_prefix_misreads):
                raise ValueError("a prefix misread must be non-blank literal text")
        return self

    @property
    def is_empty(self) -> bool:
        return (
            self.po is None and self.service_po is None and self.grn is None and self.short is None
        )

    # -- forms
    def long_po(self) -> CompiledForm | None:
        return self.po.compiled() if self.po else None

    def long_service(self) -> CompiledForm | None:
        return self.service_po.compiled() if self.service_po else None

    def long_grn(self) -> CompiledForm | None:
        return self.grn.compiled() if self.grn else None

    def bare_long(self) -> CompiledForm | None:
        if not (self.bare_forms and self.po):
            return None
        return _compiled(self.po.template, self.po.ignore_case, self.po.left_boundary, "long")

    def bare_partial(self) -> CompiledForm | None:
        if not (self.bare_forms and self.po):
            return None
        return _compiled(self.po.template, self.po.ignore_case, self.po.left_boundary, "partial")

    def short_form(self) -> CompiledForm | None:
        return _short_form(self.short) if self.short is not None else None

    # -- short identity
    def short_of(self, document_number: str | None) -> str | None:
        """The identifying short part of a number, ``None`` when none or no short form."""

        if self.short is None:
            return None
        match = _identity(self.short).search((document_number or "").strip())
        return match.group(0) if match else None

    def is_short_only(self, value: str) -> bool:
        """Whether ``value`` is nothing but a short form (serial of 1 to 4 digits)."""

        return self.short is not None and _identity_whole(self.short).fullmatch(value) is not None

    def short_ending(self, text: str) -> str | None:
        """The short form a text ends with (rendered), ``None`` when it ends with none."""

        form = self.short_form()
        if self.short is None or form is None:
            return None
        match = _short_at_end(self.short).search(text)
        if match is None:
            return None
        found = _found(match)
        if not found.month_ok():
            return None
        return form.render(month=found.month, serial=found.serial)

    def tail_endings(self, text: str) -> tuple[TailEnding, ...]:
        """The long forms (PO, GRN) whose tail after the prefix ends ``text``.

        The tail is the form from its financial year or month on (a misread prefix or site is
        ignored). A tail with a financial year needs consecutive years; the month must be
        01..12. Each hit carries the short form of its month and serial. Empty without a short
        form.
        """

        form = self.short_form()
        if self.short is None or form is None:
            return ()
        hits: list[TailEnding] = []
        for kind, ref in (("po", self.po), ("grn", self.grn)):
            if ref is None:
                continue
            pattern = _tail_at_end(ref.template)
            match = pattern.search(text) if pattern is not None else None
            if match is None:
                continue
            found = _found(match)
            if not found.month_ok() or (
                found.fy is not None and (found.fy[0] + 1) % 100 != found.fy[1]
            ):
                continue
            hits.append(
                TailEnding(
                    kind,
                    form.render(month=found.month, serial=found.serial),
                    match.start(),
                    match.end(),
                )
            )
        return tuple(hits)

    # -- misread repairs
    @property
    def repairs_year_month(self) -> bool:
        """Whether the year/month separator repairs apply: a PO form ``…{fy}/{mm}-{serial}``."""

        if self.po is None:
            return False
        parts = _parse(self.po.template)
        at = next((i for i, part in enumerate(parts) if part.kind == "fy"), None)
        if at is None:
            return False
        after = parts[at + 1 : at + 4]
        return [(part.kind, part.text) for part in after] == [
            ("lit", "/"),
            ("mm", ""),
            ("lit", "-"),
        ]

    def po_prefix_repair(self) -> tuple[str, str] | None:
        """``(alternatives pattern, replacement)`` of the PO prefix repair, or ``None``."""

        if not (self.po_prefix_misreads and self.repairs_year_month and self.po):
            return None
        replacement = _parse(self.po.template)[0].text
        alternatives = "|".join(re.escape(item) for item in self.po_prefix_misreads)
        return alternatives, replacement


def fy_of(on: date) -> tuple[int, int]:
    """The financial year (April to March) of a date as two-digit start and end."""

    start = on.year if on.month >= 4 else on.year - 1
    return start % 100, (start + 1) % 100


def _fy_month_index(month: int) -> int:
    """April = 0 … March = 11."""

    return (month - 4) % 12


def near_month(month: int | None, on: date | None) -> bool:
    """A month (``None``: the form has none) within one month of the document month."""

    if month is None:
        return True
    if not 1 <= month <= 12:
        return False
    if on is None:
        return True
    distance = abs(month - on.month) % 12
    return min(distance, 12 - distance) <= 1


def po_fits(fy: tuple[int, int] | None, month: int | None, on: date | None) -> bool:
    """A PO number's year and month against the invoice date (parts the form lacks pass)."""

    if fy is not None and (fy[0] + 1) % 100 != fy[1]:
        return False
    if month is not None and not 1 <= month <= 12:
        return False
    if on is None:
        return True
    if fy is None:
        return near_month(month, on)
    invoice_start, _ = fy_of(on)
    if fy[0] == invoice_start:
        return month is None or _fy_month_index(month) <= _fy_month_index(on.month) + 1
    return fy[0] == (invoice_start - 1) % 100


def scheme_from_config(value: object) -> NumberingScheme:
    """The scheme of a stored ``engine.numbering`` value; anything missing or invalid is none.

    A stored value was validated when it was saved, so an invalid one means no scheme: no
    number is normalised and none names a document by its short form (the safe direction).
    """

    if not isinstance(value, Mapping):
        return NumberingScheme.none()
    try:
        return NumberingScheme.model_validate(dict(value))
    except ValueError:
        return NumberingScheme.none()


# The one buyer scheme that was hardcoded before it became configuration: PO/YY-YY/MM-NNN,
# servicepur/YY-YY/MM-NN[N], GRN/<SITE>/YY-YY/MM-NNN, and the bare forms of a PO number.
SCHEME_FY_MONTH_SERIAL = NumberingScheme(
    po=RefForm(template="PO/{fy}/{mm}-{n3}"),
    service_po=RefForm(
        template="SERVICEPUR/{fy}/{mm}-{n2-3}", ignore_case=True, left_boundary=False
    ),
    grn=RefForm(template="GRN/{site}/{fy}/{mm}-{n3}", ignore_case=True, left_boundary=False),
    short="{mm}-{n3}",
    bare_forms=True,
    po_prefix_misreads=("PO", "P0", "Po", "0"),
)

__all__ = [
    "SCHEME_FY_MONTH_SERIAL",
    "CompiledForm",
    "Found",
    "NumberingScheme",
    "RefForm",
    "TailEnding",
    "fy_of",
    "near_month",
    "po_fits",
    "scheme_from_config",
]
