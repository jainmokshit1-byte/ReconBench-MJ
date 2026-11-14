# Verify-by-match: silent measurement on live (13 Nov 2026)

Measurement only (plan step P2-b, decision D-013). The live database was read through
connections the server itself marks read-only; nothing was written, no model provider was
called, and only counts were printed: no value, name, file name or id.

Script: `scripts/proof_shadow_report.py` (tested by
`backend/tests/integration/test_proof_shadow_report.py`). Engine 0.1.20, commit `5ddbca1`.

How it was run (one-off container, new code mounted read-only, the app's own connection):

```
docker run --rm --network reconbench_default -e RB_DATABASE_URL=<the worker's own value> \
  -e PYTHONPATH=/app/backend -v <repo>/backend/reconbench_core:/app/backend/reconbench_core:ro \
  -v <repo>/backend/reconbench_app:/app/backend/reconbench_app:ro -v <repo>/scripts:/app/scripts:ro \
  reconbench-worker /app/backend/.venv/bin/python /app/scripts/proof_shadow_report.py --run-date 2026-11-13
```

## What was compared

- **Before a person:** each invoice's original AI reading, with every person's verification
  ignored and its PO links put back to "suggested", rule ON.
- **After people:** the documents as they are now, rule OFF. This is the truth.
- "Would be wrong" = proved before a person, but a person later changed a payment value or
  the case did not end Matched.

## Result

| item | count |
|---|---|
| invoices ready now (all readers) | 11 |
| invoices read by AI | 7 |
| would go straight through (proved, no person) | **0** |
| would be wrong | **0** |
| not proved (a person still checks, as today) | 7 |
| of the 7, ended Matched after people verified | 3 |
| of those 3, a person changed no payment value | 0 |
| proved if only the PO link is confirmed by a person | 0 |

Final status of the 7: 3 matched, 2 unlinked, 1 exception, 1 needs_review.

### What stopped the rule (number of invoices; one invoice can have several)

| gap | invoices |
|---|---|
| a line has no PO line | 3 |
| the PO link needs a person (handwritten, content or below the threshold) | 3 |
| invoice number rests on one unchecked reading | 2 |
| grand total rests on one unchecked reading | 2 |
| PO number is not a printed reference both readers read | 2 |
| a line has another open check | 2 |
| a line's item match is not sure | 2 |
| no PO link at all | 2 |
| amount is not quantity x PO rate | 1 |
| a line has no quantity, amount or PO rate | 1 |
| the invoice's own sums do not close (taxable, grand total, tax, total vs expected) | 1 each |
| the readers disagree (CGST, SGST, a line quantity) | 1 each |

Gaps per invoice: 2 gaps on 3 invoices, 4 on 2, 5 on 1, 10 on 1.

### The three invoices that ended Matched

| invoice | what stopped the rule |
|---|---|
| A | invoice number read by one reader only + PO number not a printed reference both readers read |
| B | invoice number read by one reader only + PO link needs a person + item match not sure + an open line check |
| C | grand total read by one reader only + PO link needs a person + a line without quantity/rate + readers disagree on a line quantity |

## Reading of the result

- **Safe:** the rule proved nothing it should not have. 0 wrong on 7.
- **No gain yet on these invoices:** 0 of 7 would have gone through, even with the PO link
  confirmed by a person. In all three invoices that ended Matched, a person had changed a
  payment-related value, so a person was needed.
- **The blockers are reading and linking, not the review rules:**
  1. the PO number is handwritten or was not read the same by both readers (5 of 7);
  2. the invoice number or grand total was read by the AI only (4 of 7);
  3. line reading: missing quantity or rate, unsure item match, sums that do not close.
- **Sample:** 7 invoices. It shows where the rule stops, not how often it will fire on
  cleaner invoices (printed PO number, values both readers read).

## Not done / limits

- The pre-person links are today's links set back to "suggested"; the links mapping would
  have made before any person's change were not recomputed.
- Invoices read by rules only (4) are not measured: they have no AI reading to prove.
- No larger batch was run; no AI call was made.

## Second run, 14 Nov 2026 (after b22, D130; read-only, counts only)
- Since the deploy: 12 files parsed, 451 PO and 451 GRN documents, 10 invoices read by AI (14 company-server requests, all succeeded), 0 log errors.
- All AI-read invoices now (17): 1 would go straight through, 16 not proved, 0 would be wrong. The one proved invoice is today stopped only by the three checks the proof lifts (`s1.ai_values_verified`, `s1.extraction_gate`, `s2.link_confidence`); nobody has checked it yet, so its values are not confirmed by a person.
- Script fix: a proved invoice that only waits for those three checks was counted as "WOULD BE WRONG: the case did not end Matched". It is now counted as "proved, and today it only waits for a person's check"; the open checks are listed.
- Second reading on the 10 new invoices: asked 3 times (invoice number 2, PO number 1), outcome `disagree` all 3 times, so it helped on none. Cause unknown: the crop text is not stored. The other anchors: date 10 of 10 and GSTIN 9 of 10 read the same by both readers; invoice number 7 same, 1 different; grand total 7 same, 3 different; PO number 1 same, 7 from OCR only (the AI gave none), 2 from the AI only.
- Main gaps over the 16 (an invoice can have several): no PO line for an invoice line 11; invoice number on one reading 5; grand total on one reading 5; PO link missing or unsure 5 each; line link needs a person 4; totals do not close 3; readers disagree on a line quantity 3.
- Cause of the 3 second-reading disagreements (14 Nov, read-only replay with the same page render): the AI's boxes came with the axes swapped, so the re-read cropped another part of the page. With the axes turned, both invoice numbers agree; the PO number still disagrees (cause not found). Over all stored AI answers, 27 of 28 pages came x-first. Fixed in code for new readings (`ai/vision.py:merge_page_answers`), not deployed.

## Third run, 14 Nov 2026 (after b23, D131; read-only, counts only)
- The owner removed and re-uploaded the 10 scans; all 10 were read by AI again (10 requests, all succeeded, 0 log errors). The worker logged a turned page on every one of the 10 answers (`vision_box_order`).
- Second reading now: invoice number asked 2 times, `agree` 2 times (before the box fix: `disagree` 2 times). PO number asked once, still `disagree` (cause not found).
- All AI-read invoices (17): 1 would go straight through, 16 not proved, 0 would be wrong. Same totals as the second run; "invoice number on one reading" fell from 5 to 3.
- Why 11 invoices have a line with no PO line (per-invoice diagnostic, no values):
  - 4 invoices have no PO link at all.
  - 4 invoices are linked to a PO that was read without any lines. All 451 POs and all 451 GRNs of the files uploaded on 13 Nov evening have 0 lines; the 251 POs and 250 GRNs uploaded earlier all have lines.
  - Cause: the two new files are a different Tally export. The earlier files hold full vouchers (`VOUCHER` with `ALLINVENTORYENTRIES.LIST`). The new ones are a columnar register (`DBC...` tags, one row per voucher with a total quantity and amount, no item rows). No parser can get item lines from them; they need to be exported again as vouchers.
  - 3 invoices have an item that is not on the linked PO or an unsure item match.
- PO numbers on the 17 AI-read invoices: 6 have none read in the header, 7 have one or more read but none equal to a PO number in the app (PO not uploaded, or misread; not told apart), 4 have every number equal to a PO in the app.

## Root-cause check of reader disagreements, 14 Nov (read-only, counts only)

17 AI-read invoices (16 August/September scans; 2 re-uploaded and read again today, same gaps as before).

- Not clicking in the app does not change the measurement: it already takes each invoice as read, before a person.
- Every one of the 17 carries at least one handwritten PO-looking note. With every suggested PO link accepted, still 1 of 17 is proved: the link click is not today's blocker.
- Blocker per invoice: 1 proved; 4 no PO found; 2 linked to a PO without item lines; 10 with reading doubts.
- Stored third reading (crop OCR at the AI's box, readings after b23 only): 15 disagreed values; it matches the AI 3 times, OCR 2 times, neither 10 times. A third local reading does not settle disagreements.
- Arithmetic (verified): 10 disagreed numbers could be tested (grand total against taxable + tax; quantity and rate against quantity x rate = amount). The AI's value fits 9 times, OCR's 0 times, neither 1. In 7 of the 9 the other numbers of the sum were read the same by both readers; in the other 2 (one invoice, 2 lines) quantity and rate were both disagreed and only the amount was agreed.
- Not settled: invoice-number disagreements (3) and PO-number disagreements (2); no arithmetic applies and the third reading matched neither reader.
- ChatGPT cross-check by the owner on 6 invoices without a PO in the app: 3 POs are in the app (2 handwritten numbers misread by one or two characters, 1 printed number not picked up), 1 PO is from July (not uploaded), 1 supplier has no PO, 1 invoice has no PO number.

## Fourth run, 14 Nov: with "arithmetic settles a disagreed number" (engine 0.1.22, not deployed, read-only)

Rule (inside the verify-by-match proof, which stays OFF): a number the two readers disagree on is not a gap when the sum it stands in (quantity x rate = amount; taxable + taxes + round-off = grand total) closes with the value as read, does not close with the other reader's number, and every other number of that sum is confirmed itself.

- 17 AI-read invoices: 1 proved (as before), 0 wrong, 16 not proved.
- 4 gaps fell away on 2 invoices (a grand total and a line quantity on each). Each of the two now has one gap left: one line without a PO line; one line without a quantity, amount or PO rate.
- Not settled, as designed: two grand totals whose taxable total is missing or read by one reader only; one invoice where quantity and rate are both disagreed; tax amounts whose sum has no confirmed total.
