# Analysis of "Invoice-wise Software Issues v2" (run 2, engine 0.1.16)

Date: 2026-11-03. This is an analysis only. Nothing has been changed.
Invoices are named by the section numbers of the tester's report (§1–§10). No real invoice values appear here.

**Evidence used:**
- Code read by four Sonnet agents (export, extraction, linking, engine), and their claims checked against the code.
- Read-only queries on the live DB:
  - `recon_case` for run 01a1a1ec;
  - the `document_version` history;
  - `field_evidence`;
  - `audit_log`;
  - `document_warning`.

**Labels:** "verified" means code or data was checked (cited). "hypothesis" means inferred.

## 0. Three findings that change the picture

1. **§5 is not dropped because of rotation** (verified).
   - Its rules reading is correct. Every header value in the current version agrees with the manual result.
   - The document is in `reading_state = failed` (`invalid_output`). That is the "Waiting for reading" state after an AI reading failed: KI-006, the output cap.
   - Runs skip any document that is not `ready` by design: `mapping_service._load_current` filters `reading_state == 'ready'` (PD-2f).
   - The real defects:
     - nothing in the run or the export says the document was left out;
     - the AI reading was retried 5 times instead of using "Read with rules".
2. **§8's wrong taxable value was typed in by a person, not extracted from the e-way bill** (verified).
   - Version 6 was saved on 3 Nov at 11:17 by "fields reviewed or corrected from the document preview". Its `taxable_total` evidence is `source=manual`, page 3.
   - The app's own check opened `CORRECTION_QA_FAILED` ("Corrected values do not reconcile: taxable total, grand total"), but the save still marked the value person-verified.
   - The rules reading had the true taxable value as a candidate in version 1, but picked another.
   - The rules path cannot read "Value of Goods": that label is not in the label list (grep returns 0 hits). It also drops pages it recognises as e-way bills: `extract.py:822-832`.
3. **§7's "four GSTINs" are not an extraction error** (verified).
   - The invoice stores one GSTIN, and it is the correct one.
   - Export column B shows the vendor's registered GSTINs instead (`export_service.py:456,477`). Those are the four state registrations of one PAN, which `vendor.py:plan_vendor_anchors` correctly groups as one vendor.
   - The separate marketplace Vendor Summary row is that vendor. It is named after the POs' vendor name.
   - A second, lower-case marketplace vendor has a different PAN, so it is a different legal entity. This is a naming issue, not a grouping bug.

## 1. Per-invoice analysis

### §1 — Matched, agrees
- No issue apart from the cross-cutting Payable label (C1).

### §2 — Unlinked, agrees
- **Root cause:** the PO and GRN are in the service series, which was not uploaded (data gap).
- **Fix:** upload the service-series PO and GRN exports. No code change.

### §3 — Matched; serial difference missed; link confidence 0.8
- **Expected:** the GRN serial typo is surfaced.
- **Actual:** Matched, with no serial check.
- **Root cause** (verified):
  - No check in `engine.py` reads serials.
  - The rules extractor does not capture S/N rows. They only end the description (`table.py` `_ATTRIBUTE`).
  - Serials exist only as `extras["serials"]`, from the AI reader (`vision.py:1071`) and Tally XML (`parsers/xml.py:783`).
- **Link 0.8** is correct behaviour.
  - The refs on this invoice are handwritten. They go through `links.py:_handwritten_header_links`, which gives `step3_min_score` = 0.80 and suggested status.
  - The read refs carry small misreads (verified in data).
  - A person has since confirmed the link. A printed ref gets 0.99 and auto.
- **Tester's fix:** "add serial comparison". Agree.
- **Recommended:**
  - Capture S/N on invoice and GRN lines into `extras["serials"]`.
  - Compare only when both sides have serials.
  - On a difference, add a WARN, `SERIAL_DIFF`, so the status becomes Matched with flags.
  - Never block payment on it alone, because a GRN typo is not an invoice error.
- **Impact:**
  - a new reason code, which needs a catalogue migration (as `test_pd2b_reason_code_migration` does);
  - an ENGINE_VERSION bump;
  - no effect on invoices without serials.
- **Tests:**
  - unit tests: equal serials, a one-digit difference, serials on one side only (no check);
  - re-score §3.

