# Accuracy bench baseline (rules + OCR, offline)

Counts only. No document text or values. This is the "frozen baseline" that
`docs/accuracy-plan.md` §5.3 step 4 compares against. It replaces the older
rules figures in accuracy-plan §3.1 (302/373, D60) for that comparison.

- Measured: 15 Nov 2026, on `fbaaf71` + the uncommitted step-3 change (Tally order/receipt rows, D-014; engine 0.1.22).
- Path: rules + OCR only (defaults `--vision cached` and `--consensus shadow`, which only score stored readings and count); 0 AI calls, `--network none`.
- Full counts-only report (git-ignored, local only): `work/accuracy-reports/step3-after.json`.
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

Summary as reported by the step-3 run (the full printed block was not copied here;
the owner can paste it from `step3-after.json`):

```
Accuracy bench  engine=0.1.22  truth=7486a670b083  report=c685cb4926de
[all    ] header=298/373  lines=106/141  auto-verified=18/51  touch/doc=4.25
[invoice] lines=77/109 (unchanged)
[po     ] lines=16/17 (was 10/17)
[grn    ] lines=13/15 (was 9/15)
digital PDF line cells: 30/36 (was 0/36)
row_missing: qty 40→30, amount 38→28, rate 31→21, description 30→30, hsn 20→20
HARD (must be 0): FALSE_SAFE=0  FALSE_AUTO_LINKS=0  FALSE_MATCHED=0  WRONG_VENDORS_CREATED=0
GATE: PASS
```

Previous baseline (14 Nov, `aceec56`, report `c4f2d7ed18b8`): header 298/373,
lines 96/141 (invoice 77/109, PO 10/17, GRN 9/15), auto-verified 18/51,
touch/doc 5.04, trusted-but-wrong fields 1, links 4 suggested of 10, GATE PASS.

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
- 15 Nov 2026, step-3 change (D-014, uncommitted): lines 96 → 106 of 141; the
  digital Tally PO/GRN forms now give their rate ("n/Nos"), positive amounts
  (printed as debits) and quantity (description no longer spills into it).
