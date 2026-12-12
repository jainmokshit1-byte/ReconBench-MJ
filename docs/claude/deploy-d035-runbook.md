# Deploy D-035 (synthetic example GSTIN, prompt labels `.r2`) — runbook

Owner chose option 1 on 12 Dec 2026 (new page prompt + new band prompt). DEPLOYED 12 Dec (DECISIONS D-035).
Run only on the owner's go. Commands are Git Bash, run from the repo root.

## What changes
- One file in three containers: `backend/reconbench_app/ai/prompts.py`, from `b922317`
  (live, sha256 `c2399e78…`) to HEAD (sha256 `3b5ba21a…`). The HEAD file also drops the
  unused experimental prompt variants (T3, `9687ad3`); no live setting uses them.
- Nothing else ships: no migration, no engine change, no other code. D-036 stays as it is.

## Why not a rebuild
The live images are builds of `b922317` (api also carries D-036). Their Settings still
require `RB_PUBLIC_BASE_URL`, which the HEAD `compose.yaml` no longer passes. Recreating
containers from HEAD `compose.yaml` with these images would stop api and worker from
starting; a full rebuild from HEAD would ship about 35 cleanup commits at once. So the file is
copied into the running containers and they are restarted (the way D-036 went out).

## Effect to expect
- The prompt label is part of the AI consent fingerprint (strategy `single`, vLLM). After the
  restart the saved consent is outdated: AI reading is blocked (`BLOCK_CONSENT_OUTDATED`) until
  the owner accepts the AI terms again in Settings. Do not upload during that window; an upload
  then is read by rules only.
- New AI readings miss the AI answer cache (new prompt text and label); old stored answers
  stay as they are.

## Checked before (12 Dec)
- The HEAD file loads in all three live images (14 modules that import it, plus settings and
  consensus); label `vision.prompt.v4.qwen.r2`; same new consent fingerprint in all three.
- Patched images built: `reconbench-api:d035`, `reconbench-worker:d035`,
  `reconbench-ai-worker:d035` = each service's `:latest` plus the HEAD file.
- Tests: see DECISIONS D-035 (offline suite and AI integration tests at HEAD).

## Steps
1. Idle check (read-only). Both counts must be 0; otherwise wait.
   ```bash
   docker exec reconbench-postgres-1 psql -U reconbench -d reconbench -Atc "select count(*) from ai_request where request_state in ('queued','reserved','sending')"
   docker exec reconbench-postgres-1 psql -U reconbench -d reconbench -Atc "select count(*) from procrastinate_jobs where status in ('todo','doing') and queue_name in ('ai','parse')"
   ```
2. Rollback points.
   ```bash
   for s in api worker ai-worker; do docker tag reconbench-$s:latest reconbench-$s:pre-d035; done
   git show b922317:backend/reconbench_app/ai/prompts.py > /tmp/prompts.pre-d035.py
   git show HEAD:backend/reconbench_app/ai/prompts.py > /tmp/prompts.d035.py
   sha256sum /tmp/prompts.pre-d035.py /tmp/prompts.d035.py   # c2399e78… and 3b5ba21a…
   ```
3. Copy, verify, restart all three together (a mixed state blocks AI requests).
   ```bash
   for s in api worker ai-worker; do MSYS_NO_PATHCONV=1 docker cp "$(cygpath -w /tmp/prompts.d035.py)" reconbench-$s-1:/app/backend/reconbench_app/ai/prompts.py; done
   for s in api worker ai-worker; do MSYS_NO_PATHCONV=1 docker exec reconbench-$s-1 sha256sum /app/backend/reconbench_app/ai/prompts.py; done
   docker restart reconbench-api-1 reconbench-worker-1 reconbench-ai-worker-1
   ```
   Then: api healthy (`docker ps`), no tracebacks in `docker logs --since 2m` of the three.
4. Keep images in step: `for s in api worker ai-worker; do docker tag reconbench-$s:d035 reconbench-$s:latest; done`
5. Owner: Settings, AI reading, accept the terms again. Then confirm (read-only) that the
   settings page shows consent current, and that the next AI reading's `ai_request.prompt_version`
   is `vision.prompt.v4.qwen.r2` (no AI call is made for this check).

## Rollback
```bash
for s in api worker ai-worker; do MSYS_NO_PATHCONV=1 docker cp "$(cygpath -w /tmp/prompts.pre-d035.py)" reconbench-$s-1:/app/backend/reconbench_app/ai/prompts.py; done
docker restart reconbench-api-1 reconbench-worker-1 reconbench-ai-worker-1
for s in api worker ai-worker; do docker tag reconbench-$s:pre-d035 reconbench-$s:latest; done
```
The consent accepted for `.r2` is then outdated again: the owner accepts once more.

## Later
The next full rebuild from this branch carries D-035 in the code; rebuild all images and
recreate containers together (cleanup inventory, deploy order warning).
