# Baseline measurement: accuracy and human effort (13 Nov 2026)

Measurement only. No application code, config or data was changed. No model provider is called. No real document, truth file, `work/` or `golden/` input was opened. Every output below is a count; no value, name, id or file name is printed.

## 0. Results (measured 13 Nov 2026, engine 0.1.19, HEAD `a23e0d7`)

Counts only. Part A and the bench ran with no network and 0 AI calls. Part B and the digital check ran as read-only SQL on the live database. Samples are small; every cell states its n.

### A. Rules + OCR only, truth set (cell = correct/wrong/missing, n = unique documents)

| field | invoice digital | invoice scanned | po digital | po scanned | grn digital | grn scanned |
|---|---|---|---|---|---|---|
| unique documents (copies read) | 0 (0) | 10 (29) | 3 (3) | 2 (2) | 3 (3) | 2 (2) |
| doc_no | n/a | 7/3/0 (70 %) n=10 | 3/0/0 n=3 | 2/0/0 n=2 | 3/0/0 n=3 | 2/0/0 n=2 |
| doc_date | n/a | 10/0/0 (100 %) n=10 | 3/0/0 n=3 | 2/0/0 n=2 | 3/0/0 n=3 | 1/0/1 n=2 |
| supplier name | n/a | 2/6/2 (20 %) n=10 | 0/0/3 n=3 | 2/0/0 n=2 | 0/0/3 n=3 | 2/0/0 n=2 |
| supplier GSTIN | n/a | 7/0/2 (78 %) n=9 | 3/0/0 n=3 | 1/0/0 n=1 | 3/0/0 n=3 | 0/0/1 n=1 |
| PO/GRN refs | n/a | 1/2/1 (25 %) n=4 | n/a | n/a | n/a | 2/0/0 n=2 |
| taxable | n/a | 6/1/2 (67 %) n=9 | n/a | 1/0/0 n=1 | n/a | n/a |
| tax totals (CGST, SGST, IGST cells) | n/a | 13/2/2 (76 %) n=9 | n/a | 1/0/0 n=1 | n/a | n/a |
| grand total | n/a | 7/1/2 (70 %) n=10 | 0/0/3 n=3 | 1/0/1 n=2 | 0/0/3 n=3 | n/a |
| line qty (rows) | n/a | 15/1/14 (50 %) n=9 | 0/0/6 n=3 | 1/0/1 n=2 | 0/0/6 n=3 | n/a |
| line rate (rows) | n/a | 15/5/11 (48 %) n=9 | 0/0/6 n=3 | 1/0/1 n=2 | 0/0/6 n=3 | n/a |
| line amount (rows) | n/a | 24/0/9 (73 %) n=10 | 0/0/6 n=3 | 1/0/1 n=2 | 0/0/6 n=3 | n/a |
| line description (rows) | n/a | 16/10/6 (50 %) n=9 | n/a | n/a | n/a | n/a |
| line HSN/SAC (rows) | n/a | 15/3/5 (65 %) n=7 | n/a | n/a | n/a | n/a |
| ALL header cells | n/a | 53/15/11 (67 %) n=10 | 9/0/6 (60 %) n=3 | 10/0/1 (91 %) n=2 | 9/0/6 (60 %) n=3 | 7/0/2 (78 %) n=2 |

| structured (XML/CSV), same cells | po (n=6) | grn (n=6) |
|---|---|---|
| doc_no, doc_date, supplier name, supplier GSTIN, grand total | 6/0/0 each | 6/0/0 each |
| line qty, rate, amount (rows) | 9/0/0 each | 9/0/0 each |
| ALL header cells | 30/0/0 (100 %) | 30/0/0 (100 %) |

| effort proxy (bench flags) | unique docs | auto-verified docs | false-safe docs | avg touch/copy | avg confirm/copy |
|---|---|---|---|---|---|
| invoice scanned | 10 | 1 | 0 | 6.52 | 1.14 |
| po digital | 3 | 0 | 0 | 10.00 | 2.00 |
| po scanned | 2 | 0 | 0 | 2.00 | 2.50 |
| po structured | 6 | 6 | 0 | 0.00 | 4.00 |
| grn digital | 3 | 0 | 0 | 9.33 | 2.00 |
| grn scanned | 2 | 0 | 0 | 1.00 | 1.50 |
| grn structured | 6 | 6 | 0 | 0.00 | 4.00 |

