# Health page "degraded" — root cause (17 Nov 2026, local stack)

Read-only investigation. Nothing on the running stack was changed. Counts only.

## How "degraded" is decided (verified)
`reconbench_app/health_service.py:HealthService.get_dashboard` sets the overall status to
`degraded` when any issue has severity `warning`, or no Procrastinate worker heart-beat in
the last 60 s (`health_service.py:989`). `info` issues never change the status. The web page
(`web/src/pages/HealthPage.tsx:152`) only shows the server's `status`.

## Live response (verified: GET /api/v1/health from the web app, 05:5x UTC)
| Check | Result |
|---|---|
| Database + migrations | healthy (DB head 0038 = code head 0038) |
| Object store | healthy |
| Workers | healthy, 2 active heart-beats |
| AI providers | both `connected`; AI dashboard healthy |
| Ingestion | healthy (49 files, all parsed, 0 failed) |
| Documents reading | 0 waiting, 0 failed |
| Mapping / Reconciliation | healthy |
| **Issues** | **1 warning: "1230 background jobs failed in queue"**; 1 info: 10 documents without a vendor (does not degrade) |

So exactly **one** check makes the system degraded.

## Degraded check: "Failed background jobs detected"
- **Code path (verified):** `health_service.py:339-343` counts `procrastinate_jobs` by status
  with no time window and no workspace filter; `health_service.py:383` raises a warning when
  `failed > 0`. A single failed job, ever, keeps the page degraded until the row is deleted.
- **Observed (verified, SQL on local DB):** 1230 failed jobs, all old history:

  | Task | Failed | Last failure | Still relevant? |
  |---|---|---|---|
  | `recompute_po` | 1105 | 8–23 Oct | No: all 1105 name a PO document that no longer exists |
  | `drain_dirty_scopes` | 121 | 8–23 Oct | No: all 121 were later re-run with the same arguments and succeeded |
  | `parse_file` | 3 | 1, 2, 7 Nov | No: 2 re-run and succeeded; 1 names a file that was permanently purged (b21) |
  | `link_vendor` | 1 | 12 Nov | No: its file was permanently purged (b21) |

  0 failures since 12 Nov; 0 failures in today's end-to-end test.
- **Cause of the October failures:** hypothesis — the ledger fan-out era before
  `live-20261022-fix1` and `recompute_po` jobs for deleted POs (fixed in b21, decision-log
  "A queued recompute_po job for a deleted PO failed: it now finishes"). The worker logs of
  that time are gone (containers recreated), so the exact errors are unknown.
- **Root cause of the degraded state:** the check measures all-time history, not current health.

### First fix (rejected by the owner as a patch, undone)
A 24-hour window on the failed-jobs count only hid old rows. Replaced by the root-cause fixes
below (D-018).

## Not a degraded cause, but found on the way
- **Job 9296 (`link_vendor`) stuck in `doing` since 16 Nov 18:03 UTC (verified):** `worker_id`
  is NULL (its worker was pruned as stalled, ids 142/143 are the only rows left), 0 attempts,
  no lock. Harmless now: a later `link_vendor` for the same file succeeded and the file is
  parsed. Procrastinate 3.10 prunes dead workers but never re-queues their jobs; the app has no
  `get_stalled_jobs` / retry call (grep: none). The health check does not look at `doing` age.
  Fix: data cleanup (mark 9296 `failed`/delete it) and, code change, a periodic stalled-job
  retry plus a health warning for `doing` jobs with no live worker.
- **AI provider failure never shown (verified):** health and web compare
  `connection_state == "failed"` (`health_service.py:443`, `HealthPage.tsx:651`), but
  `ai/connection_state.py:62` only produces `not_connected | connected | error`. A broken
  provider would never raise a warning. Fix: code change, compare with `"error"`.
- **AI success count always 0 (verified):** `health_service.py:491` counts `request_state ==
  "finished"`; requests are stored as `succeeded` (`ai/ledger.py:485`; local DB: 120
  succeeded, 2 failed). Fix: code change, compare with `"succeeded"`.
- Not involved (checked): migrations, MinIO, worker heart-beats, KI-018 (slow, not failing),
  KI-019 (web container port 5173 is not part of the health response).

## Root-cause fixes (D-018, 17 Nov; NOT committed, NOT deployed)
| Problem | Root cause | Fix (code) |
|---|---|---|
| 1230 old failed jobs | finished jobs never left the job table | `reconbench_app/job_maintenance.py:remove_old_jobs`, periodic `reconbench.remove_old_jobs` (daily 03:17, Procrastinate `delete_old_jobs`, ended jobs older than 7 days incl. failed/cancelled/aborted). Health check unchanged in spirit: any kept failed job warns, text "N background job(s) failed in the last 7 days" |
| Job 9296 stuck `doing` | Procrastinate prunes a dead worker but never re-queues its job | `job_maintenance.retry_stalled_jobs`, periodic `reconbench.retry_stalled_jobs` (every 5 min): `doing` jobs whose worker is gone or silent > 60 s are re-queued while attempts remain (same limit as an infrastructure retry, 4), else marked failed. General queues only; the AI queue is never re-queued (a re-run could call a provider) |
| Provider failure never warned | `AiProviderHealth.connection_state` was a free `str` | typed as `ai/connection_state.py:State`; OpenAPI + `generated.ts` now carry the enum, so `=== "failed"` is a tsc error (checked) and `== "failed"` a mypy error (checked). Health and web compare `"error"`; only an enabled provider warns |
| AI success count always 0 | request states existed only as a DB check | `ai/ledger.py:RequestState` Literal; health counts into `dict[RequestState, int]` (mypy rejects `"finished"`, checked); unit test ties the Literal to `ai_request_state_ck` |

Both periodic tasks run on the general worker's new `maintenance` queue (added to
`GENERAL_WORKER_QUEUES`). Their first runs after a worker rebuild clear the 1230 rows and
re-queue job 9296 (attempts 0; a later `link_vendor` for the same file already succeeded, so
the re-run repeats finished work). No migration, no engine change.

### Verification
- Offline suite 1898 passed, 22 skipped. Unit: `tests/unit/test_job_maintenance.py` 6 (stalled retry decisions, queue scope, RequestState
  = DB check), `test_health_service.py` 2, `test_ai_keys_and_gate.py` passed.
- Integration on throwaway postgres:16.15 (stopped afterwards): `test_health_checks.py` 6 (kept
  failed job degrades; clean-up removes old ended jobs and keeps recent/waiting ones, page
  healthy again; dead-worker and orphaned jobs re-queued, live worker's and AI jobs untouched,
  worn-out job failed; enabled provider in error degrades, disabled does not; both periodic
  tasks registered), `test_phase4_task_411_413` 3, `test_pd2f_waiting_for_reading` 21,
  `test_d017_rules_fallback` 5, `test_ingestion` 4, `test_ai_runner` 32, all passed.
- Real general worker for 45 s on the throwaway DB: periodic `retry_stalled_jobs` deferred, ran,
  succeeded; no errors.
- ruff + format clean, mypy reconbench_app 81 (= baseline), import contracts 3 kept; web
  `tsc -b` clean, eslint clean, HealthPage vitest 2 passed; `make openapi` equivalent run:
  only the `connection_state` enum changed in openapi.json / generated.ts.
- Not verified: the live local stack (not rebuilt; the e2e session needs it unchanged).
