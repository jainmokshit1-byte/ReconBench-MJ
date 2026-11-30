# Session notes — 1–2 Nov 2026 (live test, b13/b14 fixes, reconciliation review)

Sanitized: no supplier names, GSTINs, amounts or document numbers. Invoices are named by short id (inv01–inv10). The detailed records with real values are local only in `work/live-test-20261101/` (git-ignored).

---

## 1. Planning work (start of the session)

**Request:** the Monday demo script, current status, workflow explanation, accuracy-testing plan, change analysis, phases and questions for Sir. The existing plan was not to be changed without first showing what would change and why.

**Delivered:**
- `docs/demo/monday-demo-20261102.md`: the demo script. Scene 1 answers "what is the current extraction accuracy?" from `docs/accuracy-plan.md` §0 (PH2 gate not met; numbers from D98).
- `docs/claude/plan-accuracy-testing.md`: the accuracy-testing plan, phases AT-0 to AT-6. Its D-number references were later shifted to D119/D120.

**Not done (waiting for approval):** merging `plan-accuracy-testing.md` into `docs/accuracy-plan.md` (AT-0).

---

## 2. Live QA test of 10 real invoices (1–2 Nov)

### Ground rules set by the owner
- **Option B:** Claude may read the real values. Detailed reports stay in `work/` only; nothing real goes into git or docs.
- No reset of live data. The owner removes old documents from the front end only.
- **Budget:** up to 40 company-vLLM requests, 0 Gemini.
- Claude asks before every action that changes data. The owner does all the clicks.
- Beginner-friendly explanations (the owner was learning extraction, AI vs rules, Use Suggested / Keep Current / Verify, Mapping and Reconciliation).
- A backup was taken first.
- **File access:** the Read/Write tools were denied on `work/**`. The owner approved copying the test files into a session scratchpad, to be deleted after the analysis. No other `work/` files were to be accessed.

### Records written (local, in `work/live-test-20261101/`)
| File | Content |
|---|---|
| 00-budget | AI request budget and counters |
| 01-observations | running observations (OBS-n) |
| 02-file-ids | file → document ids |
| 03-truth | ground truth read from the files |
| 04-relationships | which invoice belongs to which PO/GRN |
| 06-extraction-report | extraction value check |
| 07-mapping-report | mapping check |
| 08-vendor-assignment | vendor assignment investigation |
| 09-vendor-rematch-and-grn | vendor re-match + GRN re-upload checks |
| 10-recon-review | reconciliation value-level review |
| files/, patches/ | test files; web patch for the Mapping page |

### Extraction findings (report 06)
- Digital invoices read well with rules.
- Scanned invoices went to AI (the switch is on AI, version 45). 9 of 10 AI readings were cache hits (0 tokens).
- **inv02** failed AI reading at the output cap (KI-006, dense page). Its rules reading was correct.
- **Unlabeled totals rows:** header totals were not read when the totals row had no usual label (inv07, inv08).
- **Dropped AI lines (OBS-5):** on multi-page invoices, AI line items were silently dropped while the document still said "Read by AI" (`merge.py:_merge_lines`).

### Mapping findings (report 07) → KI-010 and KI-011
- **KI-010:** a person's earlier line-level "Remove" blocked that PO for the whole invoice, so inv10 never got its correct PO again.
- **KI-011:** the Mapping page showed an invoice→GRN link as the invoice's PO, with the wrong PO number and line count, and with Confirm/Change buttons on a GRN link.

---

## 3. Fix b13 — KI-010 and KI-011 (deployed 2 Nov, D118)

**KI-010 (backend):**
- `mapping_service.py`: a new `PriorLinkDecisions` with `record(...)`:
  - a manual rejected header link → rejects that PO for the document;
  - a manual rejected line link → rejects only that (line, PO) pair;
  - a link superseded by resolution → rejects nothing;
  - confirmed → kept as manual;
  - only `inv_po` / `grn_po` links count.
- `_current_link_context` now returns these decisions per document.
- `reconbench_core/mapping/links.py`:
  - a new field `MappingDocument.rejected_line_po_pairs`;
  - a new step `_honour_line_rejections`: it drops the rejected (line, PO) link, and forces other links to that PO to "suggested", with the note "line N to this PO was removed by a person earlier".
- Engine 0.1.14 and a new RULES_HASH.

