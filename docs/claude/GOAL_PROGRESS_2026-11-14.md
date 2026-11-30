# ReconBench goal progress — 14 Nov 2026 (analysis only)

No earlier `GOAL_PROGRESS_*.md` exists, so there is no delta section.

**Labels.** **verified** = run or read in this session (command or path given). **documented** = stated in a repo document, not re-measured. **UNKNOWN** = not measurable now; the missing piece is named.

**Code state measured:** working tree at commit `bdbdfe5`, engine 0.1.22 (the live app runs b23, engine 0.1.21). The verify-by-match rule is OFF in both.

## Measurements run in this session

| ID | What | Command | Result |
|---|---|---|---|
| M1 | Offline accuracy bench, rules + OCR only, no network, 0 AI calls | `docker run --rm --network none … reconbench-worker … scripts/accuracy_bench.py --out work/accuracy-reports/goal-progress-20261114.json` (the `make accuracy-bench` command with its own output name, so `latest.json` is not overwritten) | exit 1, **GATE: FAIL** (see G4). Truth `7486a670b083`, report `3f8b8aa0f509`, 35 files, 51 parsed documents (with copies), 599 s |
| M2 | Per-stage miss attribution of M1 | `… scripts/accuracy_attribution.py --report work/accuracy-reports/goal-progress-20261114.json` | exit 0 |
| M3 | Hard-zero guard tests | `pytest backend/tests/scenarios/test_hard_zero_guards.py -q` | 22 passed, exit 0 |
| M4 | Offline suite | `pytest backend/tests/{unit,parsers,property,scenarios} -q` | 1847 passed, 22 skipped, exit 0 |
| M5 | Live database, read-only counts (connection set read-only) | `psql` aggregates; `scripts/proof_shadow_report.py --run-date 2026-11-14` | see tables |
| M6 | Reader disagreements on live (stored cross-checks and stored crop readings) | scratch scripts, read-only | see section B |

By-products: M1 wrote its counts-only report and reader cache under git-ignored `work/`. I did not open any file in `work/`.

Not run: integration tests, golden harness (documented 13 Nov: 2 cases, self-check passed), web tests, any provider call.

**Limits of the evidence.** The bench counts 51 parsed documents but only **26 unique documents** (documented, `accuracy-plan.md` §3.4): copies and re-scans inflate every bench count below. The live set has **no truth labels**, so on live only "would it pass alone" and "did a person later change it" can be measured, never correctness.

---

## A. Scorecard

Status rule: **Met** = at target with the sample size the plan demands. **Close** = within 5 percentage points of target, or a zero target with 0 observed errors but too small a sample. **Far** = more than 5 points away, or a zero target with an observed error. **Unmeasured** = no number today.

### G1 Extraction — 0 of 9 criteria met

| Criterion | Target | Current | Label, date, n | Gap | Status |
|---|---|---|---|---|---|
| Header fields, rules + OCR, all types | ≥ 98% | 302/373 = 81.0% | verified M1, 51 docs with copies | 17 pts | Far |
| Header by type: invoice / PO / GRN | ≥ 98% | 207/263 = 78.7% / 49/56 = 87.5% / 46/54 = 85.2% | verified M1; 29 / 11 / 11 docs | 10–19 pts | Far |
| Line cells, all types | ≥ 95% | 96/141 = 68.1% (invoice 77/109, PO 10/17, GRN 9/15) | verified M1 | 27 pts | Far |
| Digital PDFs (6 documents, all inside 2 bundle files) | ≥ 98% header, ≥ 95% lines | header 18/30 = 60%; line cells 0/36 | verified M2 | 38 pts; lines total miss | Far |
| Scanned PDFs (33 documents) | same | header 224/283 = 79.2%; line amount 78/111, quantity 65/102, rate 63/106, description 57/108, HSN 49/75 | verified M2 | 19–47 pts | Far |
| Structured XML (Tally full vouchers) on live | no person needed | PO 250/251 and GRN 249/250 need no check | verified M5 | 1 document each | Close (correctness itself UNKNOWN: no truth) |
| AI reading accuracy (scans) | ≥ 98% header | 101/136 unique headers = 74.3% | documented D98, 20–22 Oct, 20 unique docs | 24 pts | Far (stale) |
| Wrong value auto-accepted | 0 | FALSE_SAFE 0; trusted-but-wrong fields 1 | verified M1; 18 auto-verified docs | 1 wrong value at verified confidence | Far |
| AI-read failure on dense pages (KI-006) | 0 | not fixed; rate UNKNOWN | documented KNOWN_ISSUES; 1 known document | — | Unmeasured |

