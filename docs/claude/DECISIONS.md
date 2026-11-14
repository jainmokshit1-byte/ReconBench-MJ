# Decisions (append-only; mark replaced entries "superseded by D-00X")
Full history with rationale: docs/decision-log.md (G-xx, Dxx) and docs/accuracy-plan.md. This file holds the few that every change must respect.

## D-001 Project memory lives in docs/claude/ — 2026-10-29
Decision: CLAUDE.md + docs/claude/{PROJECT_STATUS,DECISIONS,KNOWN_ISSUES}.md are the shared session memory; docs/decision-log.md stays the authoritative log | Reason: owner's setup instruction (chat, 2026-10-29) | Evidence: this file

## D-002 Pure core library — pre-existing
Decision: reconbench_core imports no app/DB/HTTP/LLM code, no env/clock/random, no floats | Reason: reason not documented (in files read) | Evidence: backend/pyproject.toml [tool.importlinter]; scripts/check_core_purity.py

## D-003 Engine version bump on rule changes — pre-existing
Decision: any change under rule paths needs a higher ENGINE_VERSION (backend/reconbench_core/version.py) | Reason: reason not documented (in files read) | Evidence: scripts/check_engine_version.py; .github/workflows/ci.yml

## D-004 Hard zeros gate every change — pre-existing
Decision: no false Matched, no false auto-links, no auto-accepted wrong values | Reason: stated as the accuracy contract | Evidence: README.md; docs/accuracy-plan.md §2

## D-005 Post-demo AI scope (owner, D103, 26 Oct 2026) — pre-existing
Decision: digital invoices always rules + text layer; one Settings switch for scanned invoices (default rules); AI only for scanned with switch on; handwritten values count only after a person's click; one active provider; mapping and reconciliation make 0 AI calls; no duplicate ingestion | Reason: owner decision on post-demo audit; details in docs/accuracy-plan.md §15 | Evidence: docs/accuracy-plan.md §0; commits 6a1a4a7, e1c042b

## D-006 Qwen reader = v4 full page + header band — pre-existing
Decision: full-page v4.q2 prompt and WI-BE8 cropped two-pass reading not adopted | Reason: measured worse against same-day v4 control (fields fell, accepted-wrong > 0) | Evidence: docs/accuracy-plan.md §0 (D92, D97)

## D-007 MinIO is local-only — pre-existing
Decision: archived MinIO Community image used only for local/CI | Reason: upstream repository archived | Evidence: README.md; docs/dependency-review.md; decision G-28

## D-008 recon-check project skill — 2026-10-29
Decision: .claude/skills/recon-check/SKILL.md runs static checks + focused pytest; full suite only on request; no allowed-tools | Reason: owner approval (chat) for the CI/Makefile check sequence | Evidence: .github/workflows/ci.yml; Makefile check-python

## D-009 Type-error authority — 2026-10-29
Decision: mypy --strict is the source of truth for type errors; LSP diagnostics are hints | Reason: owner instruction (chat) | Evidence: CLAUDE.md Conventions; backend/pyproject.toml [tool.mypy]

## D-010 Disabled skills, permission rules, pyright-lsp — 2026-10-29
Decision: settings applied in .claude/settings.local.json: skillOverrides "off" (migrate-to-shoehorn, scaffold-exercises, setup-ts-deep-modules, setup-pre-commit); deny reads of .env, deploy/secrets, work, golden inputs/documents; ask before destructive git, rm and Remove-Item (Bash + PowerShell); "Bash(python -)" allow removed | Reason: owner approval (chat); TS/course skills unused here | Evidence: .claude/settings.local.json
pyright-langserver 1.1.414 installed globally (`uv tool install "pyright[nodejs]"`, on PATH at ~/.local/bin); plugin pyright-lsp@claude-plugins-official 1.0.0 installed 2026-10-29 (scope local, enabled; marketplace already configured); typescript-lsp skipped | Reason: owner approval (chat) | Evidence: `pyright --version`, `claude plugin list` run 2026-10-29

## D-011 Step 6 AI reading rules (owner, chat) — 2026-10-29
Decision: switch on AI ⇒ every scanned invoice is read; provider derived from the AI values' calls; no edit while "Waiting for reading"; an unreadable or stranded scan shows "AI reading failed" and a person picks Retry or Read with rules (never silently rules); per-field export origin in step 7; no link is auto while any AI value is unverified | Reason: owner answers to the step 6 plan; R1 from the plan review | Evidence: docs/claude/plan-step6.md; docs/decision-log.md D109

## D-012 Scanned POs/GRNs read by AI under the one switch; auto-link threshold unchanged (owner, chat) — 2026-11-03
Decision: the scanned-invoice AI switch also covers scanned POs and GRNs (no new setting, no migration); a person verifies their AI values like an invoice's; no link is auto while its source, target or via document holds an unverified AI value. Auto-link at 0.75 was approved for verified data only, but not coded: printed-reference links already score 0.95–0.99 and content-only links are always suggestions (hard-zero test), so the value changes nothing; the owner can still set it in Settings | Reason: owner answers 3 Nov | Evidence: ai/vision.py READ_DOC_TYPES; ingestion.py verify_ai_values; links.py resolve_links unverified_ai; tests/scenarios/test_hard_zero_guards.py

## D-013 Verify-by-match approved; work in phases (owner, chat) — 2026-11-13
Decision: (1) a value proved by the matching checks counts as verified without a person's click; (2) a printed PO number read by AI may link automatically when the whole invoice passes every required check; (3) a handwritten PO number keeps one person's confirmation (D-005 unchanged). This reopens PD-2a/PD-2b, MG-4 and the last clause of D-011/D-012 for proved invoices only; anything short of the full proof behaves as before. Work is done in phases and stops after each for the owner's go: phase 1 = the reading stage shown on the screens (no rule change), phase 2 = the engine rule, default off, then a silent measurement before switch-on | Reason: owner: clicking and checking every field is manual work, not automation | Evidence: docs/claude/plan-status-and-approvals.md (sections 2 and 6)

## D-014 Tally order/receipt form rows; debit amounts shown positive on POs/GRNs (owner, chat) — 2026-11-15
Decision: accepted as is (step 3 of GOAL_PROGRESS_2026-11-14 §E): a rate printed with its unit ("n/Nos") is read; numbers left of the quantity+unit pair go back to the description; on POs and GRNs only, when every line amount is negative and quantity x rate equals the magnitude on at least one line with none contradicting, amounts are stored positive. Invoices are never flipped; trust still comes from solve_line. Accepted risk: a real return PO/GRN with negative amounts and matching qty x rate is shown positive (restricting it to a "/unit" rate mark stays possible) | Reason: owner "Accept, record it" after review; bench lines 96 → 106 of 141, gate PASS, hard zeros 0 | Evidence: extraction/table.py _rate_number, _description_spill_out_of_quantity; extraction/extract.py _debit_amounts; tests/unit/test_tally_order_form_rows.py; docs/claude/bench-baseline.md