**KI-011 (API + web):**
- The mapping list now sends `link_type`.
- `MappingPage.tsx` keeps GRN links out of the PO summary and shows them as a separate "GRN … · state · %" line.
- It shows "No PO link yet", and the status is Unlinked when only a GRN link exists.

**Tests:**
- 4 new tests in `test_phase4_mapping_links.py`.
- 6 tests in `test_mapping_prior_decisions.py`.
- 1 web test.

**Deploy and result:**
- Plan: `docs/claude/plan-deploy-b13.md`.
- Commits `0d4c886` and `2ff37fd`, tag `live-20261102-b13`.
- The web fix was built in a scratch copy, because the live web container serves `./web` directly, and applied as a patch at deploy time.
- The live mapping pass changed exactly 1 link: inv10 → its correct PO, as suggested.
- The owner's UI check is still pending.

---

## 4. Vendor assignment investigation (report 08) → KI-012
- After the owner's "Create vendor" + "Assign", only a ledger drain ran. No vendor or link re-matching was queued.
- So a PO with the same name stayed Unassigned, and no link appeared.

## 5. GRN re-upload bug → KI-013
- Re-uploading a GRN PDF that had been uploaded and removed several times always failed.
- **Cause:**
  1. 4 removed copies shared the file's identity, and a prior copy is reused only when exactly 1 candidate exists.
  2. So a new document was created on the deterministic collision key, which an earlier upload already owned.
  3. That raised a unique-key error, which was retried 5 times as if it were a temporary database error.

## 6. Role change (2 Nov)
- Because of a token shortage, from 2 Nov **Claude only writes plans/handoffs and reviews reports**. The **Antigravity agent (Gemini 3.8, high effort)** implements.
- Saved in memory: `feedback_claude_plan_review_only.md`.

---

## 7. Fix b14 — KI-012 and KI-013 (deployed 2 Nov, D121)

**KI-012** (written by Claude before the role change):
- `jobs.py`: `enqueue_vendor_rematch` (one waiting job per workspace via queueing lock `rematch_vendors:{ws}`) and `run_vendor_rematch` (vendor pass → mapping pass → pending recomputes). The task is `reconbench.rematch_vendors`.
- `mapping_service.py:_enqueue_vendor_rematch` is called on assign (only when the vendor changes), create, rename and merge.
- Manual assignments are kept, ambiguous names stay unassigned, and the system never confirms links.
- Tests: `test_jobs.py` (lock test) and `test_vendor_rematch.py` (2 tests).