| coverage | count |
|---|---|
| truth documents never found in a read (invoice / po / grn) | 0 / 0 / 0 |
| parsed documents matching no truth document | 0 |
| copies with unclassifiable pages | 0 |
| failed file reads | 0 |
| read time | 740 s |

### A2. Existing bench on the same HEAD (`--vision off --consensus off`, all copies counted)

| metric | all | invoice | po | grn |
|---|---|---|---|---|
| documents (copies) | 51 | 29 | 11 | 11 |
| header cells correct | 302/373 (81.0 %) | 207/263 (78.7 %) | 49/56 (87.5 %) | 46/54 (85.2 %) |
| line cells found | 96/141 (68.1 %) | 77/109 (70.6 %) | 10/17 (58.8 %) | 9/15 (60.0 %) |
| auto-verified | 18/51 (35.3 %) | 6/29 (20.7 %) | 6/11 (54.5 %) | 6/11 (54.5 %) |
| fields to touch per doc | 4.96 | 6.52 | 3.09 | 2.73 |

| hard metric and pipeline | value |
|---|---|
| FALSE_SAFE / FALSE_AUTO_LINKS / FALSE_MATCHED | 0 / 0 / 0 |
| WRONG_VENDORS_CREATED (vendor name mismatches) | **3** (gate FAIL) |
| trusted-but-wrong fields | 1 |
| links expected / auto / suggested / missed / false suggestions | 10 / 0 / 4 / 6 / 0 |
| identity: extra documents / wrong merges / duplicates missed | 8 / 0 / 2 |
| reconciliation cases / status agree / disagree | 12 (all unlinked) / 8 / 2 |
| comparison with 20 Oct baseline | headers 302/373, auto-verified 18/51 and 4.96 touches per doc are identical: no change in rules reading since October on this set |

### B1. AI readings, live, last 30 days (7 `ready`, 1 `failed`; 8 invoices)

| reading_state now | documents | requests | failed requests | retried |
|---|---|---|---|---|
| ready | 7 | 7 | 0 | 0 |
| failed (`invalid_output`) | 1 | 1 | 1 | 0 |

| pages | docs attempted | ready | failed | failed with invalid answer | docs with a request at the output cap (≥ 3300 tokens) | requests | requests at cap |
|---|---|---|---|---|---|---|---|
| 1 | 3 | 3 | 0 | 0 | 1 | 3 | 1 |
| 2 | 3 | 2 | 1 | 1 | 3 | 3 | 3 |
| 3 | 1 | 1 | 0 | 0 | 1 | 1 | 1 |
| 4-5 | 1 | 1 | 0 | 0 | 1 | 1 | 1 |
| 6+ | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| total | 8 | 7 | 1 | 1 | 6 | 8 | 6 |

Reading: 6 of 8 requests came within 3300 output tokens of the cap or beyond; the one failure was a 2-page invoice. All 3 two-page invoices reached the cap. Requests: 7 succeeded and applied; 1 failed `invalid_output`.

### B2. AI-read values: what the person did (7 invoices, 123 values)

