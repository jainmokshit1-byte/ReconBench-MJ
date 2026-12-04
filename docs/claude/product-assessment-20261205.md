# Product assessment: generalization and SaaS readiness (5 Dec 2026)

How this was done: read-only. Code, tests, bench, decision log and git history were inspected, and two read-only replays ran on the live data (throwaway container, working tree mounted `:ro`, `default_transaction_read_only=on`). 0 AI calls. No code, data, link, config or deploy changes. Documents are named only by short id. Labels: **verified** (path or command given), **hypothesis**, **unknown**.

## 0. Bottom line

- The **safety design generalizes**: hard-zero guards, proof-by-match, and "when unsure, send to review". A new company's invoice that the system does not understand should land in review, not in Matched. (Verified for this data set: bench hard zeros 0; `tests/scenarios/test_hard_zero_guards.py`. Not proved on unseen data.)
- The **Matched gains of the last two weeks mostly do not generalize**. 13 of today's 14 Matched depend on two workspace switches. Those switches serve this buyer's practice of writing its own PO and GRN numbers by hand on supplier invoices, in its own numbering scheme. (Verified, replay below.)
- **Every rule since D-019 was designed by looking at a failing live invoice, then measured on the same invoices.** There is no held-out set. The planned one (accuracy-plan §5.1, Tier H 80 invoices, Tier S ≥ 4 held-out sets) was never built. "1 → 14 Matched" is training-set performance. It says nothing about a new company's invoices. (Verified: `scripts/accuracy_bench.py` has no split; truth `7486a670b083` = DEV-CORE only.)
- **Recommendation:** stop invoice-by-invoice rule work. Build the unseen benchmark first. Then fund only levers that move unseen-data numbers.

## 1. Key measurement: where today's 14 Matched come from

Replay on run `01a241a3` (27 invoices). The documents and their stored readings are as they are now; only the link and engine policies change. **Verified**, script `policy_whatif.py` (session scratchpad).

| Variant | Matched | Needs review | Unlinked |
|---|---|---|---|
| A. Live config (control, = live run) | 14 | 6 | 7 |
| B. Handwritten link rules off (`handwritten_cross_auto`, `handwritten_content_auto`) | **1** | 19 | 7 |
| C. B + `ai_proof_without_ocr` off | 1 | 19 | 7 |
| D. New-workspace defaults (only `proof_by_match` on) | **1** | 19 | 7 |
| E. All proof policies off | 0 | 20 | 7 |
| F. Handwritten on, `ai_proof_without_ocr` off | 7 | 13 | 7 |
| G. Handwritten on, `descriptive_ai_values` off | 14 | 6 | 7 |

Readings:
- A new company on default settings, with these 27 invoices, would get **1 Matched**, not 14.
- The handwritten rules made 16 header links automatic. Without them, 13 invoices lose their link proof.
- The replay keeps every extraction-time effect: AI reading, D-016 auto-verification, the D-019 arithmetic switch and remerges. Those cannot be switched off without re-reading, so B–E are **upper bounds** for a default workspace.

### 1a. Effect of the AI-proof switches alone

- `ai_proof_without_ocr` (D-024 A) is worth 7 Matched, but only on top of the handwritten links (F: 14 → 7). Alone it adds nothing (B = C). It is generic in design: PO, GRN and arithmetic prove AI values. Whether it is safe on unseen data is **unmeasured**.
- `descriptive_ai_values` (D-023) changes nothing on this set (G = A).
- Summary: of the 14 Matched,
  - 1 needs no special switch;
  - 6 need the handwritten links;
  - 7 need the handwritten links **and** the AI-proof switch.

## 2. Classification of recent changes

"Generic" = any buyer, any supplier, any ERP. "Buyer/ERP-specific" = encodes this buyer's numbering, habits or ERP. "Document-specific" = found on, and so far only shown on, one or two invoices.

