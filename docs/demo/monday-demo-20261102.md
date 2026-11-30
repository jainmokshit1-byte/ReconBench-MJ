# Monday demo script — 2 Nov 2026

For: the demo to Sir on the live app (called "beta" in D114 onwards).
Length: about 25 minutes plus questions.
This file holds no real invoice data. Where it says "a digital invoice" or "INV-…", pick a document already on the app.

**Where the facts come from.** Each feature below was checked in the code on 1 Nov 2026 (file named) and, where a decision record exists, tested on beta (D-number). Sir's original request text sits in `work/` (git-ignored, not opened). The list of his suggestions below comes from D103 (26 Oct), which records the decisions taken on his requests. **Please check this list against your own notes before Monday.**

---

## 0. Before the demo (10 minutes, the night before or Monday morning)

| Check | How | Why |
|---|---|---|
| Scanned-invoice switch is on **Read with rules** | Settings → "Scanned invoices" panel | With AI on, every scanned upload sends a request to the company AI server. Keep it on rules unless Sir asks and you have logged a budget. |
| Log in as a **manager** | Top-right user | Only managers see the switch and the provider controls. |
| Pick 6 documents in advance and write their numbers on paper | Ingestion / Mapping pages | So you don't search during the demo. |
| ① a **digital invoice** already uploaded (you will re-upload the same file) | — | Shows the duplicate guard |
| ② a **digital invoice that is linked to a PO** | Mapping | Shows links and reconciliation |
| ③ a **scanned invoice already read by AI** (one of the 10 from the 30 Oct test, D112) | Ingestion → preview | Shows AI values with no new AI call |
| ④ the **scanned invoice whose AI reading failed** (doc-4, "Reading failed") | Ingestion | Shows the safe failure path |
| ⑤ an invoice with **suggested links** still to confirm | Mapping | Shows one-click confirm, Undo, Link again |
| ⑥ a finished **reconciliation run** with a Matched or Needs review case | Reconciliation | Shows "Why this status" |
| Do **not** click **Retry** on doc-4 | — | Retry sends a new AI request and doc-4 still fails on the dense page (KI-006). |
| Export date filter | Reconciliation | D114: the default filter was Jan 2026; clear it or the export looks empty. |

---

## 1. What Sir asked for after the 22 Oct demo, and what we did

| # | Sir's suggestion (as recorded in D103) | What we built | Where in the code | Status |
|---|---|---|---|---|
| S1 | Choose how an invoice is read (rules or AI) | **One switch in Settings** for scanned invoices, default rules. Digital invoices, PO and GRN files are always read by rules. Not a per-upload choice (decision 2, PD-D1). **Tell Sir this differs from a per-upload selector, and why** (one place to control cost and data sharing; the method used is stored on every version). | `web/src/components/ScannedInvoicesSwitch.tsx`; `ai/settings_service.py`; `document_version.reading_method` | Live (D108); tested on beta (D114 S2, S11) |
| S2 | One AI provider, not two at once | One active provider for every AI call; the other gets 0 requests; no shadow, no fallback | `ai/runtime_checks.py`, `ai/settings_service.py`; tests `tests/scenarios/test_provider_isolation.py` | Built and tagged (commits 6a1a4a7, f3bfb2c, tag live-20261028-b2fix); **no D-record yet** |
| S3 | Connect the company AI server from the screen | One provider card on Home and Settings; "Connected" only after a server-side test (text + image check); address hidden from non-managers | `web/src/components/AiProviderSection.tsx`, `AiProvidersPanel.tsx`; `ai/worker/openai_compat.py` | Live (D106) |
| S4 | No AI in mapping and reconciliation | Hooks H2, H3, H4 switched off (code kept); test proves 0 AI calls | `ai/consent.py`; `tests/integration/test_pd3a_no_ai_calls.py` | Built and tagged (6a1a4a7); passed on beta (D114: 0 AI requests in S1–S11) |
| S5 | AI must never decide on its own | Every AI value has origin "AI", is unverified, confidence capped at 0.69; a case with an unchecked AI value is **Needs review** (`AI_VALUE_UNVERIFIED`); no link from such an invoice is automatic | `reconbench_core/extraction/merge.py`; `reconbench_core/mapping/links.py`; engine gate | Live (D104, D110); beta: 0 auto links, 0 Matched on unverified AI values (D112, D114) |
| S6 | A person checks AI values easily | "Values read by AI" table: AI reading beside the OCR reading, per value **Verify**, and **Verify all N that match the OCR reading** | `web/src/components/AiValuesVerify.tsx`; `ingestion.py:verify_ai_values` | Live (D104) |
| S7 | Handwritten PO/GRN numbers should help | Handwritten references become **link suggestions** only; handwritten dates/amounts become "Use as invoice date / total"; all count only after a person's click | `ingestion.py:_extract_suggestions`; `AiSuggestionsPanel.tsx` | Live (D110, D114) |
| S8 | If AI fails, don't block the run | "Waiting for reading" / "Reading failed: <reason>" with **Retry** or **Read with rules**; mapping and reconciliation skip that invoice | `reading_state.py`; `ReadingStatus.tsx` | Live (D110); seen on beta (D114 S5) |
| S9 | Don't ingest the same document twice | Same file → "Already uploaded"; same PO/GRN number → new version only if changed; same vendor + invoice no. + year → "Duplicate of INV …" with Discard / Replace | `ingestion.py`; migration 0031; `IngestionPage.tsx` | Built and tagged (7972a45); beta S4 passed (D114) |
| S10 | Reconciliation screen should compare like with like | Columns **Invoice taxable · Expected taxable · Variance**, grand total separate; case panel **Why this status** with actual, expected, difference, rule and a plain reason | `web/src/pages/ReconciliationPage.tsx`; `web/src/utils/reconChecks.ts` | Built and tagged (7972a45) |
| S11 | Link / Unlink must be clear | "Confirm link to PO … (n lines)", "Remove this link" with a timed **Undo**, then a permanent **Link again** | `web/src/pages/MappingPage.tsx`; `mapping_service.py` | Built and tagged (7972a45) |
| S12 | Links should appear fast after an upload or correction | One ledger "drain" job per event instead of about 261 jobs | `ledger_service.py`, `jobs.py` | Built and tagged (a237742); old-vs-new replay 0 differences (commit message) |
| S13 | Show how each value was read in the export | "Reading Method" column on Invoice Recon; new **Field Origin** sheet | `export_service.py` | Live (D114 S10: 6 sheets, Field Origin 80 rows) |
| S14 | Review should verify what is on screen | "Save and mark reviewed" verifies the key values shown on screen (never an AI value) | `ingestion.py:correct_invoice_document` | Live (D104) |
| Open | Lump-sum line rule (P1) | Not built; waits for Sir's decision (PD-3c) | — | Pending |

