# PR-READY — Fathomline Wave 3-02 (`feat/w3-perf-l4`)

**Status:** `LOCAL-CI GREEN · FRESH-CONTEXT PRE-REVIEWED · NEEDS CODEX STAGE-1 SIGN-OFF + PUSH IN MORNING SWEEP`

- **Repo:** `E:/MajorProjects/CURRENT/fathomline-clean`
- **Worktree:** `E:/MajorProjects/CURRENT/fathomline-clean-wt/w3-perf-l4`
- **Branch:** `feat/w3-perf-l4` (base `origin/main` @ `fef1f34`, commits `e9a63e5` + `9e9a502`)

## Summary of Changes
1. **Neon `perf-audit` + Frozen Benchmark Oracle (`benchmarks/perf_oracle.py`):**
   - `clopper_pearson.py`: Wilson-score-seeded safeguarded Newton-Raphson with exact beta density derivative, `_TOLERANCE = 1e-15`, and `-NormalDist().inv_cdf(target)` (prevents overflow at `nextafter(1.0, 0.0)` while preserving exact rational lower bound shaded by `_MARGIN = 1e-9`).
   - `core/loop.py`: Pre-bound struct packing & single-pass action hashing inside `run_episode` / `run_sweep`.
   - `persist/rundir.py` & `persist/compare.py`: Fast packed-float64 hex trajectory serialization/deserialization, parallel trajectory write/verify (`ThreadPoolExecutor`), streaming staging verification (bounded peak RAM), early non-empty unique seed validation before staging, and signed-zero-safe `first_divergence`.
   - `adapters/lerobot/pins.py`: `os.walk` with `.cache` dir/file pruning and non-regular file skip.
2. **L4 Hardening & Governance:**
   - `docs/SECURITY.md` (35 lines): Trust boundaries, assets, threats, non-goals, accepted risks, and Atlas Forms.
   - Atlas v2 shadow adoption (`.atlas/atlas.mjs`, `.atlas/atlas.json`, `docs/atlas/forms/{persist-determinism,statistical-gate,monitor-envelope}.md`, `docs/atlas/gates.json`, `docs/atlas/decisions/0001..0003`, `.github/workflows/atlas.yml` with pinned action SHAs from `ci.yml`, `tests/test_atlas_sabotage.py` verifying clean baseline -> sabotage failure on all 3 gates).
   - `.agents/skills/verify-fathomline/SKILL.md`: Deterministic offline verification skill.
   - `docs/GHCR-UNBLOCK-CHECKLIST.md`: 5-line Tier-2 owner checklist for `fathomline#13` (GHCR public package visibility).

## Performance Results (`benchmarks/perf_oracle.py`)
| Workload | Baseline (ms) | Optimized (ms) | Speedup | Peak (KiB) | Ceiling (ms) | Status |
|---|---:|---:|---:|---:|---:|---|
| `clopper_pearson_scale` | 12.93 | 1.74 | **7.4x** | 0.8 | 8.0 | PASS |
| `sweep_unique_seeds_scale` | 134.42 | 65.81 | **2.0x** | 1329.2 | 90.0 | PASS |
| `monitored_sweep_hotloop` | 963.91 | 500.45 | **1.9x** | 13635.2 | 650.0 | PASS |
| `schema_and_persist_roundtrip` | 3003.41 | 434.94 | **6.9x** | 7659.7 | 1100.0 | PASS |
| `report_and_gate_pipeline` | 16.50 | 5.83 | **2.8x** | 471.8 (was 918.6) | 14.0 | PASS |

## Fresh-Context Adversarial Review Fixes Applied (`9e9a502`)
- **P0 #1:** Added `Dockerfile`, `tests.lock`, and `docs/monitor-checks` to sabotage staging copy; asserted unsabotaged baseline exits `0` before every sabotage mutation; added explicit `+0.0`/`-0.0` `first_divergence` assertions to `tests/test_persist.py` and extreme-confidence monotonicity test to `tests/test_gates.py`.
- **P1 #2:** Hardened `.github/workflows/atlas.yml` with commit-SHA pinned actions matching `ci.yml`, `ubuntu-24.04`, `persist-credentials: false`, `timeout-minutes: 15`, Node 24, safe `BASE_REF` env binding, and `runner.temp/outcomes.json`.
- **P1 #3:** Added early empty/duplicate seed validation in `rundir.write_run` before staging or thread-pool creation (+ unit test).
- **P2 #4–#6:** Tightened `_TOLERANCE = 1e-15`, skipped root `.cache` file and non-regular files in `pins.tree_digest` (+ unit tests), fixed `gates.command.run` doc ref, set `level: E0` on Forms, and aligned `monitor-envelope.G1` `fixHint` & `docs/SECURITY.md`.

## Local CI Verification (All Fresh After Final Edit)
- `ruff check .` — **0 errors** (exit 0)
- `ruff format --check .` — **66 files formatted** (exit 0)
- `python -m mypy` (`--strict`) — **Success: no issues found in 55 source files** (exit 0)
- `pytest --cov=fathomline --cov-report=term-missing -q` — **100.00% line+branch coverage** (`1505/1505` stmts, `384/384` branches; exit 0)
- `python benchmarks/perf_oracle.py` — **5/5 workloads PASS** under ratcheted ceilings (exit 0)
- `node .atlas/atlas.mjs lint` — `lint: ok` (exit 0)
- `node .atlas/atlas.mjs gates run --where ci` + `parity` — `E-level: E0  ratio: 0.67` (exit 0)
- `node .atlas/atlas.mjs check formchange --base origin/main` — `formchange: ok` (exit 0)

## Morning Sweep Checklist
1. Run cross-family Stage-1 review (`codex` / Astra) on `origin/main..feat/w3-perf-l4`.
2. Push branch (`git push -u origin feat/w3-perf-l4`) and open PR (`gh pr create`).
3. Confirm CI (`unit`, `lint`, `container`, `atlas`) passes, then merge per Tier 1 rules.
4. **Tier-2 Owner Action (`fathomline#13`):** Follow `docs/GHCR-UNBLOCK-CHECKLIST.md` to flip GHCR package visibility when ready (never automated).