- Digital vs scanned split by document type together (for example "digital invoices") is **UNKNOWN**: the truth set has no digital invoice, and the 6 digital documents are POs and GRNs inside bundles.
- Critical fields from M2 (PDF documents, with copies): date 38/39; document number 31/39; PO/GRN references 8/15; totals and tax 91/122; vendor name and GSTIN 74/98.
- AI accuracy today is **UNKNOWN**: M1 found no stored readings for its default provider (`missing: 39`). To score the stored company-server readings without sending anything: `make accuracy-bench-vllm BENCH_ARGS="--vision-base-url <server url>"` with the default page budget 0 (0 calls; needs the server on the allow-list variable). A fresh read is 67 pages = 67 calls, which is over the 25-per-operation budget, so it needs three runs and the owner's go.

### G2 No human data verification — 0 of 4 criteria met

| Criterion | Target | Current | Label, n | Status |
|---|---|---|---|---|
| Documents fully auto-verified, rules path | ≥ 90% digital, ≥ 60% scans | 18/51 = 35.3% (invoice 6/29, PO 6/11, GRN 6/11) | verified M1 | Far |
| Fields a person must touch per document | ≤ 2 | 4.96 (invoice 6.52, PO 3.09, GRN 2.73) | verified M1 | Far |
| Scanned invoices that pass with no person (live) | high | 0 of 17 today (rule OFF); 1 of 17 if the rule were ON; 0 wrong | verified M5 | Far |
| Live invoices still waiting for a person's value check | low | 13 of 21 | verified M5 | Far |

The 15 approval points of `PROJECT_CONTEXT.md` §6:

| # | Point | Class | Volume | Blocker |
|---|---|---|---|---|
| 1 | Upload zone mismatch | one-time intent | UNKNOWN | keep |
| 2 | Page split | data verification | UNKNOWN | technical (KI-003, split accuracy never measured) |
| 3 | Duplicate holds | business decision | live: 1 duplicate case | by design |
| 4 | CSV column mapping | one-time config | UNKNOWN | by design |
| 5 | Verify / correct values | data verification | bench: 33 of 51 documents | technical (extraction, G1) |
| 6 | Verify AI-read values | data verification | live: 16 of 17 AI-read invoices | owner policy (MG-4, rule OFF) and technical (reading doubts) |
| 7 | AI reading failed | data verification | live: at least 1 document seen failed today | owner policy (D-011) and technical (KI-006) |
| 8 | Handwritten note "Use as" | data verification | live: 17 of 17 AI-read invoices carry a handwritten PO note | owner policy (D-005) |
| 9 | Vendor assign / merge | data verification | live: 223 pending merge suggestions; 8 documents without a vendor | technical (mid-band names) |
| 10 | Confirm links | data verification | live invoice→PO: 10 suggested, 7 confirmed by a person, 2 automatic | owner policy (D-005, unverified-AI link gate) and technical |
| 11 | Accept item match | data verification | live: 3 invoices | technical (no measurement) |
| 12 | Case decisions | business decision | live: 9 needs_review, 1 exception, 4 unlinked | by design |
| 13 | Manual reconciliation | business decision | UNKNOWN | by design |
| 14 | Settings, consent | one-time config | — | by design |
| 15 | Export retry, file removal | one-time action | — | by design |

### G3 Reconciliation — 2 of 7 criteria met on the evidence available

| Criterion | Target | Current | Label, n | Status |
|---|---|---|---|---|
| FALSE_MATCHED | 0 | 0, but 0 cases were Matched: nothing automatic to judge | verified M1, 12 cases all `unlinked` | Unmeasured (n = 0) |
| FALSE_SAFE | 0 | 0 in 18 auto-verified documents | verified M1 | Close |
| "Matched with nothing compared" | 0 | guard tests pass; 1 live occurrence on 4 Nov, fixed in b19 | verified M3; documented | Met (synthetic) |
| Case status equals truth, end to end | 100% | 8 of 10 scored cases | verified M1 | Far |
| Synthetic scenarios | all pass | 1847 passed incl. 22 hard-zero guards | verified M3, M4 | Met |
| Engine fed ground-truth inputs | 100% | UNKNOWN: the bench has no such mode | — | Unmeasured |
| Correct documents wrongly sent to review | low | UNKNOWN on truth; on live 16 of 17 go to a person | verified M5 (no truth) | Unmeasured |

