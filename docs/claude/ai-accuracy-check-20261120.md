# AI reading accuracy check, 20 Nov 2026 (counts only)

Owner's go to compare the live AI reading with the printed invoices. 24 AI-read invoice PDFs from the 19 Nov live upload (37 pages). The printed values were read by Claude from page images; the system's values were read from the live database (current document version, read-only). No values are kept here; the per-invoice truth file stayed in the session scratchpad (not in the repo).

"System" = the value the app holds after the AI reading (AI value, or the OCR value where the merge kept OCR). "AI" = the AI's own answer where it gave one. "OCR" = the OCR reading of the same page.

## Header fields

| Field | System right | Wrong | Missing | AI right / answered | OCR right / read |
|---|---|---|---|---|---|
| Invoice number | 24/24 | 0 | 0 | 22/22 | 19/24 |
| Invoice date | 24/24 | 0 | 0 | 24/24 | 24/24 |
| Supplier GSTIN | 23/24 | 0 | 1 | 20/20 | 22/22 |
| Buyer GSTIN | 23/23 | 0 | 0 | 18/18 | 23/23 |
| Taxable total | 21/24 | 1 | 2 | 13/13 | 19/20 |
| CGST | 20/21 | 1 | 0 | 19/19 | 19/20 |
| SGST | 20/21 | 1 | 0 | 19/19 | 18/19 |
| IGST | 2/3 | 0 | 1 | 2/2 | 1/2 |
| Grand total | 24/24 | 0 | 0 | 20/20 | 22/23 |
| **All** | **181/188 (96%)** | **3** | **4** | **157/157** | **167/177** |

- The AI gave no wrong header value. All 3 wrong system values are OCR values the merge kept because the AI did not read that field (`ocr_kept`, reason `not_read`): one taxable total read as 0, and CGST/SGST where the rupee sign was read as a leading 1.
- Values both readers agreed on (143): all right. So the D-016 auto-verify of agreeing values made no wrong value on this set.
- Disagreements (7: invoice number 5, grand total 1, IGST 1): the AI was right 7 of 7, OCR 0 of 7.

## PO number

- Printed PO number (5 invoices): 5/5 right.
- Handwritten PO number (19 invoices): 0/19 right. 16 not read; 3 wrong: '/' read as '1' in a handwritten number; a printed "Cust PO" field that holds a receipt number, not the buyer's PO; the vendor's "Other References" number taken as a PO.

## Line items (62 printed lines)

- Line amount found: 61/62 (the one miss: a one-line invoice whose header totals were also not read).
- Quantity right: 49/58; rate right: 50/58. Almost all misses are on one 5-page dot-matrix invoice (8 lines: quantity not read, rates garbled); without it: quantity and rate each 1 miss.
- 3 extra lines read that are not item lines.

## Raw model answer audit (28 Nov 2026)

Same 24 invoices, owner's audit format (one JSON per invoice, kept outside the repo). "Extracted" here is the model's own raw answer (`ai_cache.response` joined by `ai_request.cache_key`; `ai_request.ai_cache_id` is empty for these requests), not the value the system kept. 11 fields per invoice, 264 in all:

- correct 206, correct_null 25, partial 24, wrong 3, missing 3, hallucinated 3.
- Error types: wrong_field_picked 21, format_error 2, digit_confusion 2, missing_chars 2, extra_chars 1, other 2.
- Most partials are a right value plus a second value for the same field from another page or field: attached e-way bill pages (4 pages; one e-way bill belongs to a different invoice), the grand total or tax total given as taxable total, per-line taxes given as header CGST/SGST, total GST given as IGST.
- Handwritten PO numbers: the model reads them as `annotations` (`looks_like` = po_number or service_po_number): 17/19 right, 2 partial ('/' read as '1'). The system does not take annotation PO numbers into `po_refs`, so the app shows 0/19 (see above). Printed PO numbers 5/5.
- Lines: 62 printed rows, 57 fully right, 4 with errors, 1 missed; 11 extra rows, 7 of them copied from attached e-way bill pages.
- All 11 fields correct on 9 of 24 invoices.

## What this means

- High confidence for invoice number, date, GSTINs, grand total and tax amounts that the AI read; when the AI and OCR disagree on these, the AI was right every time here.
- Gaps: fields the AI skipped fall back to OCR, which causes the only wrong header values; handwritten PO numbers are not read; dense multi-page dot-matrix line tables.
- n = 24 invoices from 15 suppliers, several from the same supplier; not enough for an accuracy claim (accuracy-plan §2.2).
