# Invoice cross-check against the real documents (2 Dec 2026)

Owner's go to read the real invoices, POs and GRNs. Read-only (DB session read-only, files
fetched from the object store into the session scratchpad), 0 AI calls. 4 Sonnet agents read
the PDFs; key claims re-checked against the app data by Claude. No real values here; invoice
index N = position in the sorted invoice ids of the 2 Dec live run (private mapping in the
session scratchpad).

## Verdicts on the 28 problem flags of 17 invoices (E0 measurement)

| Problem (flag count) | Real / data missing | App reading error | App rule error |
|---|---|---|---|
| No PO link (7) | 7: 2 cite July POs (outside the app's Aug-Oct PO range); 5 cite handwritten service-purchase POs (a separate PO series: the app holds 1 such PO against 703 normal POs) | 0 | 0 |
| Invoice line with no PO line (10) | 6: consequence of the missing PO | 2: bank footer read as a line + round-off merged into a line; group/summary row read as a goods line | 2: quantity and rate equal the PO but the line amount carries spread freight (numbers rule needs equal amount); zero-net shipping row flagged not on PO |
| Totals don't add up (6) | 0 (every paper invoice adds up) | 6: header tax/taxable/grand total missed or wrong (5); duplicate copy page read as extra line (1) | 0 |
| Missing quantity/amount/PO rate (5) | 2: lump-sum lines on paper and PO | 3: Tally XML PO lines without quantity/rate (KI-021, 2 invoices); "2 PCS" quantity not read (1) | 0 |
| **Total 28** | **15** | **11** | **2** |

## Other errors seen (not flagged by the app)
- Quantity and rate swapped on a 1-line invoice (amount right, nothing flagged).
- False duplicate suspicion between two invoices with the same amount but different number,
  date and description.
- Handwritten PO numbers kept only as annotations, not as PO references (5 invoices); one
  handwritten year misread; "Other References" taken as a PO reference (1).
- One invoice with many missed quantities and wrong rates on a dense 10-line scan.

## Actions
1. Owner: upload the July POs and the service purchase PO/GRN series (7 invoices).
2. Code: KI-021 Tally quantity parse (done, live 2 Dec); duplicate copy page (KI-022, done 2 Dec);
   invoice junk rows (bank/round-off, group row); header totals; numbers rule with spread
   freight; zero-net rows.
