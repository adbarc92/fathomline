---
name: verify-fathomline
description: Run Fathomline's full offline verification suite (100% line+branch coverage, ruff, mypy strict, frozen perf oracle, and Atlas v2 gates/parity) with exact pass/fail evidence.
---

# Verify Fathomline

Run from the repository or worktree root. Never modify frozen benchmarks (`benchmarks/perf_oracle.py`) when validating an implementation change; ratchet ceilings only in a dedicated perf-audit PR after proving real speedups.

## 1. Unit Tests & 100% Line+Branch Coverage

```powershell
uv run pytest --cov=fathomline --cov-report=term-missing -q
```

**Pass bar:** exit 0, `Total coverage: 100.00%` (`branch = true`, `fail_under = 100`). Every `# pragma: no cover` requires an inline reason.

## 2. Lint, Format & Strict Type Check

```powershell
uv run ruff check .
uv run ruff format --check .
uv run python -m mypy
```

**Pass bar:** all three commands exit 0 with zero errors or reformats.

## 3. Frozen Whole-Pipeline Perf Oracle

```powershell
uv run python benchmarks/perf_oracle.py
```

**Pass bar:** exit 0, zero `CEILING FAILURES`, all 5 workloads (`clopper_pearson_scale`, `sweep_unique_seeds_scale`, `monitored_sweep_hotloop`, `schema_and_persist_roundtrip`, `report_and_gate_pipeline`) below median ms and peak KiB ceilings.

## 4. Atlas v2 Lint, Shadow Gates & Parity

```powershell
node .atlas/atlas.mjs lint
node .atlas/atlas.mjs gates run --where ci --json > .atlas-outcomes.json
node .atlas/atlas.mjs parity --outcomes .atlas-outcomes.json
Remove-Item .atlas-outcomes.json -ErrorAction SilentlyContinue
```

**Pass bar:** `lint` prints no violations, every CI gate runs (zero `could-not-run`), and `parity` exits 0.

## 5. Cleanup & Evidence

- Remove temporary `.atlas-outcomes.json` or `.coverage` artifacts if untracked.
- Report exact test count, coverage %, mypy/ruff status, perf oracle table, and Atlas parity exit code.
