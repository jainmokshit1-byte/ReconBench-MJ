# Handoff: Reconciliation analysis of the 1–2 Nov live test (10 invoices)

For: the implementing agent (Antigravity). Written by Claude, 2 Nov 2026. Claude reviews the report and does the value-level comparison against the truth (which stays local in `work/`, never read by the agent).
Rules: `CLAUDE.md`. **Read-only** on live (`PGOPTIONS="-c default_transaction_read_only=on"`). No code change, no commit, no deploy, no AI calls. Do not read `work/`, `.env`, `deploy/secrets/`.
**Data rule for this task:** the report and anything you print must contain **no real values**: no supplier/vendor names, no GSTINs, no amounts, no invoice/PO/GRN numbers. Refer to invoices only by the short id below, and to amounts only as pass/fail, sign (+/−) and size band (≤ ₹1, ≤ ₹100, ≤ ₹1,000, > ₹1,000). Use `--mask` when you use the trace tool.

## Step 0 — the owner runs reconciliation (not the agent)
The owner opens Reconciliation and clicks **Run reconciliation** (or Run / Re-run) once. Wait for the run to finish (`recon_run.status = 'succeeded'`). The agent never starts a run.

## Invoice short ids (map by `source_file.display_name`, which you may use internally but must not print)
| id | display_name |
|---|---|
| inv01 | Other Than Tally Format- Multy Pages.pdf |
| inv02 | Other Than Tally Format- Multy Pages_2.pdf |
| inv03 | Other Than Tally Format- Multy Pages_3.pdf |
| inv04 | Other Than Tally Format- Multy entry Multy Pages_3.pdf |
| inv05 | Other Than Tally Format- Single Entry.pdf |
| inv06 | Tally Format Multy Entry Entry.pdf |
| inv07 | benchmark amazon invoice.pdf |
| inv08 | benchmark computer solutions invoice.pdf |
| inv09 | om shakti invoice.pdf |
| inv10 | vijayshreee invoice.pdf |

## What to collect (read-only), per invoice, from the latest succeeded run
1. Was the invoice in the run (yes/no)? If no, why (e.g. `reading_state` not ready — inv02 is "Reading failed" and should be skipped).
2. Case status (`effective_status` from `case_current` / `recon_case`) and the reason codes (`case_reason` / `verification_reasons` — find the right tables with `\d`).
3. Each check in the case (`recon_case.checks` JSON, or the case-detail API shape `GET /api/v1/cases/{id}` — read the DB, don't call the API with writes): check id, outcome, reason code, and for amounts only the sign and size band of `actual − expected`.
4. Links used: for invoice→PO and invoice→GRN, state (auto / suggested / confirmed) and level (header/line), and whether each invoice line found a PO line (count matched / unmatched lines).
5. Whether any AI-read value is still unverified (`AI_VALUE_UNVERIFIED`), and whether `LINK_INFERRED` appears.
6. Hard zeros for the run: number of `matched` / `matched_flags` cases among these 10; number of auto links from these invoices; new `ai_request` rows since the run started (must be 0).

## Report back (for Claude)
1. Run id (first 8 chars), start/finish time UTC, total cases, status counts.
2. A table: inv01…inv10 × in-run, status, reason codes, failed checks (id + sign/band), PO link state, GRN link state, lines matched/total, AI_VALUE_UNVERIFIED (y/n), LINK_INFERRED (y/n).
3. Hard-zero line (matched count, auto links, new ai_request).
4. For each failed check: your one-line plain explanation of what the check compares (from `reconbench_core/recon/engine.py`, cite the function), without values.
5. Anything that looked wrong or surprising, with the query you used.
6. Confirm: no writes, no run started by you, nothing printed with real values.
