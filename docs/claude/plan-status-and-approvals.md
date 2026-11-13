# Plan: "Parsed" shown too early, and verify-by-match (13 Nov 2026, revision 2)

Status: APPROVED 13 Nov 2026 (D-013). Phase 1 (steps 1-3, the reading stage) is implemented and
tested, not deployed. Phase 2a (step 4, the engine rule, default off, engine 0.1.20) is implemented and tested, not
deployed. Step 5 onward (measurement, switch-on) waits for the owner's go. Base `a23e0d7`, engine 0.1.19.
Evidence: code read this session (paths cited). Nothing was run; the stack on this machine is
the live one, so nothing was reproduced there. Frequencies come from
`docs/claude/baseline-measurement-20261113.md` (live, 30 days, 8 scanned invoices: small sample).

Revision 2 replaces the approvals part. Owner's point: clicking and checking every field is manual
work with extra steps. New direction: the PO/GRN match itself proves the invoice reading; a person
sees exceptions only.

## 0. The idea in five lines

- POs and GRNs arrive as structured Tally data (baseline: 100 % of cells correct, 0 touches).
- A scanned invoice whose own sums add up and whose quantity, rate and amount equal the PO and
  GRN has been checked by an independent source. A misread digit does not land on the PO value
  and still add up.
- The engine already computes every one of those checks. What stops a zero-click Matched today is
  three deliberate gates (G7-G9), not missing logic.
- New rule "proved by match": when all the evidence in section 2 holds, the gates open for that
  invoice only. Anything less behaves exactly as today.
- Default off. Measured silently first. The owner switches it on.

## 1. Gaps

Problem 1 (status), unchanged from revision 1
- G1 `reconbench_app/ingestion.py:list_files` returns `source_file` rows only -> the file row shows
  "Parsed" while its documents are `waiting` -> add a server-derived `stage` (+ `stage_since`) per
  file -> risk: API change (openapi regen); one extra query per list call.
- G2 `web/src/pages/IngestionPage.tsx` `TERMINAL_STATUSES` counts `parsed` as done -> progress hits
  100 % and the summary opens early -> use `stage` -> risk: low.
- G3 `web/src/components/IngestionPreview.tsx:552` shows "Parsed" / "Needs verification" beside the
  "Waiting for reading" chip -> one badge from `stage`; rules values marked preliminary -> risk: low.
- G4 `IngestionPreview.tsx` (effect ~787) loads once -> the AI result never appears until reopened
  -> refetch on the existing poll interval while a document waits -> risk: low.
- G5 one `waiting` state in `reading_state.py`; `ai_request.request_state` and `sent_at` already
  separate "Waiting for AI" from "Reading with AI" -> derive, no migration -> risk: low.
- G6 no elapsed time; only the 1800 s sweep (`ai/ledger.py:sweep_requests`) -> show elapsed, and
  "taking longer than usual" after 300 s -> risk: none (text only).
- Not a gap (read in code): parse and `mark_waiting` share one transaction
  (`ingestion.py:2576 -> _queue_vision_reading`); mapping and recon skip non-ready documents
  (`reading_state.ready_clause`). The bug is display only.

Problem 2 (approvals): the three gates that force a click on every AI value
- G7 `reconbench_core/recon/engine.py:_unverified_ai_values` + check `s1.ai_values_verified`
  (~1674): any AI-read value without a person's verification adds `AI_VALUE_UNVERIFIED`, and
  `low_confidence` (~2166) then keeps every line out of Matched -> exempt an invoice that is proved
  by match; exempt fields that do not affect payment -> risk: this is the hard-zero gate, so the
  proof must be strict (section 2) and tested per leg.