### G4 Mapping — 0 of 7 criteria met

| Criterion | Target | Current | Label, n | Status |
|---|---|---|---|---|
| Wrong vendor created automatically | 0 | **3 of 12** (`name_mismatch`: created from a GSTIN with a name under 0.80 similarity to the truth name) | verified M1 | **Far — hard zero broken** |
| Wrong vendor merges | 0 | 0 | verified M1, 34 system documents | Close |
| False automatic links | 0 | 0, but 0 links were automatic on the bench | verified M1 | Unmeasured (n = 0) |
| Expected invoice links found | ≥ 95% | 4 of 10 (all suggested, 0 automatic), 6 missed, 0 false suggestions | verified M1 | Far |
| GRN→PO links on live | automatic | 568 automatic, 447 suggested (the 447 belong to the register files without item lines) | verified M5; correctness UNKNOWN | Unmeasured |
| Line alignment: false aligned / aligned vs unsure | 0 / high | UNKNOWN: the bench prints no alignment metric; live: 3 invoices with an unsure item match | verified M5 for the 3 | Unmeasured |
| Identity: extra documents, missed duplicates | 0 | 8 extra documents (34 vs 26), 2 duplicates missed, 0 false | verified M1 | Far |

**Furthest from target:** line-cell extraction (68.1% against 95%) and invoice links found (4 of 10 against 95%). **Most urgent:** the vendor hard zero (3 wrong of 12). The decision log records "GATE: PASS, all four hard metrics 0" for an earlier bench (documented, `decision-log.md` near line 678); when it broke is UNKNOWN because no bench ran between D112 and today.

---

## B. Error cascade

### Truth set, rules path (verified M2; PDF documents, counts with copies)

Stage = first place the value was lost: A = not in the OCR text; B = in the text but the rules or table reader missed it; C = party role; D = other page; E = normalisation.

| Stage | Header misses | Line-cell misses | Examples (masked) | Share of all misses |
|---|---|---|---|---|
| B rules / table reader | 57 | 194 | `line.qty:row_missing` 40, `line.amount:row_missing` 38, `line.rate:row_missing` 31, `vendor_name:missing` 12, `grand_total:missing` 8 | 251 of 297 = 84.5% |
| A OCR text | 9 | 28 | `line.rate:row_missing` 13 absent, `vendor_gstin:missing` 2 | 37 of 297 = 12.5% |
| E normalisation | 5 | 4 | `doc_no:wrong` 4 (one letter too many), `line.hsn:wrong` 4 | 9 of 297 = 3.0% |
| C party role, D page split | 0 | 0 | — | 0 |

- Header misses by group: totals and tax 31 of 122; vendor name and GSTIN 24 of 98; document number 8 of 39; PO/GRN references 7 of 15; date 1 of 39.
- Line misses are mostly whole rows not read (`row_missing`), not wrong cells.
- Later stages on the truth set: links 6 of 10 expected missed; all 12 cases end `unlinked`, so line alignment, ledger and engine are **not exercised** on the rules path. Their share of the gap is UNKNOWN.
- Vendors: 3 wrong creations (see G4).

**Reading:** on the bench the OCR text is mostly right (stage A 12.5%); the loss is in turning that text into fields and table rows (stage B 84.5%).

### Live, 17 AI-read scanned invoices (verified M5, M6; no truth)

First blocker per invoice with the verify-by-match rule switched on in a read-only copy:

| First blocker | Invoices |
|---|---|
| None: would pass with no person | 1 |
| No PO found for the invoice | 4 |
| Linked to a PO that has no item lines (register export) | 2 |
| Reading doubt: readers disagree, or one reader only (some also lack a PO line) | 10 |