| field | AI values | pending | verified = AI = OCR | verified = AI, OCR differs | verified = AI, no OCR | changed to OCR value | changed to other value |
|---|---|---|---|---|---|---|---|
| line:amount | 12 | 0 | 10 | 0 | 2 | 0 | 0 |
| line:description | 12 | 0 | 5 | 5 | 2 | 0 | 0 |
| line:rate | 11 | 0 | 9 | 0 | 2 | 0 | 0 |
| line:uom | 10 | 0 | 8 | 0 | 2 | 0 | 0 |
| line:quantity | 10 | 0 | 8 | 1 | 1 | 0 | 0 |
| doc_date | 7 | 0 | 7 | 0 | 0 | 0 | 0 |
| vendor_gstin | 7 | 0 | 7 | 0 | 0 | 0 | 0 |
| vendor_name | 6 | 0 | 3 | 2 | 1 | 0 | 0 |
| grand_total | 6 | 1 | 4 | 1 | 0 | 0 | 0 |
| cgst / sgst | 5 each | 0 | 4 each | 1 each | 0 | 0 | 0 |
| doc_no | 5 | 0 | 3 | 2 | 0 | 0 | 0 |
| line:cgst_amount / line:sgst_amount | 4 each | 0 | 0 | 0 | 4 each | 0 | 0 |
| line:hsn_sac | 4 | 0 | 3 | 0 | 1 | 0 | 0 |
| taxable_total | 4 | 0 | 3 | 0 | 1 | 0 | 0 |
| buyer_gstin | 3 | 0 | 3 | 0 | 0 | 0 | 0 |
| po_refs | 3 | 0 | 0 | 0 | 0 | 0 | 3 |
| irn | 2 | 0 | 2 | 0 | 0 | 0 | 0 |
| place_of_supply, line:tax_rate, line:discount | 1 each | 0 | 0 | 0 | 1 each | 0 | 0 |
| **all** | **123** | **1** | **83 (67 %)** | **13 (11 %)** | **23 (19 %)** | **0** | **3 (2 %)** |

### B3. Human touches (documents first seen in 30 days)

| type, class | documents | 0 | 1-3 | 4 | 5-9 | 10+ | mean | median | p90 |
|---|---|---|---|---|---|---|---|---|---|
| invoice, scanned_ai | 7 | 0 | 0 | 1 | 2 | 4 | 22.71 | 10 | 104 |
| invoice, scanned_rules | 1 | 1 | 0 | 0 | 0 | 0 | 0.00 | 0 | 0 |
| po, structured | 251 | 251 | 0 | 0 | 0 | 0 | 0.00 | 0 | 0 |
| grn, structured | 250 | 250 | 0 | 0 | 0 | 0 | 0.00 | 0 | 0 |

| action type | touches | documents touched | share |
|---|---|---|---|
| accept_item_match | 70 | 1 | 44.0 % |
| document.verify_ai_values | 48 | 7 | 30.2 % |
| document.correct | 35 | 7 | 22.0 % |
| link.confirm | 6 | 4 | 3.8 % |
| case.* , reading retry / use-rules | 0 | 0 | 0 % |

| case status, 8 invoices (before the new run) | invoices |
|---|---|
| matched, no person action | 3 |
| unlinked / needs_review / exception | 2 / 1 / 1 |

### D. Digital invoices, live (4 invoices, reviewed in the app, rules vs the person's final value)

| item | result |
|---|---|
| digital invoices found / flagged by the rules | 4 / 0 |
| saved a reviewed version | 4 |
| touches | 5 corrections (mean 1.25, no value changed) |
| reviewed values equal to the rules value | 57 of 57 (100 %): doc_no, doc_date, supplier name, supplier GSTIN, grand total (4 each), po_refs (1), line quantity, rate, amount (12 each) |
| values the screen did not verify (not scored) | 58: taxable, buyer GSTIN, CGST, SGST, round-off, line description, HSN, item code, line type, unit |
| lines: rules count vs final count | same on 4 of 4 |
| case result after the new run | 3 matched (no person action), 1 needs_review |
| whole run | 11 cases: 6 matched, 2 needs_review, 1 exception, 2 unlinked |

### Sample sizes and limits

| item | note |
|---|---|
| truth set | 10 unique invoices (all scanned), 5 digital PO/GRN, 12 structured; no cell can show a 95 % lower bound above about 72 % at n = 10 |
| digital invoices | 4 only, reviewed through the app screen, so a confirmed value is the person's reading |
| B1-B3 | 8 invoices in the live 30-day window |
| unmeasured | digital invoice accuracy beyond 4 documents; taxable, tax, description and HSN on digital invoices; why one digital invoice needs review |

## 1. Deliverables

| # | New file | What it does | Touches |
|---|---|---|---|
| 1 | `scripts/baseline_report.py` | Part A: rules + OCR only, per field × (invoice, PO, GRN) × (digital, scanned) → correct / wrong / missing and n unique documents; plus a structured (XML/CSV) table, an effort proxy table and coverage counts | reads `work/accuracy-truth`, `work/accuracy-samples`; writes only its own cache `work/baseline-cache` and the optional `--out` file |
| 2 | `scripts/baseline_live_stats.sql` | Part B: B1 AI readings by state and page count, B2 person decision vs AI/OCR per field, B3 human touches per document and by action type | one `BEGIN READ ONLY` transaction, rolled back |
| 3 | `docs/claude/baseline-measurement-20261113.md` | this file | docs only |

