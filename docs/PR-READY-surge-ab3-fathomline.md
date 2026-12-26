# PR-READY — Fathomline Surge Wave AB3: `assurance-evidence/v1`, Adversarial Hardening & Perf Ratchet (`feat/surge-ab3-assurance-v2`)

**Status:** `LOCAL-CI GREEN · FRESH-CONTEXT ADVERSARIAL PRE-REVIEWED (14/14 FINDINGS FIXED) · ATLAS v2 4/4 GATES PASS · READY FOR PUSH + CROSS-FAMILY CODEX REVIEW`  
**Repo:** `E:\MajorProjects\CURRENT\fathomline-clean` (worktree `E:\MajorProjects\CURRENT\fathomline-clean-wt\surge-ab3-v2`)  
**Branch:** `feat/surge-ab3-assurance-v2` off `feat/w3-perf-l4` (`edf4571`)  
**Scope:** ADR 0035 Engine D — shared `assurance-evidence/v1` offline evidence contract with Vedette (pure stdlib, D11 `dependencies = []`), deep adversarial boundary/security hardening across every module, Atlas v2 Form #4 + shadow gate + sabotage fixture, `docs/SECURITY.md` update, and Neon `perf-audit` ratchets.

---

## Summary of Changes

1. **Shared `assurance-evidence/v1` Offline Evidence Bundle (`src/fathomline/evidence/{__init__,bundle,command}.py`, `src/fathomline/cli.py`):**
   - Pure Python stdlib (zero runtime dependencies, ruling D11), byte-identical wire contract with Vedette (`canonical_json`, `sha256-canonical-jsonl-v1` event chain, content-addressed artifact manifest, `bundle_sha256`, RFC-3339 strict UTC timestamp rejecting `24:00:00Z`).
   - CLI subcommands `fathomline bundle` and `fathomline verify-bundle` (fail-closed exit codes, `--json` output, atomic `.partial` staging with symlink refusal & self-verification).
   - Forensic non-finite reward capture (`admissible=False, passed=False`, omits `gate.json` and rejects re-signed `admissible=True`).
   - Full fail-closed Fathomline directory verification (`_verify_fathomline_contents`): independently validates persisted run directory, recomputes `event_chain`, `envelope_monitors`, `verdict.metrics`, and D6 Clopper-Pearson `GateConfig`+`evaluate` verdict (`D6-statistical-gate`, `D10-monitor-envelope`, `gate.json` presence required for `verdict.passed=True`, rejects forged/stripped gates).
   - Cross-repo interoperability: verifies both in-memory and materialized Vedette `assurance-evidence/v1` bundles without cross-package imports.
2. **Adversarial Security, Boundary & Perf Hardening:**
   - `core/schema.py` & `core/loop.py`: reject `bool` for numeric/seed fields, convert `OverflowError` to `SchemaError`, validate 64-hex `action_hash`, propagate `NaN` into `max_reward` (`if reward > max_reward or reward != reward:`), tighten `monitored_sweep_hotloop`.
   - `persist/rundir.py` & `persist/lock.py`: added `decode_trajectories: bool = True` fast path (`evidence_bundle_roundtrip` **6× faster** at `286.51 ms` and **9.4× less peak memory** at `306.0 KiB`), `array('d')` fast float packing, single-pass `struct.Struct(f"<4x{dim}d").iter_unpack` + single SHA-256 per episode, `os.scandir` symlink + unexpected-trajectory refusal, strict `_read_record` validation (preserving optional `Host` fields `threading_env`/`torch`), reject `bool` `version` in `lock.py`.
   - `reproduce/command.py`: path traversal, symlink, and Windows drive-relative (`:`) refusal in `_resolve_run_dir`.
   - `report/{load,markdown}.py` & `gates/{gate,clopper_pearson,command}.py`: reject `bool` versions/inputs, non-finite bounds/thresholds, symlinks, seed/step mismatches, and fix `not (gate.lower_bound >= gate.threshold)` NaN bypass.
   - `monitors/{action_bound,observation_shift,framework,instruction,provenance}.py`: reject `bool` limits/dims/bands/stats (preserving numeric subclasses), reject empty monitor names, handle non-str probe values safely.
   - `adapters/lerobot/pins.py`: fail-closed `DigestMismatch` on symlink root, symlink subdirs, or symlink files in `tree_digest`.
