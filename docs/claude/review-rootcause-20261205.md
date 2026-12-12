# Root-cause report: the six needs-review invoices (run 01a241a3)

Date: 5 Dec 2026. Read-only. No code, data, link or status was changed and no AI call was made.
Values are withheld (project rule: no real invoice data in docs). Tables say how each reading
compares with the printed document and with the PO/GRN instead (`= PO`, `wrong`, `missing`).

## How this was checked

- The original PDFs were fetched from the object store and rendered at 150 DPI. Each page was
  compared by eye with what the OCR reader, the AI reader and the merged version stored.
- Stored data read from the live DB inside a read-only session:
  - the rules (OCR) version, the AI version and the stored AI answer;
  - consensus decisions, cross-check entries and typed handwritten references;
  - current links, the PO/GRN data and the case checks with their proof gaps.
- **Merge replay:** today's merge code was run on each stored AI answer (`validate_vision`, then
  `merge_readings`, in memory). It reproduced every stored merge result below.
- **What-if replay:** the invoices were patched in memory the way each proposed fix would change
  them. Linking and reconciliation were then re-run (`resolve_links`, `evaluate_components`).
- PO/GRN: 9 of the 11 linked POs/GRNs are Tally XML vouchers (exact machine data). The two for
  415a are scanned printouts.

## Summary

| Case | Genuine match? | Root causes (class) | What-if result |
|---|---|---|---|
| 848a | Yes. Every value = PO = GRN | Merge defect (discount "x.xxx %" cell rejected, whole AI line dropped, quantity lost); AI field defect ("Other References" read as the PO number); handwritten PO number misread (FY 26→25) | **Matched** with all three fixed (replayed) |
| 6429 | Yes. Every value = PO = GRN | Merge defect (AI filed the tax-inclusive total as taxable; the lines-vs-taxable check then dropped every correct AI line); OCR defect (₹ glyph read as a digit in header taxes); trust rule (zero-value shipping line needs a PO line) | **Matched** with lines kept, header taxes from lines and the zero line exempt (replayed) |
| 40e3 | Yes. 5 lines, totals = PO = GRN | Trust/proof (invoice number: OCR read O for 0 on page 1, but OCR of the e-way page reads it right; unused); AI handwriting misread (PO year wrong, GRN number garbled), GRN not linked; matching (PO line description carries serial codes, item match 0.60); validation (e-way page lines summed with invoice lines) | **Matched** with all fixed (replayed) |
| 21c2 | Yes. Line, tax, total = PO = GRN | Neither reader read the TOTAL row; OCR read ₹ as 7 in the IGST amount (MATH_ERROR); zero-value shipping line; **a scanned copy of the same GRN and PO is also in the pool** | With totals and zero line fixed: one gap left, the duplicate scanned GRN's link (replayed). Matched once the duplicates are handled (hypothesis) |
| 415a | Content agrees (same day, same amount, same service) | Unregistered supplier: no GSTIN on any of the three, and the proof requires one (policy); PO and GRN exist only as scanned printouts, not in the Tally export (source data); invoice is amount-only while the PO says 1 LOT x rate (rule gap); OCR split the bill number over two lines; handwriting illegible | Not replayed; needs owner decisions first |
| c102 | **No, partly a genuine difference.** All 3 items are on the PO at the same unit price. The invoice adds freight not on the PO; our own GRN records it as a courier line (2 paise apart) | Reported ITEM_NOT_ON_PO is **false** (OCR descriptions cut short; AI lines dropped because of the per-line freight column); TOTAL_MISMATCH is the freight plus the two unaligned lines | Stays in review **for the freight**, unless the owner sets a freight policy |

## Per invoice

### 848a: should match automatically