### §4 — Matched; TAX_RATE_DIFF gone; HSN not reported
- **Root cause** (verified in data): the invoice line's rate was read as 2.5, which is the CGST half rate. The PO line says 5.
- In 0.1.16, `engine.py:_line_tax_rate` doubles a rate only when CGST equals SGST and amount × rate equals CGST. Both are true here, so 5 = 5.
- **The old TAX_RATE_DIFF was a false flag.** Its removal is intended.
- **HSN:**
  - In the app the PO line has no HSN, so `s6.hsn` has nothing to compare. The tester's HSN comes from the XML dump.
  - The app has no HSN-to-GST-slab table, so "plastic HSN at 5%" cannot be checked. That is a GST-compliance check, not a 3-way-match check.
- **Tester's fix:** "confirm intended". Confirmed.
- **Recommended:**
  - no engine change;
  - check why the PO line has no HSN (how it was imported);
  - an HSN-slab table would be a separate product decision for Sir.

### §5 — Missing from output
- See 0.1. **Expected:** Matched, because its rules values are right. **Actual:** left out of every sheet with no warning.
- **Root cause:** AI reading failed (KI-006), the document is stuck waiting, and runs skip it by design.
- **Tester's fix:** "warn, handle rotation". The warning is right. Rotation is not the cause: OSD (`local_hybrid.py:_orientation`) and the rules reading worked.
- **Recommended:**
  - **Now, no code:** the owner clicks "Read with rules" on that document, then re-runs. Expected result: Matched (hypothesis until run).
  - **Code:** add a "Not included" list to the run summary and the export: documents with `reading_state != ready`, and files with `source_file.status` failed or partial (state and code only).
  - Fix KI-006 separately.
- **Impact:** export only. `P0_SHEETS` and sheet-list tests change (`test_export_workbook.py:131-139`, `test_phase4_task_411_413.py`).

### §6 — Exception (TOTAL_MISMATCH): a false positive
- **Root cause** (verified, `engine.py:910-1045`):
  - The lump-sum line has no qty or rate, so it adds nothing to `expected`.
  - Its payable is set to 0 and its whole amount goes to at-risk.
  - `s5.total_vs_expected` then compares the header taxable against an `expected` that is missing that line.
  - The PO line's amount is never read (`_line_amount` is used only on invoice lines).