| Change | Class | Why |
|---|---|---|
| Proof-by-match framework (D-013/D-015): PO + GRN + arithmetic prove a reading | **Generic** | The core idea of three-way matching. Works for any company with POs and GRNs in the system. |
| D-019 totals settled by tax math; D-022 line matched by its numbers, junk AI lines dropped | **Generic** | Arithmetic holds for every GST invoice. |
| D-020 tax type from the configured buyer state; e-way pages kept out of totals | **Generic** (config-driven) | Buyer state is per-workspace config; e-way bills are national. |
| D-016 "two readers agree = verified"; D-017 fall back to rules | Generic, **but weak** | Agreement is not truth: you asked us not to assume it. Two readers can share one error (same blurred digit). Needs an error-rate measurement on unseen data. |
| GRN→PO proof (aaa6617); D-025(2) PO line without unit; D-025(3) serial numbers ignored when pairing | **Generic** | Ordinary three-way and data-hygiene rules. |
| D-026 amount-only (lump-sum) line proof | Generic **in concept** | Service invoices billed as one amount are common. Shown on 1 invoice only. |
| KI-025 discount percent; c594fa6 fill empty OCR cells from AI | Generic | Common layouts. |
| D-021 three-way handwritten link; D-024 B3h handwritten content link; D-025(1)(4)(5); D-026 short-number retyping | **Buyer-specific** | They depend on the buyer's staff writing PO/GRN numbers by hand on invoices, in the pattern `PO/yy-yy/MM-NNN` and `GRN/<code>/yy-yy/MM-NNN`, hardcoded in `reconbench_core/extraction/handwritten_refs.py:158-163`. A service-PO series name is hardcoded at line 159. The `MM-NNN` short form is hardcoded in `links.py:1403` (`_SHORT_ONLY`) and `handwritten_refs.py:33`. A company with SAP-style 10-digit POs, or that writes nothing on invoices, gets none of this. |
| D-014 Tally order/receipt form rows, debit amounts, Tally labels ("Voucher No.", "Reference No. & Date") | **ERP-specific** | Tally is common for Indian SMEs, which is a real advantage. But it is one ERP among several (Busy, Marg, Zoho Books, SAP B1, Excel). |
| Marketplace order-number regex (`extract.py:239`) | Format library | Fine as a known-format list, but it belongs in data/config, not in core regex. |
| 25bd20b (OCR discount that is really the AI rate) | **Document-specific** | Built for one invoice. No second example. |
| D-025(4) "/" read as "1" in a PO number | Document-specific, generic idea | The look-alike idea is general. The rule is tied to slash-separated numbers. |

Count, by commits since 20 Nov (36): about a third are generic engine improvements, about a third buyer/ERP-specific, and the rest one-invoice fixes or docs. (Hypothesis: classification by reading the decision log, not measured.)

## 3. Overfitting: the honest answer

Yes, there is real overfitting. It is mostly in **linking**, not in the safety checks.

1. **Same data for design and scoring.** The 27 live invoices drove every rule since D-019, and each rule was accepted when a replay on those 27 improved. The bench (51 docs) is the same buyer's documents, used during development. The OCR lab (27 scans) is the same buyer again. No number in PROJECT_STATUS measures an unseen document.
2. **The numbering scheme is in core code.** `handwritten_refs.py` recognises only this buyer's PO/GRN patterns, plus a fiscal-year and month window check. It is a pure library meant to be company-neutral (CLAUDE.md), yet it holds one company's conventions.
3. **Narrowness hides overfitting, it does not remove it.** Each rule is narrow and guarded, so false Matched stays at 0. But narrow rules found on one invoice rarely fire on the next company's invoices. Their value for unseen data is close to zero until shown otherwise.
4. **Rule count is growing faster than evidence.** `links.py` is 4,495 lines and `recon/engine.py` is 3,667, with many single-case branches. Every branch is a future interaction risk and a maintenance cost. (Verified: `wc -l`.)
5. **Hard zero is measured on 1 buyer and about 50 documents.** "0 false Matched" on 27 cases gives a 95% upper bound of about 11% for the false-Matched rate. That is not a SaaS-grade claim. (Rule of three: 3/27.)

What is **not** overfitted: the arithmetic checks, the three-way proof logic, the review fallback, the audit trail, versioned rules (`ENGINE_VERSION`, rules hash), and per-workspace policies with safe defaults.

## 4. How the system behaves with a new company's formats

Based on the code paths (hypothesis where noted):

- **Field identification.**
  - Digital PDFs use generic GST label vocabularies plus layout rules. Expect decent header fields. Line tables are fragile on new layouts: bench lines are 110/141 in-sample, and unseen layouts will be lower (hypothesis).
  - Scans use OCR plus an optional AI reading. The AI generalizes better than the rules, but most AI values still need a second reader or proof.
- **Validation.** GSTIN checksum, line and header arithmetic, tax-rate set, date order, duplicate checks. All generic. (Verified: `verify.py`, engine checks.)
- **Uncertainty.** Values carry origin and verification. AI-only values are not trusted unless proved. Confidence gate at 0.70. Generic.
- **False-match prevention.**
  - Links need printed PO numbers that equal a pool PO, or the guarded handwritten rules (off by default).
  - Lines must align, quantity × PO rate must equal the amount, and totals must close.
  - This holds for any company. (Verified: default config replay gives 1 Matched, 0 wrong.)