3. **Atlas v2, Security Docs & Perf Oracle:**
   - Added Form #4 `docs/atlas/forms/evidence-bundle.md`, ADR `docs/atlas/decisions/0004-evidence-bundle.md`, module `"evidence"` in `docs/atlas/atlas.json`, shadow gate `evidence-bundle.G1` in `docs/atlas/gates.json`, 4th sabotage fixture in `tests/test_atlas_sabotage.py` (with clean coverage-env isolation), updated `docs/SECURITY.md`, and added `evidence_bundle_roundtrip` to `benchmarks/perf_oracle.py`.
   - Added `tests/test_fault_injection_and_evidence.py` (comprehensive adversarial fault-injection, boundary, bundle tampering, and Vedette cross-repo interop tests).

---

## Fresh Verification Evidence (Post-Final-Edit)

| Check | Command / Scope | Result |
|---|---|---|
| Full test suite + 100% branch cov | `pytest --cov=fathomline --cov-report=term-missing` | **537 tests passed · 100.00% cov** (`2,182/2,182` stmts, `700/700` branches; `evidence/bundle.py` `475/475` stmts `220/220` branches) |
| Ruff lint & format | `ruff check . && ruff format --check .` | **0 issues · 70 files formatted** (`exit 0`) |
| Mypy strict | `mypy` | **0 issues in 59 source files** (`exit 0`) |
| Neon `perf-audit` solo oracle | `python benchmarks/perf_oracle.py` | **6/6 PASS** (table below) |
| Atlas v2 lint / gates / parity / formchange | `node .atlas/atlas.mjs lint \| gates run \| parity \| check formchange --base origin/main` | **`lint: ok` · 4/4 shadow gates PASS · `E0 ratio: 0.67` · `formchange: ok`** |
| Core runtime deps (D11) | `pyproject.toml` `[project].dependencies` | **`[]` (0 runtime deps)** |

### Solo `benchmarks/perf_oracle.py` Results

| Workload | Median (ms) | p95 (ms) | Throughput | Peak (KiB) | Ceiling (ms) | Status |
|---|---:|---:|---:|---:|---:|---|
| `clopper_pearson_scale` | 2.68 | 3.19 | 3,353.3 evals/s | 0.9 | 8.0 | PASS |
| `sweep_unique_seeds_scale` | 74.01 | 98.80 | 27,024.1 seeds/s | 1,329.5 | 90.0 | PASS |
| `monitored_sweep_hotloop` | 572.67 | 625.66 | 97,787.5 steps/s | 13,635.2 | 650.0 | PASS |
| `schema_and_persist_roundtrip` | 499.58 | 752.75 | 56,047.6 actions/s | 7,698.2 | 1,100.0 | PASS |
| `report_and_gate_pipeline` | 5.05 | 6.85 | 396,133.7 episodes/s | 471.9 | 14.0 | PASS |
| `evidence_bundle_roundtrip` | 286.51 | 324.46 | 174.5 episodes/s | 306.0 | 2,400.0 | PASS |

### Adversarial Pre-Review Disposition
- Fresh-context `research` subagent (`f19c3edb`) audited the full diff vs `feat/w3-perf-l4` (`edf4571`) and identified **3 P0, 6 P1, 5 P2** findings (`host` non-finite bypass of `bundle_sha256`, forged `verdict.passed=True`/fabricated or stripped `gate.json` bypass, unhashable `producer.system` crash, `OverflowError` handling, symlink `tree_digest`, `_read_record` validation, `decode_trajectories=False` fast path, numeric subclass preservation, Windows drive-relative path traversal, NUL path/empty artifacts, plus RFC-3339 `24:00:00Z` sync). **All 14 findings + `24:00:00Z` sync were fixed, regression-tested, and re-verified 100% green.**

### Offline Windows Sandbox Caveat
- `src/fathomline/adapters/lerobot/adapter.py` is omitted from unit coverage per D11 and requires Linux Docker + `lerobot` in the GitHub Actions `container` job (automatically triggered because `core`/`persist`/`reproduce`/`cli.py` changed per `docs/work-graph.json` K2).

---

## Morning Sweep Actions (Tier-1 Self-Merge Eligible)
1. `git -C E:\MajorProjects\CURRENT\fathomline-clean-wt\surge-ab3-v2 push -u origin feat/surge-ab3-assurance-v2`
2. Open PR against `main` (or rebase/target after `feat/w3-perf-l4`) via `gh pr create --body-file docs/PR-READY-surge-ab3-fathomline.md`.
3. Run cross-family `codex` (`gpt-6.3-astra`) Stage 1 + Stage 2 review (`llm-worker review --provider codex --cwd E:\MajorProjects\CURRENT\fathomline-clean-wt\surge-ab3-v2 --target origin/main`).
4. Confirm GitHub Actions (`unit`, `lint`, `container`) green and self-merge Tier-1 PR.