- Accepting every suggested link without a click still gives 1 of 17.
- Disagreed numbers checked against the invoice's own sums: AI value fits 9 of 10, OCR value 0 of 10 (7 of the 9 with all other operands read the same by both readers).
- Stored third readings (crop OCR) on 15 disagreed values: match the AI 3, OCR 2, neither 10.
- Invoice-number (3) and PO-number (2) disagreements: cause UNKNOWN.
- Owner's cross-check of 6 invoices with ChatGPT (documented by the owner today; I verified only that the 3 named POs exist in the app with lines under the same supplier): 2 handwritten PO numbers misread by one or two characters, 1 printed PO number not picked up, 1 PO from a month not uploaded, 1 supplier without a PO, 1 invoice without a PO number.

---

## C. Can we prove 100%?

Method: exact one-sided 95% binomial upper bound (for 0 errors in n this is 1 − 0.05^(1/n), about 3/n).

| Headline | n (automatic decisions) | Errors | 95% upper bound | Label |
|---|---|---|---|---|
| False-safe documents | 18 auto-verified documents | 0 | 15.3% | verified M1 |
| False Matched | 0 Matched cases | 0 | no bound (n = 0) | verified M1 |
| False automatic links (invoice) | 0 automatic links | 0 | no bound (n = 0) | verified M1 |
| Wrong vendor created | 12 created | 3 | 52.7% | verified M1 |
| Wrong vendor merges | 34 system documents | 0 | 8.4% | verified M1 |
| Live: wrong pass under the rule | 1 proved invoice (17 judged) | 0 | no useful bound | verified M5, no truth |

- To support **99%** on any one automatic decision type: 0 errors in at least **299** independent automatic decisions of that type. For **99.9%**: at least **2,995**. With one error the numbers rise to about 473 and 4,742.
- These must be **unique documents with truth labels that took the automatic path**. Today the truth set has 26 unique documents and almost none of them takes an automatic path, so more documents only help after coverage rises.
- What to label first (follows `accuracy-plan.md` §5.1): Tier H, 80 header-only invoices (digital 10, clean scans 15, tilted or rotated 10, handwritten marks 10, dense tables 10, three or more pages 10, marketplace 5, phone or low-DPI 5, no GSTIN 3); Tier S, 8–10 complete PO + GRN + invoice sets. That supports 95% per field, not 99%.
- Proposed split: by **document identity and by vendor**. Keep the present 26 documents and the 17 live invoices as the dev set (fixes were tuned on them). Every new document is assigned to held-out before any run; at least one third of held-out invoices from vendors not in the dev set. Held-out is scored only at gates and each look is logged.

---

## D. Policy caps on automation

| Cap | Forces | Evidence that would justify relaxing it | Risk |
|---|---|---|---|
| Verify-by-match rule OFF (D-013) | every AI-read invoice to a person | held-out labelled invoices where every proved invoice is right; today 1 proved, unchecked | a wrong Matched pays a wrong invoice |
| MG-4: AI values capped at 0.69, document always needs a person | approval point 6 | same as above; it is the cap the rule lifts | same |
| D-005: handwritten values count only after a click | one link click on every invoice whose PO number is handwritten (17 of 17 on live) | measured accuracy of handwritten PO reading against truth, plus the full proof (same supplier, every line ordered, received and priced); today 2 known misreads | a misread number that happens to name another PO of the same supplier |
| Unverified-AI link gate (links touching an unverified AI value stay suggested) | approval point 10 | covered by the proof rule for printed numbers both readers read | false automatic link |
| Content-only links never automatic | approval point 10 | none proposed; hard-zero tests forbid it | false automatic link |
| D-011: no silent fallback when AI reading fails | approval point 7 | a KI-006 fix makes the question smaller | a silent rules reading of a dense page with missing lines |
| RULE-DESC: descriptions never auto-accepted | item match stays unsure more often | a measured description fix on held-out data (documented: 40 wrong of 108) | wrong item matched |
| O-2 / D42 gates (two readers, validators, crop, held-out gate, shadow period) | approval point 5, 6 | Tier H data; note the stored crop reading matched neither reader in 10 of 15 live cases, so D42 rule 3 blocks often | auto-accepted wrong value |
| MG-7: a person's correction is never replaced | none (protects work) | not a candidate | — |
| Mid-band vendor names stay suggestions | approval point 9 (223 pending on live) | bench vendor numbers at 0 wrong first; today 3 wrong | wrong vendor merged |

