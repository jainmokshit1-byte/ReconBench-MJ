"""D-031: an attached e-way bill's printed number settles a doubtful invoice number.

Only where the AI and the OCR read the number apart by a look-alike character (or only
the AI read it), the date is read the same by both, and one e-way page prints exactly one
candidate with the invoice date. Synthetic values.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from reconbench_core.extraction.consensus import FieldKey
from reconbench_core.extraction.extract import fold_lookalikes
from reconbench_core.extraction.merge import (
    EWAY_PRINTS_KEY,
    SECOND_READING_KEY,
    merge_readings,
    second_reading_needs,
)
from reconbench_core.schema import Document, FieldOrigin
from tests.unit.test_pd2e_merge import _ai, _check, _cross, _field, _ocr

A = "INV-0017"  # digit zero
B = "INV-O017"  # letter O
DAY = date(2025, 5, 1)
_DAY = DAY.isoformat()


def _print(number: str, *dates: str, page: int = 2) -> dict[str, Any]:
    return {"page": page, "doc_no": number, "dates": list(dates)}


def _merge(
    prints: list[dict[str, Any]] | None,
    *,
    ai: str | None = A,
    ocr: str | None = B,
    ocr_date: Any = DAY,
    ai_date: Any = DAY,
) -> Document:
    fields = [_ai("doc_date", "date", "01/05/2025", ai_date)] if ai_date else []
    if ai:
        fields.insert(0, _ai("doc_no", "doc_no", ai, ai))
    ocr_values = {name: value for name, value in (("doc_no", ocr), ("doc_date", ocr_date)) if value}
    document = _ocr(ocr_values)
    if prints is not None:
        extras = {**document.header.extras, EWAY_PRINTS_KEY: prints}
        document = document.model_copy(
            update={"header": document.header.model_copy(update={"extras": extras})}
        )
    return merge_readings(document, _check(*fields)).document


def _doc_no(document: Document) -> str:
    assert document.header.doc_no is not None
    return str(document.header.doc_no.value)


def _settled(document: Document) -> bool:
    entry = _cross(document, "header:doc_no")
    assert (entry.get(SECOND_READING_KEY) is None) == (entry.get("second_reading_source") is None)
    return entry.get(SECOND_READING_KEY) == "agree"


def test_the_page_prints_the_ai_number_with_the_invoice_date() -> None:
    document = _merge([_print(A, _DAY)])
    entry = _cross(document, "header:doc_no")
    assert _settled(document) and entry["second_reading_source"] == "eway_page"
    assert entry["outcome"] == "disagree"  # both readings stay visible
    assert _doc_no(document) == A
    assert document.header.doc_no is not None
    assert document.header.doc_no.origin is FieldOrigin.AI


def test_the_page_prints_the_ocr_number_so_the_ocr_value_is_selected() -> None:
    document = _merge([_print(B, _DAY)])
    assert _settled(document) and _doc_no(document) == B
    assert document.header.doc_no is not None
    assert document.header.doc_no.origin is FieldOrigin.OCR
    assert document.needs_verification


def test_an_ai_only_number_printed_on_the_page_is_settled() -> None:
    document = _merge([_print(A, _DAY)], ocr=None)
    assert _cross(document, "header:doc_no")["outcome"] == "ai_only"
    assert _settled(document) and _doc_no(document) == A


def test_a_printed_number_with_an_other_case_and_separator_is_the_same_number() -> None:
    assert _settled(_merge([_print("inv/0017", _DAY)]))


def test_the_page_prints_neither_candidate() -> None:
    assert not _settled(_merge([_print("INV-9999", _DAY)]))


def test_the_page_prints_both_candidates() -> None:
    document = _merge([_print(A, _DAY), _print(B, _DAY)])
    assert not _settled(document) and _doc_no(document) == A


def test_the_date_differs() -> None:
    assert not _settled(_merge([_print(A, "2025-05-02")]))


def test_the_date_is_missing_on_the_page() -> None:
    assert not _settled(_merge([_print(A)]))


def test_the_date_is_on_another_print_than_the_number() -> None:
    assert not _settled(_merge([_print(A, "2025-05-02"), _print("TRN-5", _DAY)]))


def test_the_readers_do_not_agree_on_the_invoice_date() -> None:
    assert not _settled(_merge([_print(A, _DAY)], ocr_date=date(2025, 5, 3)))
    assert not _settled(_merge([_print(A, _DAY)], ocr_date=None))  # AI only
    assert not _settled(_merge([_print(A, _DAY)], ai_date=None))  # OCR only


def test_there_is_no_eway_page() -> None:
    assert not _settled(_merge(None))
    assert not _settled(_merge([]))


def test_a_lookalike_of_both_candidates_is_not_folded() -> None:
    # "INV-OO17" is neither candidate and looks like both: nothing is settled.
    document = _merge([_print("INV-OO17", _DAY)])
    assert not _settled(document) and _doc_no(document) == A


def test_another_number_that_could_match_stops_the_rule() -> None:
    # A longer number holding the candidate, and a look-alike of it, on the same page.
    assert not _settled(_merge([_print(A, _DAY), _print("INV-00170", _DAY)]))
    assert not _settled(_merge([_print(A, _DAY), _print("INV-OO17", _DAY)]))


def test_an_unrelated_number_on_the_page_does_not_stop_the_rule() -> None:
    assert _settled(_merge([_print(A, _DAY), _print("EWB-55", _DAY)]))


def test_the_number_and_its_agreeing_readers_are_not_touched() -> None:
    document = _merge([_print(A, _DAY)], ai=A, ocr=A)
    assert _cross(document, "header:doc_no")["outcome"] == "agree"
    assert not _settled(document)


def test_the_entry_carries_no_extra_keys_without_the_rule() -> None:
    document = _merge(None)
    assert set(_cross(document, "header:doc_no")) == {"field", "outcome", "ai", "ocr", "reason"}


def test_a_settled_number_is_not_read_again_by_the_crop() -> None:
    check = _check(
        _ai("doc_no", "doc_no", "INV-778", "INV-778"),
        _ai("doc_date", "date", "01/05/2025", DAY),
    )
    document = _ocr({"doc_date": DAY})
    extras = {**document.header.extras, EWAY_PRINTS_KEY: [_print("INV-778", _DAY)]}
    document = document.model_copy(
        update={"header": document.header.model_copy(update={"extras": extras})}
    )
    merged = merge_readings(document, check).document
    entry = _cross(merged, "header:doc_no")
    assert entry["outcome"] == "ai_only" and entry[SECOND_READING_KEY] == "agree"
    assert FieldKey("header", "doc_no") not in {
        need.key for need in second_reading_needs(merged, check)
    }


def test_the_lookalike_fold_keeps_the_candidates_apart_only_without_folding() -> None:
    assert fold_lookalikes(A) == fold_lookalikes(B)
    assert A != B


# --- the rules reading keeps what the e-way page prints --------------------------------------


def _layout(body_text: str | None) -> Any:
    from reconbench_core.extraction.extract import extract_document
    from reconbench_core.extraction.layout import DocumentLayout
    from reconbench_core.schema import DocType
    from tests.unit.test_extraction_core import Word, _invoice, _page, _row

    pages = [_invoice().pages[0]]
    if body_text is not None:
        title = [Word("e-Way", 900, 120, 1100, 180), Word("Bill", 1130, 120, 1250, 180)]
        pages.append(_page(2, [title, _row(400, (100, body_text))]))
    extraction = extract_document(
        DocumentLayout(tuple(pages), len(pages)), doc_type=DocType.INVOICE
    )
    assert extraction is not None
    return extraction.document.header.extras


def test_the_rules_reading_keeps_the_number_and_date_an_eway_page_prints() -> None:
    extras = _layout("Document Details: Tax Invoice - SYN-INV-0O42 - 05/08/2026")
    assert extras[EWAY_PRINTS_KEY] == [
        {"page": 2, "doc_no": "SYN-INV-0O42", "dates": ["2026-08-05"]}  # letter O kept as read
    ]


def test_the_rules_reading_has_no_eway_prints_without_an_eway_page() -> None:
    assert EWAY_PRINTS_KEY not in _layout(None)


def test_a_number_a_person_typed_is_never_settled_or_replaced() -> None:
    document = _ocr({"doc_date": DAY}, doc_no=_field("INV-O017", source="manual"))
    extras = {**document.header.extras, EWAY_PRINTS_KEY: [_print(A, _DAY)]}
    document = document.model_copy(
        update={"header": document.header.model_copy(update={"extras": extras})}
    )
    check = _check(_ai("doc_no", "doc_no", A, A), _ai("doc_date", "date", "01/05/2025", DAY))
    merged = merge_readings(document, check).document
    assert _cross(merged, "header:doc_no")["outcome"] == "person_kept"
    assert not _settled(merged) and _doc_no(merged) == B


def test_a_number_the_ai_left_out_is_not_settled_by_the_page() -> None:
    document = _merge([_print(B, _DAY)], ai=None)
    assert _cross(document, "header:doc_no")["outcome"] == "ocr_kept"
    assert not _settled(document)


def test_both_candidates_equal_after_canonicalisation_settle_nothing() -> None:
    # "INV/0017" and "INV-0017" differ as text but are one number: the page cannot pick.
    document = _merge([_print("INV-0017", _DAY)], ai="INV/0017", ocr="INV-0017")
    assert _cross(document, "header:doc_no")["outcome"] == "disagree"
    assert not _settled(document)