**KI-013** (agent, from Claude's handoff `docs/claude/handoff-grn-reupload-fix.md`):
- `ingestion.py`:
  - when there are several removed candidates, the most recently removed one is revived;
  - collision-key owner check: a removed owner of the same type is revived, otherwise the upload stops with `DOCUMENT_COLLISION_ACTIVE`.
- `jobs.py`:
  - `InfrastructureRetryStrategy` no longer retries unique-key errors;
  - ingest/parse fail once, with `INTEGRITY_ERROR`.
- Test: `test_reupload_withdrawn.py` (6 tests). The agent's test 5 at first depended on `RB_*` env vars. It was fixed and verified in a clean environment.

**Deploy:**
- Plan: `docs/claude/plan-deploy-b14.md`.
- Gate: 1549 offline tests passed, integration on a throwaway DB, golden self-check.
- Backup and restore check, rollback tags `:pre-b14`, no migration, engine stays 0.1.14.
- Commit `76c0f11`, tag `live-20261102-b14`.

**Verified on live:**
- The GRN re-upload parsed in 1 attempt on 2 Nov 09:15 UTC. The latest removed copy was revived (+1 active document, +1 version, nothing else changed).
- The PO and GRN got their vendor from the upload's own vendor pass (exact name match), and a GRN→PO link was suggested.
- KI-012's re-match job has **not yet been triggered** by a person's vendor change.
- inv08 still has no PO link: its PO PDF was read with no lines or totals, and the invoice has no readable PO number. This was expected.

**Docs fix:**
- Real supplier names had slipped into committed docs. They were reworded in commit `197e1e8`.
- The history of commit `76c0f11` still contains them; reword it before any push (the owner's choice).

---

## 8. Reconciliation analysis (2 Nov)
- **Process:** Claude wrote the handoff `docs/claude/handoff-recon-analysis.md` (read-only, no real values in the agent's report). The owner clicked Run; the agent collected the results; Claude reviewed them against the truth (report 10).
- **Run `01a19b96`:** 9 cases: 3 Unlinked, 6 Needs review, 0 Matched. inv02 was not in the run because its reading failed.
- **Hard zeros held:** 0 false Matched, 0 auto links, 0 new AI requests.

| Inv | Status | Cause | Type | Owner action |
|---|---|---|---|---|
| inv01 | Unlinked | its PO is not in the data | genuine | upload the PO if it exists |
| inv02 | not in run | AI reading failed (KI-006) | app limit | Read with rules |
| inv03 | Needs review | taxable/CGST misread (OCR value kept) + freight inside line amounts | extraction error + WI-R2 | correct the values; a freight variance stays (business decision) |
| inv04 | Unlinked | its PO is not in the data; freight inside 2 lines | genuine + WI-R2 | upload the PO |
| inv05 | Needs review | split CGST rate stored as the line rate; ₹0 shipping row flagged "item not on PO" | false positives | Verify |
| inv06 | Needs review | only unverified AI values + a suggested link | correct hold | Verify + Confirm → should Match |
| inv07 | Needs review | header totals not read; ₹0 shipping row | extraction gap + false positive | enter the totals, Verify, Confirm |
| inv08 | Unlinked | no PO link possible | needs a person | manual link / Manual Recon |
| inv09 | Needs review | only unverified AI values + a suggested link | correct hold | Verify + Confirm → should Match |
| inv10 | Needs review | the variance equals exactly the lump-sum line | rule gap PD-3c | Sir's decision |

**Code note:** `engine.py` (around lines 1418–1432) adds a REVIEW check for a suggested PO link but does not add `LINK_INFERRED` to the case reasons (the GRN branch does). This is low severity.

---

## 9. Are the fixes in the accuracy plan?
| Fix | In `docs/accuracy-plan.md`? |
|---|---|
| Lump-sum line rule (inv10) | yes, **PD-3c**, pending Sir's decision |
| Freight inside line amounts (inv03, inv04) | yes, **WI-R2** ("do not build yet", needs WI-R1) |
| ₹0 charge rows in item matching (inv05, inv07) | partly: WI-R1 covers only the GRN→PO ledger side |
| Split CGST/SGST rate normalisation (inv05) | no |
| `LINK_INFERRED` reason for PO links | no |
| KI-006 dense-page fix (inv02) | no card (only history and the target) |
| Unlabeled header totals (inv07, inv08) | no |
| Silently dropped AI lines on multi-page invoices | no |

---

## 10. Commits and tags (branch `phase2-hosted-ci`, none pushed)
| Commit | What |
|---|---|
| `930ac02` | KI-006 diagnostic (b12, before this session) |
| `0d4c886` | KI-010 + KI-011 API |
| `2ff37fd` | KI-011 Mapping page (tag `live-20261102-b13`) |
| `76c0f11` | KI-012 + KI-013 (tag `live-20261102-b14`) |
| `197e1e8` | docs: real supplier names removed |

**Uncommitted:**
- the `KNOWN_ISSUES.md` status edit;
- untracked: `CODEBASE_CONTEXT.md`, `docs/claude/plan-accuracy-testing.md`, `docs/claude/handoff-recon-analysis.md`, `docs/demo/`, this file.

**Decision log:** D118 (b13) and D121 (b14) are written. D119 (the step-10 record: b11/b12 and the KI-006 root cause) and D120 (the PD-B1/B2 records) are reserved and still owed.

---

## 11. Open items
**Owner's clicks in the app**
1. Verify + Confirm inv06 and inv09 (both should then Match).
2. Read with rules on inv02.
3. Enter the header totals for inv07, then Verify + Confirm.
4. Manual link for inv08.
5. Upload the missing POs for inv01 and inv04, if they exist.
6. A vendor change on Mapping, to exercise KI-012 on live.
7. UI check of inv10 on Mapping (KI-010/KI-011).
8. Set the scanned-invoice switch back to rules when the test is over (it is still on AI, version 45).

**Decisions**
- Sir: PD-3c (lump-sum rule).
- Owner:
  - approve merging the accuracy-testing plan into `accuracy-plan.md`;
  - approve adding the missing fixes as cards;
  - choose when to fix KI-006 (options in `KNOWN_ISSUES.md`).
- Owner: reword commit `76c0f11` before any push.

**Records still owed**
- D119 and D120 in the decision log.
- The sanitized test report for Sir in `docs/`.
- Commit the `KNOWN_ISSUES.md` edit.
- Remove KI-010, KI-011 and KI-013 from KNOWN_ISSUES after the owner's checks.
