"""Document numbers with OCR edge junk: a form-line underscore or a stray quote mark."""

from reconbench_core.extraction.extract import accept_doc_no


def test_leading_underscore_from_a_form_line_is_dropped() -> None:
    assert accept_doc_no("_ABCPL/26-27/1234") == "ABCPL/26-27/1234"


def test_trailing_quote_marks_are_dropped() -> None:
    assert accept_doc_no('SEP-101/26-27 |"') == "SEP-101/26-27"
    assert accept_doc_no("INV-77‘") == "INV-77"


def test_inner_characters_are_kept() -> None:
    assert accept_doc_no("A_B/12") == "A_B/12"