Checks run on the new files: `ruff check` and `ruff format` clean; `baseline_report.py` run end to end on a 3-document synthetic XML truth (XML path only; no PDF was available to exercise the digital/scanned classifier); the SQL run on an empty throwaway Postgres 16.15 migrated to head 0038 (syntax and column names verified; logic of B2/B3 not exercised on data). The throwaway container was removed.

## 2. Commands for you to run

All commands below were run on 13 Nov 2026 (PowerShell, repo root).

Part A (no network, same image and mounts as `make accuracy-bench`):

```powershell
docker run --rm --network none -v "${PWD}/backend/reconbench_core:/app/backend/reconbench_core:ro" -v "${PWD}/backend/reconbench_app:/app/backend/reconbench_app:ro" -v "${PWD}/scripts:/app/scripts:ro" -v "${PWD}/work:/app/work" reconbench-worker /app/backend/.venv/bin/python /app/scripts/baseline_report.py --out /app/work/baseline/baseline-20261113.md
```

Part A, hard zeros, links and reconciliation on the same HEAD (existing bench, vision and consensus off so there are 0 AI calls and no recorded answers are scored):

```bash
make accuracy-bench BENCH_ARGS="--vision off --consensus off --out /app/work/accuracy-reports/baseline-20261113.json"
```

Part B (live database, read-only):

```powershell
Get-Content scripts/baseline_live_stats.sql | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1'
```

Digital invoices from the live app (`scripts/baseline_digital_stats.sql`, added after the first plan):

```powershell
Get-Content scripts/baseline_digital_stats.sql | docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1'
```

## 3. Part A definitions

| Item | Definition |
|---|---|
| Unit of evidence | one truth document; copies, re-scans and photos are one document (`docs/accuracy-plan.md` §2.5) |
| Strict rule | a cell is **correct** only if correct in every copy read in that class; **wrong** if any copy is wrong; otherwise **missing** |
| Class of a copy | `scanned` if any of the copy's own pages was read by OCR (`ParseResult.page_texts[].is_ocr`, pages restricted by `split_pages`), `digital` if none, `structured` for XML/CSV |
| One document in two classes | a document with both a digital and a scanned copy appears in both columns, each scored on its own copies only |
| Header rows | per document: doc_no, doc_date, supplier name (`vendor_name`), supplier GSTIN (`vendor_gstin`), PO/GRN refs (`po_refs`), taxable, tax totals (CGST, SGST, IGST counted as separate cells), grand total |
| Line rows | per truth line row: quantity, rate, amount, description (ratio ≥ 0.85), HSN/SAC; rows aligned by amount, else by quantity (as `accuracy_vision_eval.line_cells`); `n` = documents behind the rows |
| Scoring code reused | `accuracy_bench.score_document` normalisers (`_normal`, `_same`), `read_file`, `assign_truth`; `accuracy_vision_eval._line_values`, `_cell_same` |
| Zero-is-absent | CGST/SGST/IGST/round-off equal to 0 are treated as absent, as in the bench |
| Wrong includes | a value where the truth has none ("unexpected" in the bench) |
| Not in the table | truth documents never found in any read, parsed documents matching no truth document, and copies whose pages could not be classified are printed as counts under "Coverage" |
| Effort proxy table | auto-verified = not flagged `needs_verification` in every copy; false-safe = bench definition (hard zero); touch/confirm = `score_document` fields to touch / confirm, averaged per copy |
| Printing | only counts and the truth-file digest prefix; exceptions print the exception type only |

## 4. Part B definitions and limits

