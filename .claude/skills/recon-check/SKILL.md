---
name: recon-check
description: Run ReconBench's pre-merge checks on a backend change - ruff, mypy --strict, import contracts, core purity, rules hash, engine-version bump, and focused pytest for the touched area. Use after editing backend/ or scripts/ Python, or when asked to "check", "verify" or "run the checks" on a change.
---

# recon-check

Run from the repo root on Windows; use the venv executables directly (`uv run` may sync the environment).

## 1. Scope
- `git status --short` and `git diff --stat` to list the changed Python files.
- If nothing under `backend/` or `scripts/` changed, say so and stop.

## 2. Static checks (always, in this order; stop and report on the first failure)
1. `backend/.venv/Scripts/ruff.exe check backend/reconbench_core backend/reconbench_app backend/tests scripts`
2. `cd backend && .venv/Scripts/mypy.exe --strict` (source of truth for type errors; LSP diagnostics are hints)
3. `cd backend && .venv/Scripts/lint-imports.exe` (core layer and purity contracts)
4. `backend/.venv/Scripts/python.exe scripts/check_core_purity.py`
5. `backend/.venv/Scripts/python.exe scripts/check_rules_hash.py`
6. If any rule path changed (`backend/reconbench_core/{align,mapping,normalize,recon,schema}`, `backend/reconbench_app/db/seed_data.py`): confirm `ENGINE_VERSION` in `backend/reconbench_core/version.py` was raised; `scripts/check_engine_version.py --base-ref <base>` checks this against git.

## 3. Focused tests (default)
- Map each changed module to its tests (Grep `backend/tests` for the module name; e.g. `recon/engine.py` → `tests/unit/test_phase4_reconciliation.py`, `tests/scenarios/test_hard_zero_guards.py`).
- Run only those: `backend/.venv/Scripts/pytest.exe <test files> -q`.
- Always include `backend/tests/scenarios/test_hard_zero_guards.py` when core rules, mapping or extraction changed.

## 3b. Accuracy bench (when the change can touch extraction, mapping, linking or reconciliation)
- Run it when anything changed under `backend/reconbench_core/{extraction,parsers,mapping,align,recon,normalize,schema}`, `backend/reconbench_app/extraction/`, the app modules the bench imports (`db/seed_data.py`, `document_identity.py`, `ingestion.py`, `mapping_service.py`, `pdf_sandbox.py`, `reconciliation_service.py`, `vendor_resolution.py`), or `scripts/accuracy_*.py`.
- Command: `make accuracy-bench BENCH_ARGS="--out /app/work/accuracy-reports/<name>.json"` (worker image, `--network none`, rules + OCR only, 0 AI calls; about 10 minutes, run in the background). Needs Docker and the local `work/` truth set; if either is missing, say so and mark the change not verified.
- Exit code 1 or `GATE: FAIL` blocks the change.
- Compare the printed summary (counts only) with `docs/claude/bench-baseline.md`, using its "How to compare" rule. Do not open the report or anything else under `work/`; the per-field check in that rule is the owner's.
- When numbers move for an explained reason, update `docs/claude/bench-baseline.md` in the same change.

## 4. Full offline suite (only when the user asks for it)
- `backend/.venv/Scripts/pytest.exe backend/tests/unit backend/tests/parsers backend/tests/property backend/tests/scenarios -q` (about 5-6 minutes; run in the background).
- Integration tests need a disposable PostgreSQL (`RB_PHASE2_TEST_DATABASE_URL`) and MinIO; never point them at a live or shared database.

## 5. Not covered here
- API changes: `make openapi`, then check `git diff -- backend/openapi.json web/src/api/generated.ts docs/schemas`.
- Web lint/tests need Node. The offline bench in 3b calls no provider. Never run a provider-calling bench variant (`accuracy-bench-vision`, `accuracy-bench-vllm`, or any `--allow-provider` run) or any other provider call without the owner's go.

## Report
Pass/fail per step with the command, failing test names, and what was skipped and why. Update docs/claude/PROJECT_STATUS.md Tests only after a full-suite run.