- **Likely result for a new company (hypothesis):** few false Matched, but also **few Matched**. Most invoices will land in review, for four reasons:
  1. Printed PO numbers that the rules may not pick up on new layouts.
  2. Line tables read imperfectly.
  3. AI values with no second reader.
  4. Vendor creation is name-pending by design.

  Safe, but the product promise of "no manual checks" will not hold.
- **ERP side.** PO/GRN import is Tally XML, CSV, or scanned forms. A company on another ERP needs a mapping or connector. (Verified: parsers in `reconbench_core/parsers/`.)

## 5. Do new rules reach future uploads?

Verified by tracing the code path:

| Rule layer | New uploads | Existing documents |
|---|---|---|
| Extraction and merge (vision validation, `merge_readings`, second reading) | Yes, on each new reading (`ai/consensus.py:_process` lines 463-492; rules path in `ingestion.py`) | No. They keep their stored version until re-read (AI call) or remerged from the stored answer (`scripts/remerge_stored_ai.py`, a manual operator script). |
| Linking (`links.py:resolve_links`) | Yes. Every upload triggers a whole-workspace relink (`jobs.py:279-280`, KI-018). | Yes, at the next relink. |
| Engine (`recon/engine.py`) | Yes, at each Reconciliation run | Yes, at the next run |
| Policies (`handwritten_*`, `ai_proof_without_ocr`, `descriptive_ai_values`, `vision_arithmetic_proof`) | Only where the workspace config switches them on. New workspaces default to off; only `proof_by_match` defaults on (`reconbench_app/configuration.py:138-154`). | Same |

Caveats:
- Several live gains came from **remerging stored AI answers** (inv6, inv13, inv23) and from backfill scripts (D-016). Those are one-off operations on existing data, not product behaviour. A new upload gets the same result only if the new code path produces it on a fresh reading. That is likely for merge rules (same function), but it was **not tested end to end on a fresh upload** of a new document. (Unknown.)
- The cost of a whole-workspace relink grows with the pool (KI-018: about 88 s per file at about 1,000 documents). At SaaS scale this is a scalability problem, not just slowness.

## 6. Production readiness: what is missing

Already in place (verified): session auth with CSRF, roles and login rate limiting (`api/auth.py`); `workspace_id` on queries and object keys (`ingestion.py:684`); versioned config with If-Match; append-only audit and decision rows; a hard-zero bench gate; migrations with a safety check; provider isolation tests; secrets as `SecretStr`.

Gaps, most important first:

1. **No unseen-data evaluation.** This is the biggest gap. See §7.
2. **Company conventions live in code.**
   - PO/GRN numbering, service-PO series and short forms should be per-workspace config: patterns learned or entered from the company's own PO/GRN pool.
   - Tally labels and marketplace formats belong in a format registry.
   - Core should hold only the mechanism.
3. **Tenant isolation is application-only.**
   - No PostgreSQL row-level security (0 policies in `backend/migrations`). One missed `workspace_id` filter leaks data between companies.
   - Cross-workspace tests exist only at the DB layer (`tests/integration/test_phase2_database.py`), not per API route.
   - Needs RLS (or a schema per tenant), plus a test that calls every route with another workspace's ids.
4. **Onboarding a new company** has no defined path. Missing pieces:
   - initial PO/GRN import from different ERPs;
   - buyer entities and states;
   - numbering patterns;
   - vendor master import;
   - a policy profile chosen with evidence, not copied from this workspace.
5. **Scalability.**
   - Whole-workspace relink per upload (KI-018).
   - A single AI worker, with budgets set by hand.
   - Lists probably not paged everywhere (unknown).
   - Needs incremental linking (only the new document and its candidates).
6. **Per-tenant quality monitoring.** Needs production metrics per workspace and per supplier:
   - auto-match rate;
   - person corrections after Matched (the real false-match signal);
   - review reasons;
   - drift alerts.

   Today these numbers are made by hand in replays.
7. **Human feedback loop.** Corrections are stored, but they do not become labelled data for the benchmark or per-vendor templates. That is the cheapest source of unseen truth.
8. **AI dependency.**
   - One company vLLM model.
   - Deterministic answers, so a re-read does not help.
   - Handwriting at 0/19 on handwritten PO numbers (20 Nov check).
   - For SaaS: provider abstraction exists (Gemini, vLLM), but per-tenant provider keys, data residency and consent need a decision.
9. **Operations.**
   - Not pushed to origin.
   - Many uncommitted local changes over time.
   - Deploys done by hand on one PC (compose project `reconbench`).
   - Rollback by image tag.
   - Needs CI deploys, backups and restore tests, and environment separation (beta vs live on the same host).