| Section | Answers | Definition | Known limit |
|---|---|---|---|
| B1a | AI reading attempts by `reading_state` | documents with an `h6_vision` `ai_request` in 30 days, joined by `subject_id` = `document_version.id`, grouped by `document.reading_state` now | state is current state, not state at attempt time |
| B1b | failure codes | `reading_failure_code` of failed documents | `AI_READING_ANSWER_INVALID` covers any answer that did not parse, not only the output cap |
| B1c | `invalid_output` by page count | page buckets 1, 2, 3, 4-5, 6+ from `document_version.page_count`; failed with invalid answer; requests whose `tokens_output ≥ 3300` as a proxy for the output cap (cap was 3386, now about 4096) | the log line `detail=at_output_cap` is not in the database, so the cap is a token proxy; a short answer cut by another cause is not caught |
| B1d | request outcomes | `request_state`, `apply_outcome`, `error_code`/`skip_code` counts | all vision requests in the window, shadow included |
| B2 | what the person did with each AI value, per field | AI value = evidence row with origin `ai` on the first AI version; OCR value = latest earlier `pdf_text`/`pdf_ocr` version of the same source file (the app's own cross-check rule, `ingestion.py:_cross_check_values`); final = latest evidence on the current version; classes: pending, verified = AI = OCR, verified = AI with OCR differing, verified = AI with no OCR, changed to OCR value, changed to other value, removed | numbers compared by value, text by letters and digits only; line cells matched by line number, so a person who adds or deletes a line can shift rows; only documents whose current version is still an AI reading |
| B3a | touches per document, distribution | touch = audit row (`document.correct`, `document.verify_ai_values`, `document.reading_retry`, `document.reading_use_rules`, `document.reread_rules`, `document.duplicate_decide`), manual link audit rows (`link.confirm`, `link.create`, `link.reject`, mapped to the link's source document, system actors excluded), `case_action` rows (mapped to the invoice), manual `po_line_ref` evidence | page-split decisions, vendor assignment, CSV mapping and settings changes have no per-document audit row and are not counted; accept-item-match is a proxy |
| B3b / B3c | which action types account for the touches | the same touches grouped by kind (and by document type) | bulk actions count one touch per case/link row |
| B3d | is a person needed for Matched | `case_current` computed vs effective status vs `human_touched` for invoices first seen in the window | none |

## 5. Part C: answers from the code

### C1. Is a clean `matched` / `matched_flags` case forced to wait for a person's Approve?

| Question | Answer | Evidence |
|---|---|---|
| Does the status change only through a person? | No. `effective_status = coalesce(overlay, computed_status)`; the overlay exists only after an approve / hold / reject action | `reconciliation_service.py` (the `case_current` upsert, `effective_status` coalesce); migration `0009_review_audit.py` (`case_overlay()`, `case_action_apply()` trigger) |
| Is a `matched` case blocked until Approve? | No gate found. A new run writes `effective_status = matched` and no overlay | same upsert |
| Does the API require an approval for any status? | No. It requires a reason to approve and a Manager only to approve an `exception` | `api/review.py:_insert_action` (approval reason, `manager_approval_required`) |
| Does the page force it? | No. The Approve / Hold / Reject / Note buttons appear on every case for a user with `cases.decide`; the fix-links panel is hidden only when status is `matched` | `web/src/pages/ReconciliationPage.tsx` (action bar and `CaseFixLinks` condition) |
| Do the KPIs or export wait for Approve? | No dependency found: the export reads `effective_status` and the KPI filter accepts `matched` and `approved` as separate statuses | `export_service.py` (`effective_status` select), `api/reconciliation.py` (allowed status set) |
| Not found | any rule that withholds payable amounts or payment until Approve; whether the business process outside the app requires it | UNKNOWN (outside the code read) |
| Measured in | B3d (`computed_status` × `effective_status` × `touched`) | `scripts/baseline_live_stats.sql` |

### C2. Does the merge pass both readers' numbers for one cell to the arithmetic solver, or does the AI value lead with OCR as a cross-check?

| Question | Answer | Evidence |
|---|---|---|
| Is `verify.py` (`solve_line`, `solve_document`) called on the AI path? | No. It is called only from the rules extractor | `grep` of `solve_line`/`solve_document`: only `reconbench_core/extraction/extract.py` lines 1101-1135 |
| What arithmetic runs on an AI reading? | Own, simpler checks in `check_reading` and `_standalone_checks`: totals chain (`_totals_consistent`, tolerance ₹1), Σ line amounts = taxable (₹1), qty × rate = amount (tolerance max(0.02, 0.5 %)) | `reconbench_core/extraction/vision.py:522-584, 836-870` |
| Where do both readers meet? | Only as a veto: AI totals are dropped if they fail the chain **and** the OCR totals pass it; AI qty and rate are dropped if the line fails and an OCR line with the same amount passes | `vision.py:682-695` (`arithmetic_conflict`), `:731-737` (`line_arithmetic`) |
| Is there a per-cell candidate search (AI value or OCR value, whichever closes the equation)? | No. `merge_readings` takes the AI value (confidence capped 0.69, origin `ai`, unverified) and keeps the OCR value as a `cross_check` entry with outcome `agree`, `disagree` (`LLM_DISAGREEMENT`), `ai_only`, `ocr_kept`, `person_kept`, `ocr_only_line` | `reconbench_core/extraction/merge.py:224-249` (`_merge_field`), `:320` (`merge_readings`) |
| Does the AI value change after the solver? | No solver step after the merge; the AI version is a new document version whose values need a person | `ingestion.py` (AI version insert, `reading_method = 'ai'`), `merge.py` guards MG-2, MG-4 |
| Consequence | the solver's confirm / correct logic (OCR confusions 0↔8, 6↔0, 3↔8 …) is not applied to AI-read or merged numbers | `verify.py:22-43` confusion set used only in the rules path |

### C3. Which of the 40 header names and 18 line cells does reconciliation actually use? (KI-006 option B)

Header names, grouped by what happens to the value (`reconbench_core/extraction/vision.py:65-145` for names, `:895-956` for mapping; `:1011-1042` for the leftovers):

| Group | Vision names | Used by reconciliation, linking or vendor matching | Evidence |
|---|---|---|---|
| Used, mapped to a header column | `doc_no`, `doc_date`, `supplier_name`, `supplier_gstin`, `buyer_gstin`, `currency`, `taxable_total`, `cgst_total`, `sgst_total`, `igst_total`, `round_off`, `grand_total` | yes: duplicate keys, date order, vendor anchors, GSTIN and tax-type checks, currency check, total and arithmetic checks, link amount agreement | `recon/engine.py` (header reads), `mapping/links.py`, `mapping/vendor.py` |
| Used, invoice-only | `challan_no`, `e_way_bill_no`, `irn`, `place_of_supply`, `po_ref`, `grn_ref` | yes: via-GRN and reference links (`links.py` 23 reads of `challan_no`), IRN duplicate rule, place of supply tax-type check | `links.py`, `engine.py` |
| Used, GRN-only | `challan_no`, `supplier_invoice_no`, `po_ref` | yes: via-GRN anchors | `links.py` |
| Used, PO-only | `payment_terms`, `delivery_date` | yes: due date and late-delivery check | `engine.py` (`payment_terms`, `delivery_date`) |
| Stored, no reader found | `ship_to_name` (→ `ship_to`) | no read in `engine.py`, `links.py`, `vendor.py` | grep, zero hits |
| Used only to check or guard the reading | `supplier_state`, `buyer_state`, `buyer_name`, `ship_to_gstin`, `marketplace_name`, `cess_total`, `tcs_total`, `other_charge`, `discount_total`, `marketplace_order_ref` | inside `check_reading`: tax-type state rule, party-role guard, totals chain; not stored as columns | `vision.py:172, 527-530, 662-668, 1018` |
| Kept as text only | `ack_no`, `ack_date`, `supplier_invoice_date` (invoice), `reverse_charge`, `sales_order_ref`, `quotation_ref`, `other_ref`, `amount_in_words` | not columns; stored in `header.extras.vision.other_fields`, which the link resolver flattens into its reverse-match text, so they can only act as weak search text | `vision.py:1011-1042`, `links.py:618-645` (`_source_text`) |
| Carried, never read | the `label` key of each field entry | no consumer found beyond storing it | `vision.py:238, 311, 634` |

Line cells (`vision.py:124-145`, `:928-945`):

| Cell | Used downstream | Where |
|---|---|---|
| `line_no` | yes (keys, ordering) | engine, links, align |
| `description` | yes: item alignment, charge-line classification | `align/__init__.py`, `engine.py` |
| `item_code` | yes: alignment, part identity | `align`, `links.py` |
| `hsn_sac` | yes: alignment, `HSN_DIFF`, link scoring | `align`, `engine.py`, `links.py` |
| `uom` | yes: alignment, `UOM_MISMATCH` | `align`, `engine.py` |
| `quantity` | yes: quantity checks (`_line_qty`), tie-break, link capacity | `engine.py:122`, `align`, `links.py` |
| `rate` | yes: rate checks, tie-break | `engine.py`, `align`, `links.py` |
| `amount` | yes: totals, payable, link amount score | `engine.py:126`, `links.py` |
| `discount` | yes: line arithmetic | `engine.py` (string-keyed reads) |
| `tax_rate` | yes: tax-rate check and computed tax | `engine.py:640` (`_line_tax_rate`) |
| `cgst`, `sgst` (`cgst_amount`, `sgst_amount`) | yes: tax computation and half-rate repair | `engine.py:644-645` |
| `igst` (`igst_amount`) | no read found in `engine.py`, `links.py` or `align`; used only in the GST-type guard of `check_reading` | grep, zero reads; `vision.py:698-719` |
| `received_qty`, `accepted_qty`, `rejected_qty` | yes, **GRN documents only**: receipt ledger; `_line_qty` reads `quantity` only, so on an invoice or PO these three cells are unused | `engine.py:450-460` (`_accepted_grn_qty`), `:122` |
| `serials` | yes: `SERIAL_DIFF` (stored in `line.extras`) | `engine.py:463-470` |
| `po_ref` (line) | yes: line-level PO reference links | `links.py` (`_line_po_refs`) |

Reading for option B in `docs/claude/plan-ki006-and-extraction-gaps.md`: dropping `label` from `fields` loses nothing that is read; dropping `received_qty`, `accepted_qty`, `rejected_qty` is safe for invoice and PO requests only; `serials` must stay if `SERIAL_DIFF` is wanted; `igst` on lines is the only other candidate. The schema's `fields` and `lines` maxima and the count of distinct names per page remain unmeasured (the b12 log prints per-name counts).

### C4. Does a shadow mode for auto-verification already exist?

| Candidate | Exists? | What it does | Evidence |
|---|---|---|---|
| Reader shadow (`reader_strategy = shadow`) | yes | one provider reads page images in the background and an append-only `reader_comparison` row stores counts and per-field labels (agree / disagree against the stored rules reading), never a value; writes no document, version, consensus run, vendor or link | `reconbench_app/ai/shadow.py` (module docstring), `db/metadata.py` table `reader_comparison`, `api/ai.py` `GET /ai/shadow-report` |
| Counts-only consensus shadow in the bench | yes | `--consensus shadow` (default) scores what consensus would decide on recorded answers; offline | `scripts/accuracy_bench.py:1966, 2056-2060` |
| Consensus decision levels per field | yes, but not a "would have auto-verified" log | `ConsensusPolicy` is built from `settings.auto_verify_field_types` and consent; with an empty list `auto_verify` and `reopen` are off, decisions still carry a trust level and `auto_verified = false` | `ai/consensus.py:486-500`, `reconbench_core/extraction/consensus.py` (`FieldDecision`, summary counts) |
| Per-field live shadow of auto-verification (record the would-be accept next to the person's decision) | not found | | no code path writes a would-accept flag |
| `auto_verify_field_types` | exists, five types: `doc_date`, `doc_no`, `gstin`, `line_amount`, `reference`; needs current consent; the post-demo rule D-005 says AI values count only after a person verifies | `ai/consent.py:30`; `docs/claude/DECISIONS.md` D-005, D-011 | 
| Measurement path today | B2 (what people did with each AI value, against AI and OCR) is the closest live evidence; the bench `--vision cached` with `--agreement-policy llm_x_ocr` scores agreement offline but needs recorded provider answers | `scripts/baseline_live_stats.sql`, `scripts/accuracy_bench.py` |

## 6. Script changes made after the first run

| Change | Reason |
|---|---|
| `baseline_live_stats.sql` B1c: page count falls back to the number of stored page texts; failed-with-invalid-answer also matches the code `invalid_output` | page count was empty on every AI version, and the real failure code is `invalid_output` |
| `baseline_digital_stats.sql` added | the truth set has no digital invoices; this scores the rules against the person's reviewed values in the live app |