"Built and tagged" = the code is committed and a live tag exists, but the deploy has no decision-log entry (D103 jumps to D104). Say "deployed" only if you have checked it on beta yourself.

---

## 2. The demo, step by step

### Step 1 — Opening (1 min) · Home page

**Do:** open **Home**. Point at the 4-step tracker (Ingest → Map → Reconcile → Export) and the AI provider card.

**Say:** "Since the last demo we did your list: one way to choose rules or AI, one AI provider, no AI in mapping or reconciliation, a person checks every AI value, no duplicate uploads, and a clearer reconciliation screen. I'll show each one in the order an invoice moves through the app."

### Step 2 — One AI provider, connected from the screen (2 min) · Home / Settings

**Do:** show the provider card: company server, "Connected", **Test connection** (it's OK to click: it sends two small synthetic test requests, not an invoice — D105).
**Expected:** it says Connected only after the server-side test passes. A non-manager sees "Company server", not the address.

**Say:** "Only one provider is active at a time. The other gets zero requests. The card says Connected only after the server proves it can read an image and return structured answers."

### Step 3 — The scanned-invoice switch (2 min) · Settings → "Scanned invoices"

**Do:** show the panel with **Read with rules** selected. **Don't change it** unless Sir asks.
**Expected:** managers can change it; others see "Only managers can change this setting." Every change is audited.

**Say:** "Digital invoices, POs and GRNs are always read by rules from the PDF text: no AI call ever. Only scanned invoices can be read by AI, and only when this switch is on AI. We made this one setting instead of a choice on every upload, so cost and data sharing are controlled in one place. The method actually used is stored on every version and shown on the document and in the export."

### Step 4 — Upload and the duplicate guard (2 min) · Ingestion

**Do:** in the **Invoice** zone, upload document ① again (the same file).
**Expected:** "Already uploaded: <file> is the same file as <original>". No new document, no AI call.

**Say:** "The same file is never ingested twice. A PO or GRN with the same number only makes a new version if its content changed. An invoice with the same vendor, number and financial year shows 'Duplicate of INV …' and the person chooses Discard or Replace. Nothing is dropped silently."

### Step 5 — A rules-read invoice and review (3 min) · Ingestion → preview of ②

**Do:** open the preview. Point at the chip **Read by rules** (and **OCR-assisted** if it was a scan), the fields, the line items and **Field evidence** (source, confidence, "Source · page n" opens the page).
Click **Edit extracted INVOICE**, tick "I reviewed the source PDF and confirm…", and show the button **Save and mark reviewed**. (Click **Cancel editing** unless you really want a new version.)

**Say:** "Every value keeps its page, box and confidence. A correction never overwrites: it creates a new version with an audit row. 'Save and mark reviewed' marks the key values on screen as checked by a person."

### Step 6 — An AI-read scanned invoice (5 min) · Ingestion → preview of ③

**Do:**
1. Point at the chip **Read by AI · Company server** and **Needs verification**.
2. Show **Values read by AI**: AI reading, OCR reading, page, status. Values that differ show "· differs".
3. Show **Verify** on one value and **Verify all N that match the OCR reading**. (Clicking is safe: it only marks the value checked, it never changes it, and it is audited. It does change that invoice's review state.)
4. Scroll to the **AI suggestion** panel (tag "Advisory"): rows with **Suggested** and **Current** values, **Use suggested** and **Keep current**.

**Expected:** before any Verify, the invoice can't be Matched (reason `AI_VALUE_UNVERIFIED`) and none of its links is automatic.

**Say:** "When the switch is on AI, the AI reading leads and the rules (OCR) reading stays beside it as a cross-check. An AI value counts only after a person checks it. 'Verify all' only covers values where AI and OCR agree; where they differ, the person looks at the page. 'Use suggested' only copies the value into the edit form; nothing is saved until the person saves. Handwritten PO numbers appear here as suggestions, never automatically."

**Honest numbers (if Sir asks):** on 10 real scanned invoices (30 Oct, D112), the AI alone gave 72 values with 0 wrong; the final values had 101 correct / 3 wrong / 15 missing against 94 / 10 / 15 for rules. "Ten invoices is too few to decide. That's why we want a larger test, which is the second part of today."

### Step 7 — When the AI reading fails (2 min) · Ingestion → ④ (doc-4)

**Do:** show the red chip **Reading failed: …** and the two buttons **Retry** and **Read with rules**. **Don't click Retry.**

**Say:** "If the AI can't read a page, the invoice waits for a person. Nothing becomes current on its own and the reconciliation run is never blocked. This one is a very dense invoice: the AI runs out of answer space on page 1. We found the cause (it writes about 52 header fields plus a lot of formatting); the fix is in our plan. No wrong value came from it: the invoice simply stays failed until a person chooses."

### Step 8 — Mapping and links (4 min) · Mapping → vendor of ⑤

**Do:**
1. Open the vendor; on the invoice row show the PO, "n of m lines linked" and lines needing attention.
2. Click **Confirm link to PO … (n lines)**: all suggested lines confirmed in one click, audited.
3. On a line, click **Remove this link** → confirm → **Undo** appears for a few seconds. Then show that, once removed, the line says who removed it and offers **Link again**.

**Expected:** confirmed links stay confirmed after later mapping passes (D100 F7). Links appear soon after an upload or correction.

**Say:** "Links come in three states: Auto (only from checked values with high confidence), Suggested (a person decides) and Confirmed. Anything that rests on an AI value or handwriting stays a suggestion until a person checks it. Removing a link can be undone, and a removed line can be linked again."

### Step 9 — Reconciliation (3 min) · Reconciliation

**Do:** click **Run reconciliation** (or **Run / Re-run**). Show the table: **Invoice taxable · Expected taxable · Variance**, and the grand total in its own column. Open a case → **Why this status**: per check the invoice value, the expected value, the difference, the rule and a plain reason.

**Expected:** the run takes seconds (D100: 4–6 s). AI-read invoices with unchecked values show Needs review.

**Say:** "Reconciliation never uses AI. It runs when a person starts a run, after documents are read, vendors resolved and links made. Taxable is compared with expected taxable, so it's like for like. Each status explains itself."

### Step 10 — Export (1 min) · Reconciliation → Export Excel

**Do:** click **Export Excel** (clear the date filter first). Open the file: Summary, Invoice Recon (last column **Reading Method**), Line Recon, Exceptions, Vendor Summary, **Field Origin**.

**Say:** "The export shows for every invoice whether it was read by rules or AI, and for every key field where its value came from and whether a person verified it."

### Step 11 — Close and hand over to the accuracy plan (2 min)

**Say:** "What's done: everything on your list except the lump-sum line rule. What's open: the dense-page AI fix, and a proper accuracy test on more invoices before we decide whether scanned invoices should be read by AI by default. I have a short list of decisions I need from you." → go to the questions in `docs/claude/plan-accuracy-testing.md` §8.

---

## 3. If something goes wrong during the demo

| What you see | What to say / do |
|---|---|
| A link doesn't appear right after an upload | "Mapping runs in the background; it takes a few seconds." Refresh after 30–60 s. |
| Reconciliation says cases are stale | "A document changed since the last run." Click **Run / Re-run**. |
| Export button is greyed | It needs a finished run with no stale cases. |
| Sir asks to switch AI on live | Say it sends real scanned invoices to the company AI server. Only do it with his go, a request budget written down first, and switch it back afterwards (as in D112/D114). |
| Page error | The error boundary shows a message and **Reload**. |
