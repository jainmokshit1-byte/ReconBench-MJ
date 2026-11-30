# Accuracy testing: review, plan and proposed merge (1 Nov 2026)

Working document for the owner and Sir. Not yet merged into [`docs/accuracy-plan.md`](../accuracy-plan.md): §6 lists exactly what would change there, for approval first. The main plan [`ReconBench_Implementation_Plan.md`](../ReconBench_Implementation_Plan.md) is read-only and needs no change (§5.4).

**Labels.** **verified** = read in code or git today (file and function named); **documented** = stated in a decision record (D-number), not re-checked today; **hypothesis** = not checked; **unknown** = no source found. Nothing in `work/` was opened (project rule): truth data, the manager's request text and the earlier demo script live there.

**Sources read:** `docs/accuracy-plan.md` §0–§2 and §15; `docs/decision-log.md` D100–D117; main plan Steps 4.9, 4.17 and the Phase 4 exit gate; `docs/claude/KNOWN_ISSUES.md`, `PROJECT_STATUS.md`; git log; and the code named below.

---

## 1. Current project status

### 1.1 Implemented (and where it was checked)

| Item | Evidence | Label |
|---|---|---|
| Upload, SHA-256 dedupe, ZIP limits, parse dispatch (PDF/XML/CSV/Tally) | `ingestion.py:IngestionService.parse_file`; beta S1–S4 (D114) | verified (code) + documented (beta) |
| Digital vs scanned per page | `extraction/local_hybrid.py:is_scanned`; D107 stores `document_text.scanned` | verified + documented |
| Rules extraction (text layer or Tesseract OCR) | `reconbench_core/extraction/extract.py:extract_document` | verified |
| Scanned-invoice switch, default rules (PD-2c) and 0 LLM calls outside AI reading (PD-2d) | `ScannedInvoicesSwitch.tsx`; `ai/enqueue.py:vision_targets`; D107/D108; beta D114 | verified + documented |
| AI reading of scanned invoices (PD-2e), "Waiting for reading" (PD-2f), handwritten guard (PD-2h), AI-reading property test (PD-3b) | `ingestion.py:prepare_vision_pages`, `reconbench_core/extraction/merge.py:merge_readings`, `reading_state.py`; D109/D110 | verified + documented |
| AI origin (PD-2a), verification-aware gate `AI_VALUE_UNVERIFIED` (PD-2b), Verify AI values screen (PD-4d) | `mapping/links.py` (`_read_by_ai`), `AiValuesVerify.tsx`; D104 | verified + documented |
| Capability checks (PD-1b), one provider component (PD-1c) | D105/D106 | documented |
| Method chip, "Reading Method" column, Field Origin sheet (PD-4c) | `IngestionPreview.tsx` chip; `export_service.py`; D114 S10 | verified + documented |
| PD-5a click-through and PD-5b regression | D113/D114 | documented |
| KI-005 label fix, KI-007 Retry wiring, KI-008 Retry consensus, KI-009 sweep | D113, D116, D117 (commits 501dd4e, 24e11ff) | documented |
| KI-006 diagnostics: real-pixel image sizing (b11), answer-shape log (b12) | commits 37cf3b4, 930ac02 | verified (git) |

### 1.2 Implemented but the records are behind (fix in Phase AT-0)

| Item | Evidence | Gap |
|---|---|---|
| Batch PD-B1: PD-0b-1 withdrawn POs, PD-0b-2 trace, PD-0b-3 fast links, PD-0b-4 no duplicate ingestion, PD-4a reconciliation like-for-like, PD-4b Link/Unlink | commits a237742, 7972a45; tags `live-20261026-pd1`, `live-20261027-pd2`; UI labels found in `IngestionPage.tsx`, `MappingPage.tsx`, `ReconciliationPage.tsx` (verified) | `accuracy-plan.md` §15.2 still says **pending**; no D-entry between D103 and D104 |
| Batch PD-B2: PD-1a one active provider, PD-1d provider safety suite, PD-3a H2–H4 off | commits 6a1a4a7, f3bfb2c; tags `live-20261028-b2`, `-b2fix`; tests `test_provider_isolation.py`, `test_pd3a_no_ai_calls.py` exist (verified) | same: §15.2 says **pending**, no D-entry |
| Step 10 (b11, b12, three doc-4 requests, KI-006 root cause) | PROJECT_STATUS, KNOWN_ISSUES | **D119 not written** |
| `accuracy-plan.md` §0 | "last decision D106" | 11 decisions behind |

### 1.3 Partially implemented

