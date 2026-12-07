"""A buyer's numbering scheme is workspace configuration, not code (D-033).

Synthetic numbers only. The legacy table was produced by the code that had the scheme
hardcoded, before it became configuration; the legacy scheme must reproduce it exactly.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError
from reconbench_app.configuration import ConfigurationBody
from reconbench_app.db.seed_data import DEFAULT_CONFIG
from reconbench_app.mapping_service import mapping_config_from_body
from reconbench_core.extraction.handwritten_refs import (
    normalise_text,
    refs_from_annotation,
    short_of,
    typed_refs,
)
from reconbench_core.extraction.numbering import (
    NumberingScheme,
    RefForm,
    scheme_from_config,
)
from reconbench_core.extraction.vision import (
    SentPage,
    VisionAnnotation,
    VisionReading,
    check_reading,
    vision_document,
)
from reconbench_core.mapping import MappingConfig
from reconbench_core.mapping.links import _type_short_refs_by_pool, _typed_ref_names
from reconbench_core.schema import DocType
from scripts.bench_numbering import SCHEME_FY_MONTH_SERIAL
from tests.unit import test_d4_matching as d4

NONE = NumberingScheme.none()
LEGACY = SCHEME_FY_MONTH_SERIAL
AUG = date(2026, 8, 14)

# (annotation text, model's looks_like, [(type, normalised, short, type_source, text)])
CASES = [
    ("PO/26-27/08-123", "", [("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123")]),
    (
        "PO/26-27/08-123",
        "po_number",
        [("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123")],
    ),
    (
        "PO/26-27/08-123",
        "grn_number",
        [("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123")],
    ),
    ("po 26-27/08-123", "", [("po", "PO/26-27/08-123", "08-123", "pattern", "26-27/08-123")]),
    (
        "po 26-27/08-123",
        "po_number",
        [("po", "PO/26-27/08-123", "08-123", "model", "26-27/08-123")],
    ),
    (
        "po 26-27/08-123",
        "grn_number",
        [("other", "PO/26-27/08-123", "08-123", "none", "26-27/08-123")],
    ),
    ("P0/26-27/08-045", "", [("po", "PO/26-27/08-045", "08-045", "marker", "PO/26-27/08-045")]),
    (
        "P0/26-27/08-045",
        "po_number",
        [("po", "PO/26-27/08-045", "08-045", "marker", "PO/26-27/08-045")],
    ),
    (
        "P0/26-27/08-045",
        "grn_number",
        [("po", "PO/26-27/08-045", "08-045", "marker", "PO/26-27/08-045")],
    ),
    ("26-27/08-123", "", [("po", "PO/26-27/08-123", "08-123", "pattern", "26-27/08-123")]),
    ("26-27/08-123", "po_number", [("po", "PO/26-27/08-123", "08-123", "model", "26-27/08-123")]),
    (
        "26-27/08-123",
        "grn_number",
        [("other", "PO/26-27/08-123", "08-123", "none", "26-27/08-123")],
    ),
    ("27/08-123", "", [("po", "PO/26-27/08-123", "08-123", "pattern", "27/08-123")]),
    ("27/08-123", "po_number", [("po", "PO/26-27/08-123", "08-123", "model", "27/08-123")]),
    ("27/08-123", "grn_number", [("po", "PO/26-27/08-123", "08-123", "pattern", "27/08-123")]),
    ("08-123", "", [("other", "08-123", "08-123", "none", "08-123")]),
    ("08-123", "po_number", [("po", "08-123", "08-123", "model", "08-123")]),
    ("08-123", "grn_number", [("grn", "08-123", "08-123", "model", "08-123")]),
    (
        "servicepur/26-27/08-42",
        "",
        [("service_po", "SERVICEPUR/26-27/08-42", "08-42", "marker", "servicepur/26-27/08-42")],
    ),
    (
        "servicepur/26-27/08-42",
        "po_number",
        [("service_po", "SERVICEPUR/26-27/08-42", "08-42", "marker", "servicepur/26-27/08-42")],
    ),
    (
        "servicepur/26-27/08-42",
        "grn_number",
        [("service_po", "SERVICEPUR/26-27/08-42", "08-42", "marker", "servicepur/26-27/08-42")],
    ),
    (
        "SERVICEPUR/26-27/08-423",
        "",
        [("service_po", "SERVICEPUR/26-27/08-423", "08-423", "marker", "SERVICEPUR/26-27/08-423")],
    ),
    (
        "SERVICEPUR/26-27/08-423",
        "po_number",
        [("service_po", "SERVICEPUR/26-27/08-423", "08-423", "marker", "SERVICEPUR/26-27/08-423")],
    ),
    (
        "SERVICEPUR/26-27/08-423",
        "grn_number",
        [("service_po", "SERVICEPUR/26-27/08-423", "08-423", "marker", "SERVICEPUR/26-27/08-423")],
    ),
    (
        "GRN/ABC/26-27/08-123",
        "",
        [("grn", "GRN/ABC/26-27/08-123", "08-123", "marker", "GRN/ABC/26-27/08-123")],
    ),
    (
        "GRN/ABC/26-27/08-123",
        "po_number",
        [("grn", "GRN/ABC/26-27/08-123", "08-123", "marker", "GRN/ABC/26-27/08-123")],
    ),
    (
        "GRN/ABC/26-27/08-123",
        "grn_number",
        [("grn", "GRN/ABC/26-27/08-123", "08-123", "marker", "GRN/ABC/26-27/08-123")],
    ),
    ("PO 26-27108-081", "", [("po", "PO/26-27/08-081", "08-081", "marker", "PO/26-27/08-081")]),
    (
        "PO 26-27108-081",
        "po_number",
        [("po", "PO/26-27/08-081", "08-081", "marker", "PO/26-27/08-081")],
    ),
    (
        "PO 26-27108-081",
        "grn_number",
        [("po", "PO/26-27/08-081", "08-081", "marker", "PO/26-27/08-081")],
    ),
    ("PO/26-27/1108-081", "", []),
    ("PO/26-27/1108-081", "po_number", []),
    ("PO/26-27/1108-081", "grn_number", []),
    ("26 27/08-123", "", [("po", "PO/26-27/08-123", "08-123", "pattern", "26-27/08-123")]),
    ("26 27/08-123", "po_number", [("po", "PO/26-27/08-123", "08-123", "model", "26-27/08-123")]),
    (
        "26 27/08-123",
        "grn_number",
        [("other", "PO/26-27/08-123", "08-123", "none", "26-27/08-123")],
    ),
    ("0 26-27/08-123", "", [("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123")]),
    (
        "0 26-27/08-123",
        "po_number",
        [("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123")],
    ),
    (
        "0 26-27/08-123",
        "grn_number",
        [("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123")],
    ),
    ("PO/25-26/03-123", "", [("po", "PO/25-26/03-123", "03-123", "marker", "PO/25-26/03-123")]),
    (
        "PO/25-26/03-123",
        "po_number",
        [("po", "PO/25-26/03-123", "03-123", "marker", "PO/25-26/03-123")],
    ),
    (
        "PO/25-26/03-123",
        "grn_number",
        [("po", "PO/25-26/03-123", "03-123", "marker", "PO/25-26/03-123")],
    ),
    ("PO/26-27/13-123", "", [("po", None, None, "marker", "PO/26-27/13-123")]),
    ("PO/26-27/13-123", "po_number", [("po", None, None, "marker", "PO/26-27/13-123")]),
    ("PO/26-27/13-123", "grn_number", [("po", None, None, "marker", "PO/26-27/13-123")]),
    ("PO/26-27/10-123", "", [("po", None, None, "marker", "PO/26-27/10-123")]),
    ("PO/26-27/10-123", "po_number", [("po", None, None, "marker", "PO/26-27/10-123")]),
    ("PO/26-27/10-123", "grn_number", [("po", None, None, "marker", "PO/26-27/10-123")]),
    (
        "PO/26-27/08-123 GRN/ABC/26-27/08-045 07-99",
        "",
        [
            ("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123"),
            ("grn", "GRN/ABC/26-27/08-045", "08-045", "marker", "GRN/ABC/26-27/08-045"),
        ],
    ),
    (
        "PO/26-27/08-123 GRN/ABC/26-27/08-045 07-99",
        "po_number",
        [
            ("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123"),
            ("grn", "GRN/ABC/26-27/08-045", "08-045", "marker", "GRN/ABC/26-27/08-045"),
        ],
    ),
    (
        "PO/26-27/08-123 GRN/ABC/26-27/08-045 07-99",
        "grn_number",
        [
            ("po", "PO/26-27/08-123", "08-123", "marker", "PO/26-27/08-123"),
            ("grn", "GRN/ABC/26-27/08-045", "08-045", "marker", "GRN/ABC/26-27/08-045"),
        ],
    ),
    (
        "08-123 09-456",
        "",
        [
            ("other", "08-123", "08-123", "none", "08-123"),
            ("other", "09-456", "09-456", "none", "09-456"),
        ],
    ),
    (
        "08-123 09-456",
        "po_number",
        [
            ("other", "08-123", "08-123", "none", "08-123"),
            ("other", "09-456", "09-456", "none", "09-456"),
        ],
    ),
    (
        "08-123 09-456",
        "grn_number",
        [
            ("other", "08-123", "08-123", "none", "08-123"),
            ("other", "09-456", "09-456", "none", "09-456"),
        ],
    ),
    ("xPO/26-27/08-123", "", []),
    ("xPO/26-27/08-123", "po_number", []),
    ("xPO/26-27/08-123", "grn_number", []),
    (
        "xservicepur/26-27/08-42",
        "",
        [("service_po", "SERVICEPUR/26-27/08-42", "08-42", "marker", "servicepur/26-27/08-42")],
    ),
    (
        "xservicepur/26-27/08-42",
        "po_number",
        [("service_po", "SERVICEPUR/26-27/08-42", "08-42", "marker", "servicepur/26-27/08-42")],
    ),
    (
        "xservicepur/26-27/08-42",
        "grn_number",
        [("service_po", "SERVICEPUR/26-27/08-42", "08-42", "marker", "servicepur/26-27/08-42")],
    ),
    ("28/04-111", "", []),
    ("28/04-111", "po_number", []),
    ("28/04-111", "grn_number", []),
]


@pytest.mark.parametrize(("text", "looks_like", "expected"), CASES)
def test_the_legacy_scheme_reproduces_the_hardcoded_behaviour(
    text: str, looks_like: str, expected: list[tuple[str, str | None, str | None, str, str]]
) -> None:
    refs = refs_from_annotation(text, looks_like, doc_date=AUG, scheme=LEGACY, page=1)
    assert [(r.type, r.normalised, r.short, r.type_source, r.text) for r in refs] == expected


@pytest.mark.parametrize(("text", "looks_like", "expected"), CASES)
def test_without_a_scheme_nothing_is_normalised_or_named_by_a_short_form(
    text: str, looks_like: str, expected: object
) -> None:
    refs = refs_from_annotation(text, looks_like, doc_date=AUG, scheme=NONE)
    assert all(r.normalised is None and r.short is None and not r.steps for r in refs)
    model_type = {"po_number": "po", "grn_number": "grn"}.get(looks_like)
    if model_type is None:
        assert refs == ()
    else:
        assert [(r.type, r.type_source, r.text) for r in refs] == [
            (model_type, "model", " ".join(text.split()))
        ]


def test_the_legacy_scheme_needs_consecutive_financial_years_and_a_month_that_exists() -> None:
    for text in ("PO/26-28/08-123", "PO/26-27/13-123", "PO/26-27/00-123"):
        (ref,) = refs_from_annotation(text, "po_number", doc_date=AUG, scheme=LEGACY)
        assert ref.type == "po" and ref.normalised is None
    (undated,) = refs_from_annotation("PO/26-27/13-123", "po_number", doc_date=None, scheme=LEGACY)
    assert undated.normalised is None
    (ok,) = refs_from_annotation("PO/26-27/08-123", "po_number", doc_date=None, scheme=LEGACY)
    assert ok.normalised == "PO/26-27/08-123"


def test_without_a_scheme_no_misread_is_repaired_and_no_short_form_exists() -> None:
    assert normalise_text("Po 26 27107 - 077", NONE) == ("Po 26 27107 - 077", ())
    assert short_of("PO/26-27/08-222", NONE) is None
    assert short_of("08-222", NONE) is None
    assert short_of("PO/26-27/08-222", LEGACY) == "08-222"
    notes = [{"kind": "handwritten", "text": "PO/26-27/08-081", "looks_like": "po_number"}]
    (ref,) = typed_refs(notes, doc_date=AUG, scheme=NONE)
    assert ref.normalised is None and ref.type == "po"


def test_a_vision_document_without_numbering_keeps_handwritten_numbers_unnormalised() -> None:
    box = (100, 100, 120, 300)
    reading = VisionReading(
        "invoice",
        annotations=(VisionAnnotation("handwritten", "PO/26-27/08-081", "po_number", 1, box),),
    )
    check = check_reading(reading, pages={1: SentPage(1)})
    plain = vision_document(check, DocType.INVOICE)
    (ref,) = plain.header.extras["typed_refs"]
    assert (ref["type"], ref["normalised"], ref["short"]) == ("po", None, None)
    configured = vision_document(check, DocType.INVOICE, numbering=LEGACY)
    (ref,) = configured.header.extras["typed_refs"]
    assert ref["normalised"] == "PO/26-27/08-081" and ref["short"] == "08-081"


def test_a_short_number_names_a_document_only_under_a_scheme_with_a_short_form() -> None:
    refs = ({"normalised": "08-123", "short": "08-123", "type": "po"},)
    assert _typed_ref_names(refs, "PO/26-27/08-123", LEGACY)
    assert not _typed_ref_names(refs, "PO/26-27/08-123", NONE)
    whole = ({"normalised": "PO/26-27/08-123", "short": None, "type": "po"},)
    assert _typed_ref_names(whole, "PO/26-27/08-123", NONE)  # a whole number still names it


def test_the_pool_typing_of_short_numbers_does_nothing_without_a_scheme() -> None:
    refs = [d4._ref("po", "08-123")]
    documents = (d4._source(1, d4._invoice(refs)),)
    assert _type_short_refs_by_pool(documents, (), NONE) is documents
    assert not NONE.is_short_only("08-123")
    assert LEGACY.is_short_only("08-123") and not LEGACY.is_short_only("PO/26-27/08-123")


def test_a_different_scheme_works_through_the_same_mechanism() -> None:
    scheme = NumberingScheme(
        po=RefForm(template="PUR-{n4}"),
        grn=RefForm(template="RCV/{site}/{n3}", ignore_case=True),
    )
    (po,) = refs_from_annotation("PUR - 0123", "po_number", doc_date=AUG, scheme=scheme)
    assert (po.type, po.normalised, po.short, po.type_source) == ("po", "PUR-0123", None, "marker")
    (grn,) = refs_from_annotation("rcv/ab/045", "", doc_date=AUG, scheme=scheme)
    assert (grn.type, grn.normalised) == ("grn", "RCV/AB/045")
    # Nothing of the legacy shapes is read, and no short form exists.
    assert refs_from_annotation("PO/26-27/08-123", "po_number", doc_date=AUG, scheme=scheme) == ()
    assert short_of("PUR-0123", scheme) is None
    assert normalise_text("PUR - 0123", scheme)[0] == "PUR-0123"  # only the generic repair
    assert refs_from_annotation("PUR-12345", "", doc_date=AUG, scheme=scheme) == ()  # too long


def test_a_year_carrying_scheme_fits_numbers_to_the_invoice_year() -> None:
    scheme = NumberingScheme(po=RefForm(template="ORD/{fy}/{n5}"))
    (this_year,) = refs_from_annotation("ORD/26-27/00012", "", doc_date=AUG, scheme=scheme)
    assert this_year.normalised == "ORD/26-27/00012"
    (too_old,) = refs_from_annotation("ORD/23-24/00012", "", doc_date=AUG, scheme=scheme)
    assert too_old.normalised is None and too_old.type == "po"


@pytest.mark.parametrize(
    "template",
    [
        "PO/{fy}/{mm}-",
        "PO/{xx}-{n3}",
        "PO-{n3}-{n3}",
        "PO-{n3}/",
        "PO-{n0}",
        "{fy}/{fy}-{n3}",
        "PO{-{n3}",
        "",
    ],
)
def test_a_malformed_template_is_rejected(template: str) -> None:
    with pytest.raises(ValidationError):
        RefForm(template=template)


def test_inconsistent_scheme_parts_are_rejected() -> None:
    with pytest.raises(ValidationError):
        NumberingScheme(short="{n3}")  # a short form needs a month
    with pytest.raises(ValidationError):
        NumberingScheme(bare_forms=True)  # needs a PO form
    with pytest.raises(ValidationError):
        NumberingScheme(po=RefForm(template="PUR-{n4}"), bare_forms=True)
    with pytest.raises(ValidationError):
        NumberingScheme(po=RefForm(template="PUR-{n4}"), po_prefix_misreads=("PUR",))


def _body(numbering: object) -> dict[str, Any]:
    import json

    body: dict[str, Any] = json.loads(json.dumps(DEFAULT_CONFIG))
    body["engine"]["numbering"] = numbering
    return body


def test_a_new_workspace_has_no_scheme() -> None:
    assert scheme_from_config(DEFAULT_CONFIG["engine"]["numbering"]).is_empty
    assert ConfigurationBody.model_validate(DEFAULT_CONFIG).engine.numbering.is_empty
    assert mapping_config_from_body(DEFAULT_CONFIG).numbering.is_empty
    assert MappingConfig().numbering.is_empty
    older = _body(None)
    del older["engine"]["numbering"]  # a stored version from before the setting existed
    assert ConfigurationBody.model_validate(older).engine.numbering.is_empty
    assert mapping_config_from_body(older).numbering.is_empty


def test_the_configuration_accepts_the_legacy_scheme_and_carries_it_to_the_link_config() -> None:
    value = LEGACY.model_dump(mode="json")
    body = ConfigurationBody.model_validate(_body(value))
    assert body.engine.numbering == LEGACY
    assert mapping_config_from_body(_body(value)).numbering == LEGACY


def test_the_configuration_rejects_a_malformed_scheme() -> None:
    bad = {**LEGACY.model_dump(mode="json"), "po": {"template": "PO/{fy}/{mm}-"}}
    with pytest.raises(ValidationError):
        ConfigurationBody.model_validate(_body(bad))
    with pytest.raises(ValidationError):
        ConfigurationBody.model_validate(_body({"unknown": 1}))
    # A stored value that is invalid anyway means no scheme, never a half-working one.
    assert scheme_from_config(bad).is_empty
    assert scheme_from_config("text").is_empty