10. **Security hardening** (not checked in depth): MFA, SSO, password policy, audit-log export, data retention, encryption at rest for the object store, PII handling of invoice data.

## 7. A proper unseen-document benchmark

Design (extends accuracy-plan §5.1, which already describes most of this; it was never built):

1. **Split by company and supplier, not by file.**
   - Dev set = this buyer's current documents.
   - Held-out A = new documents from this buyer's existing suppliers (new months).
   - Held-out B = this buyer, suppliers never seen.
   - Held-out C = at least 2 other companies (other ERPs, other numbering, other habits). C is the SaaS question.
2. **Size.**
   - At least 80 invoices per held-out tier for per-field claims (0 errors in 80 gives a 95% lower bound of about 96%).
   - For the false-Matched claim: at least 300 matchable invoices with 0 false Matched (95% upper bound of about 1%).
   - Start with C ≥ 40 invoices with complete PO/GRN sets, and grow it.
3. **Labelling.**
   - Blind labels (labeller does not see system output).
   - Header fields, lines, the correct PO/GRN link, and the expected status (Matched / genuine difference + reason).
   - Two labellers on 20% for label quality.
4. **Freeze and access rule.**
   - Held-out files are scored only at gates.
   - Every look is logged.
   - Any item that influenced a rule is retired to dev.
   - Rules are tuned on dev only.
5. **Metrics, reported per tier.** All must be 0 to pass the gate:
   - false Matched;
   - false auto-links;
   - auto-accepted wrong values.

   Then:
   - auto-Matched rate among invoices that should match;
   - review rate;
   - correct-reason rate for genuine differences;
   - person touches per invoice;
   - field accuracy for scanned and digital.
6. **Run fresh, not replayed.**
   - Upload into a new, empty workspace with default config.
   - Then one run with the policy profile under test.
   - This measures what a new customer gets, including onboarding.
7. **Shadow mode in production.**
   - For each new customer, run 2–4 weeks in suggest-only mode.
   - Compare against what people decide.
   - Switch on auto-Matched per supplier only when that supplier's shadow record shows 0 false Matched over enough invoices.

## 8. Practical plan (in order)

1. **Freeze new case-specific rules.** Every new rule must name at least 2 independent documents (ideally 2 suppliers) that it fixes, and must be tested on held-out data before it is turned on.
2. **Build held-out A, B and C** (§7). C needs documents from at least one other company. The owner must source them; anonymised test data from a partner company is enough.
3. **Measure the current system on them**, default config and live config, before any more fixes. This is the real baseline.
4. **Move company conventions out of core:**
   - numbering patterns learned from the workspace's own PO/GRN pool (the format of existing document numbers is known data);
   - Tally/marketplace labels to a format registry;
   - keep `handwritten_refs.py` as a mechanism with patterns as input.

   Rules-hash and engine-version bump.
5. **Fund generic levers by unseen-data impact.** Candidates from the root-cause work that are generic:
   - (a) a failing check drops only what failed, not all AI lines (cross-cutting cause 1);
   - (b) ₹-glyph OCR repair proved by arithmetic;
   - (c) zero-value discounted lines;
   - (d) duplicate PO/GRN copies to duplicate hold;
   - (e) evidence already stored (e-way page) used as a second reader.
6. **Tenant hardening:** RLS, cross-tenant route tests, incremental linking (KI-018), and per-workspace quality metrics from person corrections.
7. **Onboarding kit:** ERP import mappings, numbering capture, vendor master import, default policy profile, shadow period.

## 9. What this means for the pending root-cause plan (steps 1–8)

| Step | Verdict |
|---|---|
| 1 Line checks mark only what failed | **Keep, generic.** It fixes a structural loss that affects any scanned invoice. Do it first, and measure on held-out data when it exists. |
| 2 OCR-only header tax that breaks arithmetic, taken from line sums | Generic, but guard it carefully. Keep. |
| 3 AI `po_ref` under a non-PO label | Generic idea (label semantics). Keep, but test on other layouts. |
| 4 Handwritten ref repair by pool | **Buyer-specific.** Defer until numbering is per-workspace config. Otherwise it adds more of this buyer's conventions to core. |
| 5 Stored evidence (e-way page, serial rows) | Generic idea. Keep the e-way second reader; check the serial-row join on more layouts. |
| 6 Duplicate PO/GRN copies to duplicate hold | **Generic and needed for SaaS** (scan + ERP copy is common). Keep. |
| 7 Owner policy decisions | Product policy, so make each a per-workspace setting with a safe default. |
| 8 ₹-glyph repair etc. | Generic for marketplace invoices. Keep, behind an arithmetic proof. |

Expected effect on today's 27 invoices stays as in the root-cause report. The real test is held-out B/C.