- **Hidden hard-zero gap** (verified): if every line is lump-sum, `expected` is 0 and the total check is skipped (`if expected:`). The case can then be **Matched with payable 0 and nothing compared**.
- **Tester's fix:** "carry the PO amount into expected". Right direction, but incomplete.
- **Recommended (PD-3c, needs Sir's decision):** for a goods line where both the invoice and the PO line lack qty and rate:
  - compare the invoice amount with the PO line amount using the existing `unit_rate` tolerance;
  - on a pass, count the line in `expected` and in payable;
  - on a fail, or with no PO amount, mark the line Needs review;
  - never leave it Matched without a comparison.
- **Impact:** ENGINE_VERSION bump and rules hash. Lines with qty are unchanged.
- **Tests:**
  - unit tests: equal amounts give Matched; a different amount gives review; all lines lump-sum gives no silent Matched;
  - hard-zero scenarios;
  - re-score §6.

### §7 — Needs review; totals unread; MATH_ERROR gone
- **Expected:** totals read, then Matched (manual check: a 1-paisa rounding difference only).
- **Actual:** taxable, tax and grand total are all NULL in every version, including the AI reading and the person's save.
- **Root cause** (verified):
  - `extract.py:_summary_candidates` reads a bare "TOTAL" as grand total only. Nothing turns an unlabelled amount into tax.
  - `verify.py:solve_document` never derives a header total. With no tax candidate it rejects grand ≠ taxable (`verify.py:440`).
  - Why the grand total ends up NULL rather than unconfirmed is not fully explained without the file (hypothesis: the token shape differs).
  - KI-015 covers the table side.
- **MATH_ERROR gone:** intended. The old failure treated missing tax as 0.
  - The case still cannot be Matched: `grand_total` NULL makes `Document.confidence` 0 (`schema/__init__.py:540`), so the extraction gate keeps it in review.
- **The tester's principle is still partly right** (verified gap):
  - The checks `s5.taxable_sum`, `s5.grand_total`, `s5.total_vs_expected` and `s6.computed_tax` all skip silently on None (`engine.py:1107-1186`).
  - So an invoice with a read grand total but blank taxable and tax can reach Matched with the header never checked against the lines.
- **Tester's fix:** "fail when blank". Partly agree.
- **Recommended:**
  - (a) A new REVIEW check, `s5.header_totals_read`. It fires when the invoice has lines but no taxable, or line tax > 0 and no header tax. Reuse `LOW_CONFIDENCE_DATA`, so no new code is needed.
  - (b) Derived header totals in extraction (the automation you asked for):
    - taxable = the line sum; tax = the line taxes; grand = taxable + tax + round-off;
    - origin "derived";
    - accepted without a person only when an independent figure agrees within tolerance: a printed grand total, amount in words, the e-invoice QR, or the GRN/PO total. Otherwise it is pre-filled and stays Needs review.
- **Impact:**
  - (a) is an engine change (ENGINE_VERSION bump).
  - (b) touches `verify.py` and `extract.py`. No version bump, but the hard-zero scenarios must stay green.
- **Tests:**
  - unit test: a label-less totals row;
  - unit test: derived totals not accepted without a second figure;
  - property test: a derived value is never person-verified.
- **Display (C2):** the Exceptions Amount and ₹ Invoiced need the same fallback.

### §8 — Needs review; wrong taxable; garbled lines
- **Root cause, taxable:** a person's correction (see 0.2). The ITEM_UNSURE, MATH_ERROR and TOTAL_MISMATCH flags are the system correctly catching it.
- **Tester's fix:** "never take taxable from an e-way bill". Extraction already doesn't, so the fix belongs at the save.
- **Recommended:**
  - (a) When correction QA fails, the save keeps the values but does **not** mark the failing fields verified. The person must fix them or give an override reason.
  - (b) Warn when a picked value comes from a page whose document number differs from the invoice's. `extract.py:317-377` already finds such e-way pages: `ATTACHED_EWAY_BILL_OTHER_DOCUMENT`.
  - **Now, no code:** correct the taxable value on this invoice.
- **Garbled lines and at-risk:**
  - `table.py` maps columns per heading band. Numbers are placed by their right edge (`band_for`), so a drifting number can land in the next column on one line (verified mechanism; which lines drifted is not checked).
  - The b16 '@'→0 fix covers OCR pages only. This invoice's line text may come from the AI or text layer (hypothesis).
  - The freight that is not on the PO is a real difference.
- **Unbilled PO lines:** see C5.
- **Tests:**
  - integration test: a save with QA failure leaves fields unverified and the case Needs review;
  - re-run §8 after the person's fix.

### §9 — Unlinked; MATH_ERROR
- **Root cause, link** (verified):
  - The invoice's PO ref was read correctly, but that PO is not uploaded.
  - `links.py:3045-3054` deliberately refuses to guess another PO when a read PO ref is missing. A test pins this.
  - The invoice→GRN link exists and a person confirmed it. The engine accepts only invoice→PO links (`engine.py:1399-1414`), so the case is Unlinked.
- **Root cause, MATH_ERROR** (verified in data):
  - The current version has 10 lines with qty, rate and amount, so the "13 lines" were an earlier version.
  - Several amounts carry a share of freight spread across lines. Two lines have rate and amount from the wrong columns.
- **Tester's fix:** "link via the GRN / invoice-to-GRN match".
- **Assessment:**
  - Uploading the PO is the correct fix.
  - A 2-way invoice↔GRN mode without a PO is a new business rule. It is Sir's decision. If approved, it should never give plain Matched: at most "Matched (no PO)" with a flag.
- **Lines:** spread freight needs a rule. When the line amounts minus qty × rate add up to the printed freight, accept them. This extends the b16 `_line_freight` logic.

### §10 — Unlinked; total 0
- **Root cause, link** (verified):
  - The person assigned the vendor. The PO and GRN have the same vendor, and the GRN→PO link is confirmed.
  - The invoice's GRN ref was misread.
  - The PO and GRN have **no lines**. The content search (`links.py:_period_invoice_resolutions`) needs a line-item match ≥ 0.80, so it finds no candidate.
  - No search uses vendor plus amount.
- **Root cause, total:** no rule sets grand = taxable when there is no tax, and the person's save left it blank (verified, `extract.py:971`, `verify.py:435`).
- **Tester's fix:** "fallback link by vendor, date, amount, GRN". Agree, **as suggested links only**.
- **Recommended:**
  - Add one pass in `links.py`, run after the content pass. It applies to an invoice that has a vendor, no link, and no read PO ref.
  - It suggests a link only when **exactly one** same-vendor open PO, or one GRN linked to a PO, has a total within the existing tolerance and a date within `date_normal_days`, with no runner-up.
  - Build it with `force_suggested=True`, confidence ≤ 0.80, and the evidence "inferred from vendor, date and amount".
  - Grand total: covered by the derived totals in §7(b).
- **Impact:** a mapping rule path (ENGINE_VERSION bump). It cannot create an auto link or a false Matched, because LINK_INFERRED keeps the case in review until a person confirms.
- **Tests:**
  - unit tests: a unique candidate gives a suggestion; two candidates give none; a read but missing ref gives none; the link is never auto, even with `link_auto_accept=0`.

## 2. Cross-cutting defects

| # | Tester's defect | Verdict | Recommended |
|---|---|---|---|
| C1 | Payable excludes GST | **Intended.** `payable_taxable` is defined ex-GST in the source docs (`App_Flow.md:581`). The header label hides it. | Export only: label it "Payable (ex-GST)" and add a "Payable incl. GST" column. No engine change. |
| C2 | ₹ Invoiced understated | **Defect.** Cached cells, the Summary cache, Vendor Summary and Exceptions use `invoice_total`, with NULL counted as 0 (`export_service.py:505,702,744,893`). The recalculated formula uses taxable + tax. | One fallback helper, `grand_total`, else taxable + taxes, marked "not read". The real fix is §7(b). |
| C3 | No serial check | Missing feature | §3 |
| C4 | No e-way bill cross-check | Extraction already drops classified e-way pages. The real hole is the person's save. | §8 (a) and (b) |
| C5 | No open PO balance | **Defect (reporting).** `po_line_ledger.open_qty` is computed but never exported. | A "PO Balance" sheet: open qty and value per PO line. Read-only, low risk. |
| C6 | OCR / multi-line parsing | Real. Column drift by right edge; a row needs an amount to start an item. | Later work: cell re-reads for numbers (proposed earlier), and spread-freight handling (§9). |
| C7 | No fallback link | Real | §10, suggested only |
| C8 | Silent drop | Real, but the cause is the waiting state, not rotation | §5 "Not included" list |
| C9 | Item false flags | Fixed for §3 and §4. §8's lines are garbled text, not matching logic. | C6 |
| C10 | False MATH_ERROR §4 | Fixed, intended | — |
| C11 | Arithmetic skip on blanks | Intended for §7, which stays in review, but a real gap exists for a read grand total with blank taxable | §7 (a) |
| C12 | TAX_RATE_DIFF gone | Intended: the old flag was false | — |

## 3. Recommended order

1. **Owner actions, no code:**
   - "Read with rules" on §5;
   - correct §8's taxable value;
   - upload §9's PO and §2's service-series PO and GRN;
   - Sir decides PD-3c (§6) and the 2-way rule (§9).
2. **Safety first (hard-zero):**
   - §7(a) header-totals check;
   - §6 lump-sum compare (with PD-3c), so an all-lump-sum invoice is never silently Matched;
   - §8(a) a failed-QA save is not verified.
3. **Visibility:**
   - "Not included" list (§5);
   - GSTIN column shows the invoice's own GSTIN (0.3);
   - Payable labels and the incl-GST column (C1);
   - ₹ Invoiced fallback (C2);
   - PO Balance sheet (C5).
4. **Automation:**
   - derived header totals with a second-figure check (§7b, also §10's total);
   - fallback suggested link (§10);
   - serial capture and compare (§3);
   - spread-freight lines (§9).
5. **Later:** OCR column drift and row starts (C6); an OSD-unsure warning; the HSN-slab table (Sir).

**Expected effect** (hypothesis, to be re-scored before any claim):
- With the step-1 owner actions alone, §5 is likely to reach Matched.
- With steps 2–4 and a PD-3c amount rule, §6, §7 and §10 are likely Matched after one confirm click on the suggested link (§10).
- §8 and §9 stay in review on real differences.

## 4. Validation approach

- **Per change:** unit tests first (tdd); `make check-python`; hard-zero scenarios (`test_hard_zero_guards.py`); ENGINE_VERSION and rules hash where rule paths change.
- **Integration:** a throwaway postgres:16.15 run for the save, export and link changes.
- **Replay:**
  - restore the latest live backup into a throwaway DB;
  - run the new engine on the same snapshot;
  - diff case statuses and reason codes per invoice against run 01a1a1ec;
  - every change in status must be explained;
  - zero new Matched cases may appear where a manual mismatch exists.
- **Deploy:** only after the owner reviews the replay diff, with the same backup and restore check as b16.