| Item | What is missing | Source |
|---|---|---|
| PD-5c comparative measurement | done once on n = 10 (D112); 4 of 10 reused cached answers; not decision-grade | D112 |
| KI-008 Retry → consensus | fixed and deployed; end-to-end success not yet seen (both retries hit the cap first) | KNOWN_ISSUES |
| KI-005 empty-OCR label | fixed and deployed; not yet seen on beta | KNOWN_ISSUES |
| Accuracy scorer for the app (`scripts/pd5c_score.py`) | scores 11 header fields + `line_amount` only; no quantity, rate, description, HSN, links or reconciliation outcome (verified: `_score_line_amounts` is the only line scorer) | code |
| Truth set (WI-D5) | protocol, label sheet, agreement tool (`truth_agreement.py`) and tally (`truth_tally.py`) exist; 10 truth invoices per D82; Tier H/S split not finished | D82, D87 |

### 1.4 Planned, not implemented

PD-3c lump-sum line rule (waits for Sir); KI-006 fix (options 1–4, owner deferred); handwriting band smart crop + edge guard (KNOWN_ISSUES, owner's 31 Oct plan); WI-Q1 line descriptions; WI-V2 marketplace order number; AC-8b re-scan guard closure; AC-11 real-month end to end (= Phase 4 exit gate); WI-PV7 Gemini quota (only if Gemini returns); photo uploads (out of scope).

### 1.5 Still being investigated

KI-006 (which field names repeat on doc-4 — unknown); scan misdetection on digital PDFs with full-page background images (suspected); PDFs over 20 pages (suspected); KI-003 failing integration tests; KI-004 test-state leak.

### 1.6 Needs Sir's testing or approval

Live switch default (rules vs AI); PD-3c lump-sum rule; size and make-up of the next test set and its AI request budget; KI-006 fix option; whether Gemini should ever read invoices (O-25); acceptance targets (§4.13). Questions in §8.

---

## 2. The real workflow (verified in code)

### 2.1 Your sequence vs the code

Your sequence: Upload → LLM Extraction → Current/Suggested selection → Field Mapping → PO/GRN Linking → Reconciliation.

Corrections:
1. **LLM extraction is not on every invoice.** Rules extraction always runs first. The LLM reads only **scanned invoices with the switch on AI** (`ai/enqueue.py:vision_targets`, D107). Digital invoices, POs, GRNs and XML/CSV never go to an LLM.
2. **"Field mapping" is not a separate step.** Field names are mapped to the system's fields *inside* extraction: rules write straight into the canonical `Document` schema, and the AI's field names are mapped by `reconbench_core/extraction/vision.py:_HEADER_MAP` / `_REF_FIELDS` / `_LINE_MAP`. CSV files can get a column-mapping dialog (`CsvMappingDialog.tsx`). The app page called **Mapping** is about **vendors and links**, not fields.
3. **Current/Suggested selection is not a gate.** Mapping starts in the background as soon as a version is ready (`ingestion.py` queues `resolve_vendors` after the parse, line 2379; the consensus job queues it after an AI reading, `jobs.py:enqueue_consensus_followup`). A person's review can come before or after mapping; each saved correction queues mapping again (`ingestion.py:correct_invoice_document`, line 4973).
4. **Reconciliation does not follow automatically.** It runs when a person clicks **Run reconciliation** (`api/reconciliation.py:create_run`). The only automatic run re-checks invoices already **Pending** when a new GRN arrives (`reconciliation_service.py:enqueue_pending_grn_rechecks`).

### 2.2 Actual sequence

```
1 Upload (Ingestion page, zone PO / GRN / Invoice)
   └ ingest_file: sniff type, size/ZIP limits, SHA-256 → "Already uploaded" if same bytes
2 Parse (parse_file, worker "parse" queue)
   ├ XML/CSV/Tally → parsers → canonical Document
   └ PDF → per page: digital (text layer) or scanned (OCR)
        → extract_document → version 1 (pdf_text / pdf_ocr, reading_method = rules)
        → validation: arithmetic, GSTIN checksum, confidence; duplicate identity check
3 Branch for invoices with a scanned page
   ├ switch = rules (default) → document ready, 0 AI calls
   └ switch = AI (+ capable company server) → reading_state = waiting
        → prepare_vision_pages: render + mask pages → h6_vision request (one call per page + header band)
        → answer checks (schema, field names, page/box, GSTIN, buyer ≠ supplier, GST structure, date window)
        → consensus job: merge_readings (arb.llm): AI leads, OCR beside it
        → version 2 ai_first / reading_method = ai, AI values unverified, confidence ≤ 0.69 → ready
        └ on failure → "Reading failed: <reason>" → person: Retry or Read with rules
4 Vendor resolution (resolve_vendors, "mapping" queue) — only ready documents
5 Link resolution (link_vendor → MappingService.resolve_workspace → resolve_links)
   → links Auto / Suggested; PO ledger drain (LedgerRebuildService)
6 Person review — any time after 3, in parallel with 4–5
   ├ document preview: Verify / Verify all (AI values), Use suggested / Keep current, Edit, Save and mark reviewed
   ├ Mapping page: Confirm link (one click), Remove this link, Undo, Link again, Assign vendor
   └ every save → new version → back to 4
7 Reconciliation (person clicks Run) → evaluate_cases → engine.evaluate → case statuses
8 Review cases (approve, hold, manual recon) → Export Excel
```

### 2.3 Dependencies between stages

| Stage | Needs | A mistake here causes |
|---|---|---|
| Rules extraction | the file; correct digital/scanned decision | wrong or missing values for every later stage |
| AI reading | scanned page, switch on AI, consent, capable server | waiting/failed document: skipped by mapping and reconciliation until a person acts |
| Vendor resolution | supplier GSTIN (or name/alias) | a wrong or missing vendor → the invoice is compared with the wrong vendor's POs, or none (Unlinked) |
| Linking | vendor, PO refs, line amounts/quantities/descriptions, PO ledger | missing link → Unlinked; wrong link → wrong expected amounts (guarded: auto only from verified anchors) |
| Reconciliation | current versions of invoice, PO, GRN; links; ledger; config | wrong status; a misread amount shows as variance/TOTAL_MISMATCH |

### 2.4 A. LLM extraction

- **How:** one request per scanned invoice (`h6_vision`), pages sent as masked images (bank, contact and signature areas blacked out), one model call per page plus one call on the page-1 header band for handwriting (`ai/vision.py`, `ai/vision_bands.py`; D93). Prompt `vision.prompt.v4.qwen`, schema `vision.schema.v4` (D115). The model returns every value as printed with its page and box (`ai/contracts.py:VisionOutput`).
- **Which fields:** 40 allowed header names (`reconbench_core/extraction/vision.py:FIELD_KINDS`): numbers and dates (doc_no, doc_date, IRN, ack, e-way bill, challan, …), parties (supplier/buyer/ship-to name, GSTIN, state), typed references (po_ref, grn_ref, sales order, marketplace order, quotation, other), totals (taxable, CGST, SGST, IGST, cess, TCS, other charge, discount, round-off, grand total, amount in words). 18 line cells (`LINE_CELLS`: description, item code, HSN/SAC, quantity, UOM, rate, discount, amount, tax rate, CGST/SGST/IGST, received/accepted/rejected qty, serials, po_ref). Handwritten/stamped **annotations** with a "looks like" type. **Unreadable** markers.
- **Which reach the invoice record:** only those in `_HEADER_MAP` (doc no, date, vendor name and GSTIN, buyer GSTIN, currency, taxable, CGST, SGST, IGST, round-off, grand total), invoice-type fields (challan, e-way bill, IRN, place of supply), refs (po_refs, grn_refs) and line cells in `_LINE_MAP`. Others (cess, TCS, discount total, amount in words, …) are read but not stored as invoice fields (verified for the header map; their use in checks is not traced — hypothesis: arithmetic checks).
- **How correctness is checked in the app (no truth needed):** `check_reading` drops unknown names, empty or too-long text, values off the page, invalid GSTINs, supplier = buyer, bad party names; picks one value when pages conflict (marked suggestion only); checks the GST structure against states and the date window. `merge_readings` compares each AI value with the OCR value (agree / disagree / AI only), checks HSN shape, never replaces a person's value.
- **How correctness is measured (needs truth):** offline bench (`scripts/accuracy_bench.py`) and the in-app scorer (`scripts/pd5c_score.py`) against `truth.json`.
- **Wrong / missing / uncertain:** wrong values are not caught automatically unless a check fails or OCR disagrees; they are caught by the person's Verify. Missing → the OCR value is kept (`ocr_kept`) — in D112 the 3 wrong "AI as used" values were such OCR values. Uncertain → `unreadable`, conflict or failed check → suggestion only. Whole reading fails (cap, bad JSON, server down) → "Reading failed".

### 2.5 B. Current vs suggested

Verified in `web/src/components/AiSuggestionsPanel.tsx` and `IngestionPreview.tsx`:

- The **AI suggestion** panel ("Advisory") lists the latest AI reading of the document, re-checked against the **current** values (`ingestion.py:_h1_review`). Each row shows **Suggested** and **Current**.
- **Use suggested** (or "Use as invoice date / total" for handwriting): copies the suggested value into the **edit draft only**. Nothing is saved until the person clicks **Save corrections** or **Save and mark reviewed**. The save creates a new version, origin manual, audited `document.correct` with the AI call id.
- **Keep current:** puts the current value back into the draft and hides the row. No save, no record.
- **Use current** is not a choice: it is the **disabled** label when the suggestion already equals the current value (title "Same as the current value"), with **Dismiss** beside it.
- **When a choice is needed:** only when an AI reading exists and differs from the current value — typical cases: switch on rules with an older stored AI reading; values the merge kept as suggestions (failed check, page conflict, handwriting); after a person's correction.
- **Not the same as Verify.** With the switch on AI, the AI values are already current; the person confirms them in **Values read by AI** (Verify / Verify all N that match the OCR reading). Verify marks the value person-checked without changing it.
- **Effect on the final data:** only saved values and Verify clicks change the record. A saved correction re-runs mapping; Verify clears `AI_VALUE_UNVERIFIED` and lets links stop being "suggested only".
- **How to test:** §4.7.

### 2.6 C. Field mapping

- **Mapping of fields:** (1) rules: the extractor writes canonical fields directly; (2) AI: `_HEADER_MAP`, `_TYPE_MAP`, `_REF_FIELDS`, `_LINE_MAP` in `reconbench_core/extraction/vision.py`; (3) CSV: column map saved as a `layout_profile`.
- **What to verify:** supplier vs buyer GSTIN and name (role swap is a known failure, attribution class `C`); tax totals to the right columns (CGST/SGST vs IGST); PO vs GRN vs other references; line cells into the right columns (quantity vs rate vs amount); fields the AI reads but the record doesn't store (§2.4).
- **Effect on later stages:** yes. A buyer GSTIN taken as supplier makes the wrong vendor (guarded: dropped as `supplier_is_buyer`); a PO number stored as "other_ref" gives no link; quantity/rate swaps break alignment and the ledger.

### 2.7 D. PO/GRN linking

- **How:** `reconbench_core/mapping/links.py:resolve_links`: first verified anchors (printed PO/GRN references matched to the vendor's POs), then reverse matching by amounts, quantities and descriptions over the vendor's open POs, line alignment (`align_lines`, RapidFuzz + Hungarian), and GRN → PO links from GRN references.
- **Automatic:** a link is **Auto** only when its confidence ≥ 0.95 (`MappingConfig.link_auto_accept`) **and** it rests on values that are rules-read or person-verified, and no file split is unconfirmed. GRN → PO links from the GRN's own reference are mostly auto (D96: 217 auto).
- **Suggested (a person confirms):** anything below 0.95; any link from a document with an unverified AI value (D109 R1); handwritten references (always suggested, PD-2h); split documents not yet confirmed.
- **Confirmed:** a person's click; kept across later mapping passes (D100 F7).
- **Effect of extraction accuracy:** a missing PO reference forces reverse matching (weaker, usually suggested); wrong line amounts or quantities stop alignment; a wrong vendor GSTIN means the right PO is never a candidate. D98: invoice links 4/13 with rules + OCR vs 11/13 with the AI reading on the bench, all suggestions, 0 false.

### 2.8 E. Reconciliation

- **When:** only after a person clicks **Run reconciliation** (plus the Pending re-check above). It reads ready documents only (D109).
- **Needs:** current versions of invoice, PO(s) and GRN(s); active links; the PO ledger; the active config (tolerances).
- **Validates:** engine checks S1–S7 (`reconbench_core/recon/engine.py:evaluate`): duplicates, links, quantity and rate vs PO, receipts vs GRN, totals and tax, data-confidence gate (including `AI_VALUE_UNVERIFIED`). Statuses (`CaseStatus`): duplicate, unlinked, needs_review, exception, pending, matched_flags, matched.
- **How earlier errors show up:** extraction error → `MATH_ERROR`, `TOTAL_MISMATCH`, `LOW_CONFIDENCE_DATA`; mapping/vendor error → `NO_PO_LINK` (Unlinked); linking error → wrong expected taxable / variance; a false link could give a false Matched (hard zero HZ-3).

---

## 3. Gaps in today's accuracy testing (why a new plan is needed)

| Gap | Evidence |
|---|---|
| The app scorer measures extraction only (11 header fields + line amount) | `scripts/pd5c_score.py` (verified) |
| No measurement of the person-review step (time, clicks, which choice, mistakes) | no tool found (unknown → treated as missing) |
| No in-app measurement of links or reconciliation outcome against truth | bench has links/matched (`accuracy_bench.py:_MATCHED`), app scorer has none |
| n = 10, with 4 cached answers | D112 |
| One document always fails AI reading (KI-006), so dense invoices count as missing | KNOWN_ISSUES |
| Error causes for AI readings not classified; attribution exists for the rules path only | `scripts/accuracy_attribution.py` classes A-absent, A-glyph, B, C, D, E |
| Truth set still small (10 truth invoices, D82) and no truth for expected reconciliation status per invoice in the app run | D82; D100 used truth links for 2 Matched |
| The plan's status sections are out of date | §1.2 |

---

## 4. Accuracy testing plan

### 4.1 Objective
Measure, on the same unique documents, how often each stage gives the right result — extraction (rules and AI), the person's review, vendor and links, reconciliation — and keep the hard zeros at 0. Use the numbers for Sir's decision on the scanned-invoice switch and for choosing the next accuracy fix. Never claim a rate without its n and lower bound (`accuracy-plan.md` §2.5).

### 4.2 Existing datasets (documented; counts not re-checked: they sit in `work/`)

| Set | Size | Use |
|---|---|---|
| Dev set | 39 PDFs (§3.1) | bench tuning only |
| Truth set (`truth.json`) | 10 truth invoices (D82); 8 complete sets with PO/GRN pool links; 16 typed handwritten references on 8 invoices (D87); 7 re-scans | scoring |
| v2 pool | 251 POs, 250 GRNs (August Tally dumps, D86) | linking |
| PD-5c set | 10 real scanned invoices on beta (D112) | in-app comparison |
| Golden (synthetic) | `golden/`, `golden_run.py` | regression only |

Run `python scripts/truth_tally.py` (counts only) yourself to confirm the current counts before Phase AT-1.

### 4.3 Ground-truth preparation
- Per invoice: the 12 scored header fields + po_refs/grn_refs; every line's description, quantity, rate, amount, HSN; the correct PO(s) and GRN(s) (invoice → PO, invoice → GRN, GRN → PO); the **expected reconciliation status** and main reason, decided by a person from the documents.
- Two labellers per invoice (Tier H), agreement checked with `truth_agreement.py --min-critical 0.95`; disagreements settled and logged.
- Unit = unique document; copies and re-scans are `sources` of one document (D83).
- Split: dev vs held-out, held-out never used for tuning (§5.1 of the plan).
- Record per document: scan type (digital, clean scan, tilted, rotated, low-DPI, handwritten), pages, dense yes/no.

### 4.4 Upload and extraction procedure
1. Fresh beta backup and tested restore (as D108–D114).
2. Write the request budget before the first call (vLLM only; Gemini 0).
3. For each document, upload once with the switch on **rules**, record the version; then switch to **AI** and read the same file again (remove + re-upload or Retry, as D112), so both arms read identical bytes. **Make sure no cached answer is reused** (D112 caveat: decide in AT-2 how to force a fresh read; check the cache key covers model, prompt and schema).
4. Switch back to rules. Log T0/T1, request ids, tokens, latency, failures with detail code.
5. Dump with `scripts/pd5c_dump.sql`; score with the extended scorer (AT-2).

### 4.5 Field-level extraction validation
- **What:** each header field, three arms: rules, AI alone, AI as used (after merge).
- **How:** scorer vs truth; correct / wrong / missing per (unique document, field), strict rule over copies.
- **Record:** counts, Wilson 95 % interval, per scan type; agree/disagree/ai_only/ocr_kept counts from the cross-check.
- **Correct:** normalised value equals truth (money to 2 decimals, GSTIN/refs upper case, refs as sets).
- **On failure:** classify (§4.11) and record; no tuning on held-out documents.

### 4.6 Line-item validation
- **What:** row count found; per row description, quantity, rate, amount, HSN; Σ lines = taxable.
- **How:** align predicted rows to truth rows (reuse the bench's alignment), then score cells.
- **Record:** rows found / missed / extra; cell counts; also **how many unique documents** stand behind each count (rows are correlated).
- **Correct:** cell equals truth; description scored as exact and as "reviewable" (similarity ≥ 0.80), never auto-accepted (RULE-DESC).
- **On failure:** classify; row split/merge errors get their own class.

### 4.7 Current vs suggested (person review) validation
- **What:** that each button does exactly what §2.5 says, and how much the person's review fixes.
- **How:** (a) functional cases on a throwaway copy: Use suggested → Save creates a version with origin manual and audit row; Keep current → no change; Use current disabled when equal; Verify → value unchanged, verification user, audited; Verify all only counts agreeing values; stale screen refused; a correction refused while waiting (`READING_PENDING`). (b) measured review on the test set: a person reviews each AI-read invoice with the source PDF, following a written rule ("verify what matches the page, correct what doesn't").
- **Record:** per invoice: clicks, minutes, values changed, which button; values wrong **after** review (should be 0); values a person verified that were wrong (= review miss).
- **Correct:** after review every critical field equals truth.
- **On failure:** button behaviour → defect card; review misses → UI/labelling problem (e.g. `differs` not visible), recorded as class R.

### 4.8 Field mapping validation
- **What:** AI and rules values land in the right system field.
- **How:** unit tests on `_HEADER_MAP`/`_LINE_MAP` with synthetic readings (supplier vs buyer, CGST/SGST vs IGST, po_ref vs other_ref); on the test set, count wrong-field errors from the scorer (value correct but in another field).
- **Record:** wrong-field count per field pair.
- **Correct:** 0 role swaps reaching the record; 0 tax-type swaps.
- **On failure:** class C/M; fix in the map or the prompt, then re-run.

### 4.9 PO/GRN linking validation
- **What:** vendor resolved correctly; invoice → PO, invoice → GRN links found, their state (auto/suggested), and false links.
- **How:** after mapping on beta (and on a throwaway copy for the v2 pool), compare current links with truth links: before review and after the person's review + confirm.
- **Record:** found auto / found suggested / missed / false auto / false suggested, per arm (rules vs AI); links resting on handwriting.
- **Correct:** false auto = 0 (hard zero HZ-2); recall reported with n.
- **On failure:** trace the earliest wrong input (missing ref, wrong vendor, line mismatch) with `reconbench_tools.trace doc`.

### 4.10 Reconciliation validation
- **What:** case status and main reason vs the expected status in truth; variance amount.
- **How:** run reconciliation on the test invoices (a person clicks Run) before and after review; compare.
- **Record:** status confusion table (expected × actual), reason codes, variance; false Matched.
- **Correct:** false Matched = 0 (HZ-3); every Matched equals truth PO/GRN; Needs review has a correct reason.
- **On failure:** attribute to extraction, review, vendor, link or rule; a rule problem (e.g. lump-sum lines, PD-3c) goes to Sir, never "fixed" by loosening a tolerance.

### 4.11 Error classes (one per error, earliest stage that went wrong)

| Class | Meaning | Stage |
|---|---|---|
| A-absent / A-glyph / B / C / D / E | existing rules-path classes (`accuracy_attribution.py`): not in text, look-alike glyph, reader missed it, party role swap, other page, normalisation | rules extraction |
| AI-miss | AI gave no value although it is printed | AI reading |
| AI-wrong | AI gave a wrong value | AI reading |
| AI-fail | whole reading failed (detail code: at_output_cap, not_json, ungrounded, provider) | AI reading |
| M | value right but stored in the wrong field | field mapping |
| L-split | line rows split, merged, missed or extra | lines |
| R | person's review left or made a wrong value | review |
| V | wrong or missing vendor | vendor |
| K-miss / K-false | link missed / wrong link (auto or suggested) | linking |
| Q | status wrong although inputs were right | reconciliation rule |
| T | truth was wrong (fix truth, re-score) | truth |

### 4.12 Metrics and report
Per arm and stage: correct/wrong/missing with n and Wilson interval; reading failure rate; review minutes and clicks per invoice; link recall and false links; status agreement; hard zeros HZ-1…HZ-6 on their own line; requests and tokens. Report = counts only (no values), one file per run, a D-entry per run.

### 4.13 Acceptance criteria (proposed; Sir to confirm)

| Criterion | Proposed value | Source |
|---|---|---|
| Hard zeros | 0 false Matched, 0 false auto links, 0 AI values accepted without a person, 0 wrong vendors created | §2.1 of the plan |
| AI wrong values that survive review | 0 | new |
| Switch decision (indicative) | AI-as-used ≥ rules on every critical field, AI-alone wrong ≤ 1 per field, reading failure ≤ 5 %, on ≥ 30 unique scanned invoices | new, Sir to set |
| A claimed rate | per field n ≥ 73 error-free for 95 % lower bound | §2.2 of the plan |
| Main plan Task 4.9 gate | ≥ 97 % critical-field accuracy overall, no field < 95 % | main plan |

### 4.14 Dependencies and prerequisites
Owner/Sir supply and label more scanned invoices (AT-1); KI-006 fixed or dense pages counted separately (AT-3); scorer extended (AT-2); a written vLLM budget and the owner's go (memory: one go + log before real calls); beta backup + tested restore; switch back to rules after each window.

### 4.15 Remaining implementation tasks
AT-0 … AT-6 in §7.

---

## 5. Change analysis vs `docs/accuracy-plan.md`

### 5.1 Missing testing steps
1. Person-review measurement (Use suggested / Keep current / Verify) — not in any card.
2. In-app link and reconciliation scoring against truth — the bench has them, the app run (PD-5c) does not.
3. Line cells other than amount in the app scorer.
4. Expected reconciliation status in truth.
5. Error classes for AI readings and review.
6. Fresh-read guarantee (no cache reuse) in comparative runs.

### 5.2 Existing tasks that need changes

| Card | Change | Reason |
|---|---|---|
| §0 Status | update to D117/D119; add PD-B1/B2, step 8–10, KI-006 | 11 decisions behind |
| §15.2 PD-0b-1 … 4, PD-4a, PD-4b, PD-1a, PD-1d, PD-3a | status → done, with commit and tag (and the D-entry from AT-0) | code and tags exist; plan says pending |
| PD-5c | status "measured once (n = 10, indicative)"; follow-up = AT-4 | D112 says not decision-grade |
| WI-D5 truth set | add line truth, links and expected status per invoice; Tier H two-labeller rule | needed by §4.3 |
| WI-EV3 metric suite | add review, link and status metrics; AI error classes | §4.11–4.12 |
| §15.1 Order | add step 8 = Phase AT | the PD order ends at PD-5 |

### 5.3 New tasks
AT-0 records sync; AT-1 truth set v4; AT-2 scorer extension; AT-3 KI-006 fix; AT-4 comparative run; AT-5 review and downstream validation; AT-6 report and decision.

### 5.4 Dependencies and order
AT-0 first (cheap, no code). AT-1 and AT-2 in parallel. AT-3 before AT-4 (otherwise dense invoices fail and bias the AI arm). AT-4 before AT-5 (same documents). AT-6 last. **Main plan:** no edit needed: AT is a measurement of Task 4.9's gate and feeds AC-11 / the Phase 4 exit gate, both already referenced from §0.

### 5.5 Needs Sir's approval
Acceptance criteria (§4.13); test-set size and source (AT-1); AI request budget (AT-4); KI-006 option (AT-3); PD-3c lump-sum rule; the live switch after AT-6.

### 5.6 Removed or merged
Nothing removed. PD-5c's "Larger PD-5c run" (PROJECT_STATUS next step 3) becomes AT-4. WI-D5 and WI-EV3 stay; AT-1 and AT-2 extend them (cross-referenced, not duplicated).

---

## 6. Proposed edits to `docs/accuracy-plan.md` (for approval)

1. **§0 table:** new row "Accuracy testing (1 Nov 2026)": points to §16; "Date / last decision" → 1 Nov 2026 / D119.
2. **§15.2:** status lines of PD-0b-1, PD-0b-2, PD-0b-3, PD-0b-4, PD-4a, PD-4b → "done (commit a237742 / 7972a45; tag live-20261026-pd1 / live-20261027-pd2; D120)"; PD-1a, PD-1d, PD-3a → "done (6a1a4a7, f3bfb2c; tag live-20261028-b2fix; D120)"; PD-5c → add "measured once, n = 10, indicative; follow-up AT-4".
3. **§15.1:** add "8. Phase AT (§16)".
4. **New §16 "Accuracy testing (AT)":** §2.2 of this file (workflow, short), §4 (testing plan), §4.11 error classes, §4.13 criteria, and the AT phase cards of §7, each with its status.
5. **WI-D5 and WI-EV3 cards:** one line each: "extended by AT-1 / AT-2 (§16)".
6. **Decision log:** D119 (step 10, already owed) and D120 (records PD-B1 and PD-B2 deploys, and adopts §16) — only facts already in git/tags; anything not known is written as unknown.

Nothing else in the plan changes.

---

## 7. Phase-wise roadmap

### AT-0 — Records match the code (docs only)
- **Objective:** the plan and decision log say what is really built and live.
- **Tasks:** write D119 (step 10); write D120 (PD-B1, PD-B2: commits, tags, tests; deploy details marked unknown where not recorded); apply §6 edits 1–3, 5; update PROJECT_STATUS.
- **Files:** `docs/accuracy-plan.md`, `docs/decision-log.md`, `docs/claude/PROJECT_STATUS.md`.
- **Dependencies:** none. **Testing:** `git tag --contains`/`git log` cross-check of every commit and tag named.
- **Done when:** no PD card says pending for built work; §0 names the last D-entry.

### AT-1 — Truth set v4
- **Objective:** enough labelled unique invoices for a decision.
- **Tasks:** Sir/owner choose ≥ 30 new unique scanned invoices (mix of scan types, include dense ones) + their POs/GRNs; label header, lines, links, expected status; two labellers; agreement ≥ 0.95 on critical fields; held-out split.
- **Files:** `work/accuracy-truth/` (owner only), `scripts/truth_tally.py`, `scripts/truth_agreement.py`; truth format v3 + new keys (if the loader needs them: `scripts/accuracy_bench.py:load_truth`).
- **Dependencies:** Sir's approval of the set. **Testing:** tally + agreement.
- **Done when:** tally shows the counts; agreement passes.

### AT-2 — Scorer extension (offline code)
- **Objective:** one scorer for all stages.
- **Tasks:** extend `scripts/pd5c_score.py` + `scripts/pd5c_dump.sql`: line cells (quantity, rate, description, HSN), row found/missed/extra, links vs truth, status vs expected, review outcome, AI error classes, cache-hit flag per reading, failures with detail code; counts only.
- **Files:** `scripts/pd5c_score.py`, `scripts/pd5c_dump.sql`, `backend/tests/unit/test_pd5c_score.py`.
- **Dependencies:** truth format from AT-1 (can start with synthetic fixtures). **Testing:** unit tests with synthetic truth; ruff/mypy on scripts; no ENGINE_VERSION change (no rule path touched).
- **Done when:** tests pass; a dry score on the D112 dump reproduces D112's numbers exactly.

### AT-3 — KI-006 dense-page fix
- **Objective:** dense scanned invoices stop failing at the output cap.
- **Tasks:** option 1 first (log counts per field name; fix `tail_period` for short repeats), one budgeted retry of doc-4 to learn which names repeat; then Sir/owner pick option 2 (compact JSON; needs the server's vLLM version, owner's go), 3 (prompt/schema rule, needs an accuracy run) or 4 (split calls).
- **Files:** `backend/reconbench_app/ai/answer_shape.py`, `ai/worker/openai_compat.py`, `ai/worker/runner.py`; tests in `backend/tests/unit/test_ai_openai_compat.py`.
- **Dependencies:** owner's go and budget for each real call. **Testing:** unit tests; `recon-check`; one real retry; a reading of the other 9 PD-5c invoices unchanged in content (for options 2–4).
- **Done when:** doc-4 reads without `at_output_cap`; no other invoice's values change (option 2) or an accuracy run shows no loss (options 3–4); KI-008 seen end to end.

### AT-4 — Comparative run on beta (PD-5c-2)
- **Objective:** rules vs AI on the AT-1 invoices, fresh reads.
- **Tasks:** §4.4 procedure; budget logged; score with AT-2.
- **Files:** none changed; reports in `work/`; D-entry.
- **Dependencies:** AT-1, AT-2, AT-3, backup + restore test. **Testing:** post-checks as D112 (0 auto links on AI fields, 0 Matched, switch back on rules).
- **Done when:** report with every §4.12 metric for extraction and lines; hard zeros 0.

### AT-5 — Review, linking and reconciliation validation
- **Objective:** measure what the person's review fixes and what reaches links and statuses.
- **Tasks:** §4.7 functional cases (throwaway copy) + measured review; §4.9 links before/after review; §4.10 runs before/after review.
- **Files:** possibly a small functional test file in `backend/tests/integration/` for the button cases not yet covered (check existing PD-2f/PD-4d tests first).
- **Dependencies:** AT-4 documents on beta. **Testing:** the measurements themselves; integration tests on a disposable DB.
- **Done when:** review, link and status tables complete; 0 wrong values after review, 0 false auto links, 0 false Matched — or each failure classified with a card.

### AT-6 — Report and decision
- **Objective:** Sir decides the switch default and the next fix.
- **Tasks:** one report (counts only); compare with §4.13; list the top error classes; propose one improvement card per top class (e.g. handwriting band smart crop, WI-Q1 descriptions, PD-3c).
- **Done when:** Sir's decision recorded as a D-entry; next card chosen.

---

## 8. Questions for Sir

1. **Switch default:** what result would make you set scanned invoices to "Read with AI" by default? (Proposal: §4.13 row 3.)
2. **Test set:** can you provide ≥ 30 new scanned invoices (with their POs and GRNs) that we may label and send to the company AI server? Which vendors or invoice types matter most?
3. **Labelling:** who is the second labeller for the truth set?
4. **Budget:** may we send up to about 150 requests to the company AI server for AT-3 and AT-4? (D112 used 19 for 10 invoices; re-reads double it.)
5. **Dense pages (KI-006):** may we ask the company server for its vLLM version (needed for compact answers)? Which fix do you prefer if option 1 is not enough?
6. **Lump-sum lines (PD-3c):** should an invoice line and PO line with no quantity be compared by amount only?
7. **Review effort:** what review time per AI-read invoice is acceptable?
8. **Per-upload choice:** you asked to choose the method; we built one Settings switch (§S1 of the demo script). Is that acceptable, or do you need a per-upload choice?
9. **Gemini:** should Gemini ever read real invoices (O-25), or stay off?
10. **Targets:** do the main plan's targets (≥ 97 % critical fields, no field < 95 %) still stand for scanned invoices?
