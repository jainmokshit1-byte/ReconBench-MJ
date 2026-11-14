# Accuracy bench baseline (rules + OCR, offline)

Counts only. No document text or values. This is the "frozen baseline" that
`docs/accuracy-plan.md` §5.3 step 4 compares against. It replaces the older
rules figures in accuracy-plan §3.1 (302/373, D60) for that comparison.

- Measured: 14 Nov 2026, on commit `aceec56` (engine 0.1.22).
- Path: rules + OCR only (defaults `--vision cached` and `--consensus shadow`, which only score stored readings and count); 0 AI calls, `--network none`.
- Full counts-only report (git-ignored, local only): `work/accuracy-reports/goal-progress-20261114-vendorfix.json`.
  It also holds the per-field counts (`extraction.<type>.per_field_correct`).

## Command

`make accuracy-bench BENCH_ARGS="--out /app/work/accuracy-reports/<name>.json"`

This is the same as the run below (only the `--out` name differs):

```
docker run --rm --network none \
  -v <repo>/backend/reconbench_core:/app/backend/reconbench_core:ro \
  -v <repo>/backend/reconbench_app:/app/backend/reconbench_app:ro \
  -v <repo>/scripts:/app/scripts:ro \
  -v <repo>/work:/app/work \
  reconbench-worker /app/backend/.venv/bin/python /app/scripts/accuracy_bench.py \
  --out /app/work/accuracy-reports/goal-progress-20261114-vendorfix.json
```

It takes about 10 minutes when files must be read again (the cache is keyed by
extraction code and OCR version). Exit code 1 means a hard metric is not 0.

## Result

```
Accuracy bench  engine=0.1.22  truth=7486a670b083  report=c4f2d7ed18b8
Files read: 35  parsed documents: 51  missed: 0  spurious: 0
[all    ] docs= 51  header=   298/373 (79.9%)  lines=    96/141 (68.1%)  auto-verified=   18/51 (35.3%)  touch/doc=5.04
[invoice] docs= 29  header=   203/263 (77.2%)  lines=    77/109 (70.6%)  auto-verified=    6/29 (20.7%)  touch/doc=6.66
[po     ] docs= 11  header=     49/56 (87.5%)  lines=     10/17 (58.8%)  auto-verified=    6/11 (54.5%)  touch/doc=3.09
[grn    ] docs= 11  header=     46/54 (85.2%)  lines=      9/15 (60.0%)  auto-verified=    6/11 (54.5%)  touch/doc=2.73
Trusted-but-wrong fields: 1
Vendors created: 12  junk: {}  per-document: {'correct': 32, 'pending': 2}
Links: expected=10 auto=0 suggested=4 missed=6 false-suggestions=0
Identity: system docs=34 extra=8 extra-by-type={'grn': 3, 'invoice': 2, 'po': 3} wrong-merges=0  duplicates caught=0 missed=2 false=0
Recon: cases=12 {'unlinked': 12}  status agree=8 disagree=2
HARD (must be 0): FALSE_SAFE=0  FALSE_AUTO_LINKS=0  FALSE_MATCHED=0  WRONG_VENDORS_CREATED=0
GATE: PASS
```

## How to compare (accuracy-plan §5.3)

1. `GATE: FAIL` or exit code 1 blocks the change. No exceptions.
2. Check `truth=` first. If the truth hash differs, the runs are not comparable;
   say so and do not compare numbers.
3. Compare the new summary with the block above, line by line. The per-field
   counts (`per_field_correct`) are only in the reports under `work/`, which the
   assistant does not open (CLAUDE.md); the owner compares those two reports.
4. The change is blocked until explained when:
   - any critical field in `per_field_correct` (or a header line per type) is lower by 2 or more, or
   - `Trusted-but-wrong fields` is higher (a new accepted-wrong value).
   Any other change (lines, links, identity, recon, auto-verified) is written
   down in the change report, not ignored.
5. When numbers move for an explained reason, update this file in the same
   change: date, commit, engine version, the new block, and one line on why.

## History

- 14 Nov 2026, `aceec56`: first baseline in this file. The 14 Nov run before
  `aceec56` failed the gate (3 wrongly named vendors, from a 7 Nov change).
