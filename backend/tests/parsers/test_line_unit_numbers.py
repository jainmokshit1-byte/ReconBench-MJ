"""KI-021: a line's own unit word may trail its quantity and rate. Synthetic data."""

from __future__ import annotations

from decimal import Decimal

from reconbench_core.parsers import ParseResult, parse
from reconbench_core.schema import DocType

MARK = "&#4;"


def _entry(qty: str, rate: str, amount: str = "-1800.00") -> str:
    return (
        "<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>Item X</STOCKITEMNAME>"
        f"<ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE><RATE>{rate}</RATE>"
        f"<AMOUNT>{amount}</AMOUNT><ACTUALQTY> {qty}</ACTUALQTY>"
        f"<BILLEDQTY> {qty}</BILLEDQTY></ALLINVENTORYENTRIES.LIST>"
    )


def _parse(kind: str, entry: str, amount: str = "1800.00") -> ParseResult:
    voucher = (
        f'<VOUCHER VCHTYPE="{kind}" ACTION="Create"><DATE>20260805</DATE>'
        f"<VOUCHERTYPENAME>{kind}</VOUCHERTYPENAME><VOUCHERNUMBER>N-1</VOUCHERNUMBER>"
        "<PARTYLEDGERNAME>Vendor One</PARTYLEDGERNAME>"
        f"<REFERENCE>PO-1</REFERENCE><VCHGSTCLASS>{MARK} Not Applicable</VCHGSTCLASS>"
        + entry
        + "<LEDGERENTRIES.LIST><LEDGERNAME>Vendor One</LEDGERNAME>"
        f"<ISPARTYLEDGER>Yes</ISPARTYLEDGER><AMOUNT>{amount}</AMOUNT></LEDGERENTRIES.LIST>"
        "</VOUCHER>"
    )
    text = (
        "<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA>"
        "<REQUESTDESC><REPORTNAME>All Masters</REPORTNAME></REQUESTDESC><REQUESTDATA>"
        f'<TALLYMESSAGE xmlns:UDF="TallyUDF">{voucher}</TALLYMESSAGE>'
        "</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"
    )
    return parse(text.encode("utf-16"), {"file_format": "xml"})


def _codes(result: ParseResult) -> list[str]:
    return [w.code for w in result.warnings]


def test_month_unit_after_quantity_is_read() -> None:
    result = _parse("Purchase Order", _entry("12 MNTH", "150.00/MNTH", "-1800.00"))
    [document] = result.documents
    assert document.header.doc_type is DocType.PO
    line = document.lines[0]
    assert line.quantity is not None and line.quantity.value == Decimal("12")
    assert line.rate is not None and line.rate.value == Decimal("150.00")
    assert line.uom is not None and line.uom.value == "MNTH"
    assert "INVALID_NUMBER" not in _codes(result)


def test_lot_unit_with_spaced_slash_rate_is_read() -> None:
    result = _parse("Purchase Order", _entry("180 LOT", "10.00 / LOT"))
    line = result.documents[0].lines[0]
    assert line.quantity is not None and line.quantity.value == Decimal("180")
    assert line.rate is not None and line.rate.value == Decimal("10.00")
    assert "INVALID_NUMBER" not in _codes(result)


def test_box_unit_on_a_receipt_note_is_read() -> None:
    result = _parse("Receipt Note", _entry("1 BOX", "1800.00/BOX"))
    [document] = result.documents
    assert document.header.doc_type is DocType.GRN
    line = document.lines[0]
    assert line.quantity is not None and line.quantity.value == Decimal("1")
    assert line.rate is not None and line.rate.value == Decimal("1800.00")


def test_unit_that_differs_from_the_lines_own_unit_still_fails() -> None:
    result = _parse("Purchase Order", _entry("12 MNTH", "150.00/LOT"))
    line = result.documents[0].lines[0]
    assert line.quantity is None and line.rate is None
    assert "INVALID_NUMBER" in _codes(result)


def test_existing_fixed_list_units_are_unchanged() -> None:
    result = _parse("Purchase Order", _entry("200 Nos", "9.00/Nos", "-1800.00"))
    line = result.documents[0].lines[0]
    assert line.quantity is not None and line.quantity.value == Decimal("200")
    assert line.rate is not None and line.rate.value == Decimal("9.00")
    assert "INVALID_NUMBER" not in _codes(result)


def test_header_total_is_unchanged() -> None:
    result = _parse("Purchase Order", _entry("12 MNTH", "150.00/MNTH"))
    total = result.documents[0].header.grand_total
    assert total is not None and total.value == Decimal("1800.00")


def test_csv_line_with_its_own_unit_word() -> None:
    csv = (
        "doc_type,doc_no,doc_date,vendor_name,description,quantity,uom,rate,amount\n"
        "invoice,INV-1,2026-08-05,Vendor One,Service,12 MNTH,MNTH,150.00/MNTH,1800.00\n"
        "invoice,INV-1,2026-08-05,Vendor One,Other,3 KGX,KG,10.00,30.00\n"
    )
    result = parse(csv.encode(), {"file_format": "csv"})
    lines = result.documents[0].lines
    assert lines[0].quantity is not None and lines[0].quantity.value == Decimal("12")
    assert lines[0].rate is not None and lines[0].rate.value == Decimal("150.00")
    assert lines[1].quantity is None


def test_a_unit_that_is_a_digit_never_eats_a_digit() -> None:
    # A scanned unit column misread as "1" must not turn quantity 51 into 5.
    csv = (
        "doc_type,doc_no,doc_date,vendor_name,description,quantity,uom,rate,amount\n"
        "invoice,INV-1,2026-08-05,Vendor One,Item,51,1,10.00,510.00\n"
    )
    line = parse(csv.encode(), {"file_format": "csv"}).documents[0].lines[0]
    assert line.quantity is not None and line.quantity.value == Decimal("51")