- G8 `reconbench_core/mapping/links.py:_field_is_verified` (~409, "only a person verifies an AI-read
  value") and the downgrade at ~3478 (auto link -> suggested when any side has unverified AI values)
  -> `LINK_INFERRED` and a Confirm link click -> a printed PO reference that both readers read the
  same, on an open PO of the same GSTIN, counts when the whole case is proved -> risk: false
  auto-link; handwritten references stay excluded (D-005).
- G9 `engine.py:_gate_confidence` + `merge.py` cap 0.69 < gate 0.70: only a person's check lifts an
  AI value over the gate -> a value proved by match counts as certain -> risk: same as G7.
- G10 `web/src/components/AiValuesVerify.tsx` asks a person about every AI value, including
  description, HSN, place of supply -> ask only about payment-critical values that failed the
  proof; the rest is exported as "not checked" -> risk: a non-critical value may be wrong in the
  export (labelled).
- G11 KI-006: 1 of 8 live AI readings failed, 6 of 8 hit the output cap -> every failure is an
  exception by definition -> fix options in `plan-ki006-and-extraction-gaps.md`.
- G12 KI-003: 2 failing page-split integration tests -> no split automation until fixed.

## 2. The proof (all legs must hold; otherwise today's behaviour)

| payment-critical value | what proves it without a person |
|---|---|
| supplier | GSTIN passes checksum and equals the linked PO's vendor GSTIN (`s6.vendor_gstin_valid`, `s6.vendor_match`) |
| PO reference | printed (not handwritten), both readers read the same text (`cross_check` = agree), and it is an open PO of that vendor (`s1.po_open`, `s2.po_link`) |
| line quantity | equals PO and GRN quantity (`s4.cumulative_qty_vs_po`, `s4.cumulative_qty_vs_grn`), and qty x rate = amount (`s5.line_math`) |
| line rate | equals the PO rate exactly (`s5.unit_rate`, no tolerance band for the proof) |
| line amount, taxable | lines sum to taxable (`s5.taxable_sum`) |
| tax, grand total | taxable + tax = grand total (`s5.grand_total`), tax agrees with the rate (`s6.computed_tax`), and both readers read the same grand total |
| invoice number, date | not provable by the PO: both readers agree and no look-alike character (existing dual-read rule); otherwise a person verifies these two values only |

Always disqualifying: any failed or review check on the case, `AI_LINES_MISSING`, a `check_failed`
or `LLM_DISAGREEMENT` on a critical value, a duplicate flag, a lump-sum line, a handwritten-only
reference, an unresolved vendor. Line description and HSN are never auto-verified (RULE-DESC);
they are simply not asked.

What a person still does: invoices with a handwritten PO number (one Confirm click, D-005);
invoice number/date when the readers disagree; every real mismatch; every failed reading.

## 3. Approval table (rows 1-8)

| approval | trigger | frequency, click cost (live 30 d) | decision | evidence relied on |
|---|---|---|---|---|
| 1 type mismatch | `mismatch_state = suggested` | 0 recorded; 1 click | keep human | zone is the user's intent |
| 2 page split | `PAGE_SPLIT_SUGGESTED` | 0 recorded; 1 click | keep human | KI-003 |
| 3 duplicate holds | identity collision | 0 recorded; 1 click | keep human | same-bytes copy already auto-skipped |
| 4 CSV mapping | unknown CSV layout | 0 recorded; 1 dialog | keep human | no independent evidence |
| 5 verify/correct values | OCR < 0.70, missing field, QA fail | 35 corrections on 7 AI docs; digital 5 saves, 0 values changed | auto with audit when proved by match; else only the failing critical values | section 2 |
| 6 verify AI values | every AI document (MG-4) | 48 touches on 7 docs; 67 % of values AI = OCR, none of those changed | auto with audit when proved by match; non-critical values not asked; else only the failing critical values | section 2 |
| 7 AI reading failed | `reading_state = failed` | 1 failure, 0 clicks | keep human (D-011); cut failures (KI-006) | owner decision |
| 8 handwritten "Use as" | handwritten PO/GRN number | not measured | keep human (D-005) | owner decision |

Downstream: with rows 5-6 proved, the Confirm link click (6 touches on 4 docs) goes too for printed
references. Accept item match (70 touches, 1 doc) is mapping, out of scope; noted only.

## 4. Ordered change list

Problem 1 (independent of everything below)
1. P1-a Backend `reading_state.stage(...)` -> `reading | waiting_for_ai | reading_with_ai | ready |
   needs_review | ai_failed` + `stage_since`, on `list_files`, `list_documents`, document details.
   Openapi + web types regenerated. No migration, no engine bump.
2. P1-b Web: file row, progress, summary and preview badge render `stage`; preliminary label.
3. P1-c Web: preview refetch while waiting; elapsed time and slow hint.

Problem 2
4. P2-a Core rule, default OFF: `ReconciliationConfig.proof_by_match: off | on` (`recon/types.py`)
   and one pure function in `recon/engine.py` implementing section 2. With `off` the engine output
   is byte-identical to 0.1.19 (checked with `scripts/compare_engine_outputs.py` on the fixtures).
   ENGINE_VERSION bump + rules hash. Hard-zero scenario tests land in this step.
5. P2-b Silent measurement script (next to `scripts/baseline_report.py`): read-only on the live
   database, loads each AI invoice as it was before a person touched it, runs the pure engine in
   memory with the rule on, compares with the result after people verified. Prints counts only:
   would-go-straight-through, and would-be-wrong (must be 0). No write, no model call.
6. P2-c Owner reads the two numbers and decides (section 6).
7. P2-d Switch on: workspace config, audit record per proved invoice (which checks proved it),
   "Proved by match" shown on the case and in the export Field Origin sheet. Mapping page shows the
   link as proved, not as waiting for Confirm.
8. P2-e Web: `AiValuesVerify` asks only about critical values that failed the proof.
9. P2-f Second layer, later: vendor track record (the owner's idea) for cases the match cannot
   prove alone, e.g. invoice number/date. Needs its own measurement.
10. P2-g KI-006 fix and KI-003 tests when the owner picks them up.

Not planned: automation of rows 1-4, a new status column, websockets, a risk-sorted queue.

## 5. Tests

Problem 1
- Integration with `ScriptedProvider` (no network): scanned invoice, switch on AI -> stage is
  `waiting_for_ai`, then `reading_with_ai`, never a final stage until the AI version is current;
  failure -> `ai_failed`; digital PDF and switch on rules -> final stage at once.
- Unit table test for `stage()`; web vitest: no "Parsed" for a waiting stage; refetch stops.

Problem 2 (synthetic fixtures only, `fixtures/SCN-*` style, in `tests/scenarios`)
- Rule off: every existing scenario unchanged; engine output identical.
- Rule on, clean AI invoice that equals PO and GRN -> Matched, zero person actions, audit present.
- One test per leg, each must NOT match: quantity misread; rate misread; a misread that equals the
  PO value but breaks the sums; sums that close but differ from the PO; readers disagree on grand
  total; GSTIN of another vendor; handwritten-only PO reference; reference of a closed PO;
  `AI_LINES_MISSING`; duplicate invoice number; lump-sum line.
- No false auto-link: a proved case never promotes a content-only or handwritten link.
- `tests/scenarios/test_hard_zero_guards.py` and the full suite stay green.
- Full gate: pytest unit/parsers/property/scenarios, ruff, mypy --strict, import-linter,
  scripts/check_*.py, web lint + typecheck + vitest.

## 6. Decisions needed and open risks

Answered 13 Nov (D-013): DN-1 = b (proved values count as verified), DN-2 = yes (printed PO number
links automatically when the whole invoice is proved), DN-3 = keep one click for handwritten numbers.
DN-8 was built as "show, marked preliminary". DN-4 to DN-7 and DN-9 are still open.

- DN-1 (reopens PD-2a/PD-2b, MG-4, O-2): may a value read by AI or OCR count as verified when it
  is proved by match as in section 2? Options: (a) no, keep a person on every AI value (today);
  (b) yes, only when every leg holds (this plan); (c) yes with tolerance bands instead of exact
  equality (more straight-through, weaker proof). Recommended: b.
- DN-2 (reopens the last clause of D-011 and D-012): may a printed PO reference read by AI make an
  auto link when the whole case is proved? Options: yes / keep Confirm link for every AI invoice.
- DN-3 (D-005): handwritten PO numbers keep one Confirm click. Options: keep (recommended) / allow
  when every other leg holds. Most invoices in the October test set were linked only by handwriting,
  so this decides a large share of the remaining clicks.
- DN-4 (D-011): AI failure still needs a person's choice. Unchanged; confirm.
- DN-5: values that do not affect payment (description, HSN, place of supply) are not asked and are
  exported as "not checked". Accept?
- DN-6: evidence before switch-on. The old gate asked for 73 documents per field; live has 7 AI
  invoices. Options: accept "0 wrong on all available invoices" / run a larger batch first.
- DN-7: may P2-b run read-only on the live database (counts only, as the baseline did)?
- DN-8: show preliminary rules values while the AI reads (read-only), or hide them?
- DN-9: who implements: Claude here, or Antigravity from a handoff (the 2 Nov working rule)?

Open risks
- The straight-through share is unknown until P2-b. Rules reading on scans is 67 % of header
  cells, so many invoices will still fail a leg and reach a person. That is safe, not free.
- The proof shows the invoice is consistent with the PO and GRN. A PO or GRN that is itself wrong
  in Tally is outside it (true today as well).
- Invoice number and date are not provable by the match; a wrong number weakens duplicate
  detection. Hence the reader-agreement rule for those two.
- P2-b needs an invoice's version from before a person touched it; the loader for that is new
  script code and its effort is an estimate until tried.
- The 30-day sample is 8 invoices; every frequency above is weak.