| Field | Printed | OCR | AI (stored answer) | Final | PO / GRN | Result |
|---|---|---|---|---|---|---|
| Invoice no. | has "/" | "/" read as "I" | right | AI (proved, no look-alike) | n/a | ok |
| Date, GSTINs, taxable, CGST, SGST, total | as printed | right | right | agree | = PO = GRN | ok |
| PO number (printed field) | **empty** | empty | the "Other References" value (the invoice's own serial), labelled "Other References" by the AI itself | AI value kept, unverified | names no PO | **AI field defect** |
| Handwritten PO no. | = PO number | n/a | year misread (26→25), cannot normalise | typed ref without number | = PO | **AI handwriting misread** |
| Handwritten GRN no. | = GRN number | n/a | prefix misread, short form right | typed, short matches GRN | = GRN | ok |
| Line qty | 2 | **missing** | right | **missing** | = PO = GRN | **merge defect** |
| Line rate, discount %, amount | as printed | right | right | OCR values | = PO = GRN | ok |

- **Merge defect:**
  - The discount cell "x.xxx %" is parsed as money: `LINE_CELLS["discount"] = "money"` in `reconbench_core/extraction/vision.py`. It fails and is dropped as `bad_cell`.
  - Without the discount, quantity x rate ≠ amount, so `_standalone_checks` marks the line `line_arithmetic`.
  - `merge.py:_usable_reading` then drops the whole AI line, and `_merge_lines` keeps the OCR line, which has no quantity.
- **Link:**
  - The bogus printed PO ref makes `links.py:_other_reference` true ("names another PO"), so neither D-021 nor B3h promotes.
  - The unnormalised handwritten PO ref also stops D-021.
- **What-if:**
  - Quantity kept and the bogus ref dropped: link stays suggested, 1 gap left.
  - Plus the handwritten PO ref repaired: D-021 auto → **Matched**.

### 6429: should match automatically

| Field | Printed | OCR | AI | Final | PO / GRN | Result |
|---|---|---|---|---|---|---|
| Invoice no., date, GSTIN, total | as printed | right | right | agree | = PO = GRN | ok |
| Header CGST / SGST | equal small amounts | **wrong** (₹ glyph read as a digit; CGST took the total) | not read | OCR values | ≠ | **OCR defect** |
| Taxable | not printed as a total (tax-inclusive "Total Amount" column) | missing | **the tax-inclusive total**, labelled "Total Amount" | dropped | ≠ | **AI field defect** |
| Item line (qty, rate, net, CGST, SGST) | as printed | missing | **all right** | **no lines** | = PO = GRN | **merge defect** |
| Shipping line | rate, equal negative discount, net 0, tax 0 | missing | right | none | not on PO | zero value |

- **Merge defect:**
  - `vision.py:_standalone_checks` marks every line `lines_vs_taxable`, because the AI's "taxable" is the tax-inclusive total.
  - `_usable_reading` drops all lines. Item lines + line taxes do close on the grand total that both readers read.
- **Already right:**
  - Links are AUTO (handwritten PO and GRN numbers).
  - The 4 Dec AI re-read returned the same answer. The model is deterministic, so a re-read cannot help.
- **What-if:**
  - Lines kept and header taxes from the lines: 1 gap left, "line 2 has no PO line" (the zero shipping line).
  - With the zero line exempt: **Matched**.

### 40e3: should match automatically

| Field | Printed | OCR | AI | Final | PO / GRN | Result |
|---|---|---|---|---|---|---|
| Invoice no. | contains "0" | page 1: "O" (look-alike); **page 2 e-way bill: right** | right | AI, unverified (look-alike) | no copy on GRN | **unused evidence** |
| Date, GSTIN, CGST, SGST, total | as printed | right | right | agree | = PO = GRN | ok |
| Taxable | as printed | right | dropped (see below) | OCR | = PO = GRN | ok |
| 5 lines (qty, rate, amount) | as printed | right | right, but dropped | OCR values | = PO = GRN, each line | ok |
| Line 1 description | item + 2 serial codes printed below it | serials not attached to line 1 | n/a | item only | PO line carries the same serial codes | **item match 0.60 (unsure)** |
| Handwritten PO no. | = PO number | n/a | year misread | typed, wrong year, short form right | = PO | **AI handwriting misread** |
| Handwritten GRN no. | = GRN number | n/a | garbled prefix, short form right | not typed, so **no GRN link** | GRN exists, cites the PO | **AI misread + linking gap** |

- **Validation defect:**
  - The AI's 5 e-way-page rows were summed with the 5 invoice rows, so `lines_vs_taxable` dropped all AI lines and the AI taxable.
  - The page itself is labelled `eway_bill`, but `_standalone_checks` runs before page labels exclude lines.
  - No harm here, because the OCR lines are right. It is the same pattern as 6429 and c102.
- **Matching:**
  - The GRN short form also names another supplier's GRN in the pool. It names exactly one GRN of this supplier, and that GRN cites the PO the invoice names.
- **What-if:**
  - Invoice number confirmed and refs repaired: links D-021 auto. Only ITEM_UNSURE is left.
  - With the printed serial codes kept on line 1: **Matched**.

### 21c2: matches on content; blocked by unread totals and duplicate documents

| Field | Printed | OCR | AI | Final | PO / GRN | Result |
|---|---|---|---|---|---|---|
| Invoice no., date, GSTINs | as printed | right | right | agree | = PO = GRN | ok |
| IGST total | TOTAL row | **₹ read as "7"** | not read | OCR (wrong) | ≠ (MATH_ERROR) | **OCR defect** |
| Taxable, grand total | TOTAL row / not printed | not read | not read | missing | n/a | **both readers missed** |
| Item line | as printed | ₹ misreads | right | AI | = PO = GRN (PO tax differs by 1 paisa, PO has round-off) | ok |
| Shipping line | net 0, tax 0 | n/a | right | AI, unverified | not on PO | zero value |

- **Duplicates:**
  - The PO and the GRN for this invoice are each in the pool twice: the Tally XML voucher and a separately uploaded scan (same number, same vendor). The scan copy has no lines and no total.
  - The scanned GRN's own PO link (suggested) adds an open `s2.link_confidence` check to the case. These are the only duplicate PO/GRN numbers in the pool.
- **What-if:**
  - Totals and zero line fixed: D-024 B3h auto link. One gap left: the duplicate GRN's open link.
  - Not replayed further.

### 415a: content agrees; blocked by policy and source data

| Field | Printed | OCR | AI | Final | PO / GRN | Result |
|---|---|---|---|---|---|---|
| Bill no. | wraps over two lines | **tail only** | right | AI, unverified | n/a | **OCR defect** |
| Date, vendor name | as printed | right | right | agree | = PO = GRN, same day | ok |
| Supplier GSTIN | **not printed** (no GST) | n/a | n/a | missing | not printed on PO/GRN either | **genuine absence** |
| Total | printed as TOTAL | missing | read as taxable only | taxable only, grand total missing | = PO = GRN | AI field gap |
| Line | amount only ("labour charges only") | missing | right | AI | PO/GRN: 1 LOT x rate = same amount | **rule gap** (D-026 needs an amount-only PO line) |
| PO / GRN | n/a | scanned printouts of our own Tally documents | PO read by AI only; GRN by OCR only | both "need a check" | not in the Tally XML export | **source data gap** |
| Handwritten refs | very faint, broken up by the scanner | n/a | unreadable | none | n/a | **source quality** |

- The proof requires a valid supplier GSTIN (`engine.py:_proof_gaps`, "supplier GSTIN is missing or invalid"). An unregistered supplier can never pass.
- That is a policy question, not a reading error.

### c102: partly a genuine business difference

| Field | Printed | OCR | AI | Final | PO / GRN | Result |
|---|---|---|---|---|---|---|
| Invoice no. | as printed | right | read on 2 pages, so `page_conflict` | OCR, single reader | n/a | trust gap |
| Customer PO no. (printed) | = PO number | **label not read** | right | AI, unverified | = PO | OCR label gap |
| Taxable, CGST, SGST, total | as printed | right | right | agree | **= GRN exactly**; PO is larger (5 lines, 3 billed) | partial billing |
| 3 item lines: qty, unit price | as printed | right | right, but dropped | OCR | **= PO lines 1, 4, 5** | ok |
| Item descriptions | full text + vendor part no. | **cut to a few words** | full | OCR (cut) | PO text matches the AI text | **extraction defect**, causes the false ITEM_NOT_ON_PO |
| Per-line freight | small amount per line, in a FREIGHT column | right | read as discount/other | in OCR line amount | **not on the PO**; our GRN has a courier line for the same sum (2 paise apart) | **genuine difference** |

- The AI lines used the sub-total column as amount, excluding freight. `lines_vs_taxable` then dropped them all, and the cut OCR descriptions failed alignment for lines 2 and 3.
- **Verdict:** the items, quantities and unit prices agree with the PO. The only real difference is the freight charged on the invoice and not ordered on the PO. Our GRN records the same charge.
- c102 is a **legitimate business exception** (freight not on PO), not an automation failure. But the case shows the wrong reasons today.
- The unlinked invoice 9a81 is from the same supplier and may bill this PO's two remaining lines (not investigated).

## Cross-cutting causes

1. **One failed check discards all of the AI's lines.**
   - `vision.py:_standalone_checks` marks every line when Σ line amounts ≠ the AI taxable.
   - `merge.py:_usable_reading` then drops every marked line.
   - Hit 6429 (taxable label confusion), 40e3 (e-way rows summed) and c102 (freight column). On 848a, one bad cell dropped its line the same way.
2. **The ₹ glyph read as a digit by OCR** on two marketplace-layout invoices (21c2, 6429). It breaks header taxes and line amounts.
3. **Handwritten numbers with the wrong year or a garbled prefix** (848a, 40e3): the short form is right, but only full numbers are used.
4. **Evidence already stored but unused:** the e-way page reading of the invoice number (40e3); the printed serial rows under a line (40e3).
5. **Zero-value fully discounted lines** (shipping) count as lines needing a PO line (21c2, 6429).
6. **Duplicate PO/GRN documents** (scan + Tally voucher of the same document) add open links (21c2).
7. **Policy / source data:** unregistered supplier, services PO/GRN missing from the Tally export (415a); freight not on PO (c102).

## Proposed implementation plan (awaiting approval)

Ordered by matches gained per risk. Every step: no AI calls; stored answers re-merged with
`scripts/remerge_stored_ai.py` (consensus version bump), then relink and a new run.

| # | Change | Cases | Reuses | Hard-zero guard / regression tests |
|---|---|---|---|---|
| 1 | Line checks mark only what failed: (a) a discount cell with "%" parsed as a percent and used in `_line_consistent`; (b) lines on pages labelled e-way/other excluded from `lines_vs_taxable`; (c) when lines + line taxes close on a grand total both readers read, mark the taxable field (label confusion), not the lines; (d) when a per-line freight/charges column explains the difference exactly, mark nothing and keep the AI line's taxable value | 848a, 6429, 40e3, c102 | `_line_consistent`, page kinds (`_FOREIGN_PAGES`), D-019 tax math (`verify.rank_totals`) | Tests: percent and money discounts; e-way rows; label confusion that does NOT close stays marked; freight column that does not explain the gap stays marked |
| 2 | A header tax read by OCR alone that breaks arithmetic which two-reader values and the AI lines satisfy is left out and taken from line-tax sums; a grand total derived from lines + line taxes counts only when it also equals the GRN total | 6429, 21c2 | D-019 arithmetic proof, b17 derived totals | Test: a derived total that ≠ GRN is never trusted; an OCR tax that agrees is never replaced |
| 3 | An AI `po_ref` whose own label is "Other References" (or another non-PO label) is not a PO reference | 848a | vision label handling | Test: a real PO number under that label still names the PO only if it equals a pool PO |
| 4 | Handwritten ref repair by pool (extends D-026): a typed PO/GRN ref with an impossible year or garbled prefix but a right short form is resolved only when the short form names exactly one PO/GRN of this supplier and the GRN→PO chain agrees | 848a, 40e3 | `_type_short_refs_by_pool`, `_cites_po`, D-021 | Tests: short form naming 2 supplier docs; chain disagreeing; another supplier's doc with the same short form |
| 5 | Proof evidence already stored: invoice number confirmed when the OCR text of an e-way page prints the same number and the same date; serial rows printed under a line join that line (or serial-like codes are ignored in alignment); zero-value line (amount 0, taxes 0, discount = rate) exempt from the PO-line leg | 40e3, 6429, 21c2 | D-025 `_pairing_text`, `align` spec tokens | Tests: e-way number differing by one character; zero line with non-zero tax; serial on one side only |
| 6 | Duplicate PO/GRN: a scanned copy with the same number and vendor as a Tally voucher goes to duplicate hold and leaves linking | 21c2 | `duplicate_hold`, natural keys | Test: same number but different vendor or content is not held |
| 7 | Owner decisions (no code until decided): (a) unregistered suppliers: may the proof use vendor identity from the vendor record when no GSTIN is printed anywhere? (b) export the services PO/GRN series from Tally; (c) freight policy: accept freight on an invoice when our own GRN records the same charge within Rs 1? | 415a, c102 | n/a | n/a |
| 8 | Later: OCR ₹-glyph repair on the marketplace layout, accepted only when repaired amounts close the row arithmetic; OCR label for "Customer PO Number"; bill number wrapped over two lines | 21c2, 6429, c102, 415a | pen-repair pattern (arithmetic gate) | Bench before/after, OCR lab set |

### Verification for every step

- Unit and scenario tests per rule, including the hard-zero cases above. Mutation-check each new rule.
- Offline suite, `make accuracy-bench` (gate pass, hard zeros 0, no metric below baseline) and focused integration tests.
- Read-only live replay before deploy: link and status diffs only on the intended cases. Each new Matched pair checked field by field against PO and GRN, as for D-025/D-026.
- Deploy only on the owner's go. Then remerge (0 AI calls), relink, run, and compare with the replay.

### Expected impact

| Step | Matched | Needs review | Basis |
|---|---|---|---|
| Now | 14 | 6 | run 01a241a3 |
| Steps 1–5 | 17 (848a, 6429, 40e3) | 3 | what-if replay, each Matched |
| + step 6 | 18 (21c2) | 2 | replay shows one gap left; hypothesis |
| + owner decisions 7a/7b | possibly 19 (415a) | 1 | depends on policy and the export |
| c102 | stays in review | n/a | genuine freight difference; correct reason codes after step 1 |

Unlinked (7) not covered here.