The final call on each is the owner's.

---

## E. Next steps, ranked

| # | What | Criterion moved | Why | Expected change | Hard zeros | Effort | Needs from owner |
|---|---|---|---|---|---|---|---|
| 1 | Find and fix why 3 vendors are created with a mismatching name | G4 wrong vendor created | M1 `WRONG_VENDORS_CREATED=3`; `scripts/accuracy_bench.py` vendor check, `mapping/vendor.py:resolve_vendors` | 3 → 0 on the bench | restores one | S–M | nothing |
| 2 | Add the bench to the routine for every extraction or mapping change, and freeze today's report as the baseline | all | no bench ran between D112 and today; a hard zero broke unseen | none directly | protects all | S | nothing |
| 3 | Table rows not read (`row_missing`) on scans and digital bundle pages | G1 lines | M2: 159 of 226 line misses are whole rows at stage B; `extraction/table.py` | unknown; ceiling is 159 cells | none if rows stay unverified until sums close | L | nothing |
| 4 | Score the stored AI readings on the truth set with today's code (0 calls) | G1 AI accuracy | AI accuracy is stale since D98 | measurement only | none | S | the allow-list setting for the command in G1 |
| 5 | Totals and vendor name missed although present in the OCR text | G1 headers, G2 touches | M2: totals and tax 29, vendor 20 at stage B; KI-015 | unknown; ceiling 49 header fields of 71 missed | none | M | nothing |
| 6 | Printed PO number present on the page but not picked up; nearest same-supplier PO offered as a suggestion for a misread handwritten number | G4 links found | M1: 6 of 10 links missed; live: 3 of 6 checked invoices | unknown; suggestions only, a click stays | none (suggestions) | M | nothing |
| 7 | Deploy the arithmetic rule with the proof rule still OFF, then keep measuring silently | G2 | M6: 9 of 10; commit `bdbdfe5` | 0 new passes today, 2 invoices one gap away | none while OFF | S | the word to deploy |
| 8 | Build Tier H and Tier S truth (held-out) | proof of every goal | section C | enables 95% claims | none | L (owner's labelling time) | documents and labels |

Each step is generic (no vendor, GSTIN or layout keys). Each is checked on held-out documents by scoring the frozen held-out split once at the gate, never during tuning.

Dead ends not to repeat: prompt variants v5–v7; bigger output caps; cropped re-reads as a tie-break (today's 15 stored crop readings confirm it: 10 match neither reader).

---

## F. Decisions owed by the owner

1. **AI switch for scanned documents.** Live setting today: scanned invoices are read by AI (verified M5). Recommendation: keep it on; the AI is the better reader on numbers (9 of 10). Yes: nothing changes. No: scans return to rules + OCR at 79% headers.
2. **KI-006 route.** Recommendation: option 1 (log field-name counts) and then compact JSON, both cheap; defer the split-call design. Yes: dense pages may start to read. No: they keep failing and stay on rules.
3. **Does a `matched` case need a person's Approve?** Verified on live: 4 matched cases show effective status `matched` with no human touch, so the status itself needs no approval. Whether payment release needs one is UNKNOWN (not read). Recommendation: no Approve for `matched`.
4. **2-way invoice ↔ GRN match.** Recommendation: defer until links found rise; it widens what can match and needs its own hard-zero tests.
5. **Hindi OCR.** Whether samples contain Hindi is UNKNOWN. Recommendation: no change until one document shows the need.
6. **Pages 21+.** Recommendation: an explicit warning (plan default FP DP-6). Behaviour today is not verified.
7. **New — vendor hard zero.** The bench gate fails today. Recommendation: treat as the first fix (step 1) before any further automation work.
8. **New — D-005 against goal 2.** Every live AI-read invoice has a handwritten PO note, so the handwritten click caps "no human" at one click per invoice. Recommendation: keep D-005 until handwritten reading is measured against truth; two misreads are already known.
9. **New — Sep/Oct PO and GRN files** are register exports without item lines (902 documents with 0 lines on live). Recommendation: replace them with full-voucher exports; nothing in the code can recover the lines.

Everything that depends on these is marked above; the audit did not wait for the answers.
