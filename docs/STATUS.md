---
stage: Build
readiness: "Lanes 0, A–H merged (PRs #1–#21); H1b main container CI + GHCR push green; H2 cross-host D9b check ready"
updated: "2026-12-18"
name: "Fathomline"
base_branch: "main"
test_cmd: "uv run pytest --cov=fathomline --cov-report=term-missing"
---

# Fathomline — STATUS

_Canonical, living status. The **State summary** is rewritten in place each session; the
**Session log** keeps the last 3 entries, newest first. The full pre-#7 determinism hash table
and the 2026-10-25..28 session logs are frozen in [`Status-2026-12-15.md`](Status-2026-12-15.md)._

## State summary

**As of 2026-12-18, PRs #1–#21 are on `main`, and `H1b` is green: main push CI run `50388635706` passed `unit`, `lint`, and `container` (9m15s), pushing `ghcr.io/adbarc92/fathomline@sha256:33270fbaf4727c6bfa3a369fd37eae2abb97b69c257bbf9ff65f0fe35dfc30d5`, passing `eval --episodes 1`, smoke sweep equality, and `check_loaded_pipeline.py` at 0.01 frame tolerance. `H2` (local x86_64 AVX2 cross-host D9b check) is now ready. No result is published yet.** The plan and the rulings are in
[`ROADMAP.md`](ROADMAP.md).

- **What exists on `main` (PRs #1–#12, #14, #16).**
  - Lanes 0, A, C, D, F: protocols, owned step loop with action-trajectory hash, provenance,
    result schema v1; LeRobot adapter and image (SmolVLA on LIBERO `libero_object` task 0,
    offline); Clopper-Pearson gate; JSON → Markdown report; monitor framework (flagged runs never
    pass).
  - Lane B (#1): `sweep --seed-set NAME` over [`tests.lock`](../tests.lock), persisted run
    directories ([`run-directory.md`](run-directory.md)) read by `report` and `gate` without
    re-run, and D9b pin (`OMP_NUM_THREADS=2`, `ATEN_CPU_CAPABILITY=avx2`; `sweep` exits 2 off pin).
  - Lane E (#2): 290 envelope episodes over 9 conditions ([`SPIKE-envelope.md`](SPIKE-envelope.md)).
  - Lane G ([`MONITORS.md`](MONITORS.md)): provenance (#6), action bound ±1.1 (#4), observation
    shift (#8), instruction set (#5); condition 5 holds by construction.
- **Rulings in force.**
  - D1a (#7): fixture replans every 10 actions (`n_action_steps=10`). Clean baseline **47/50**
    (94%, 95% Clopper-Pearson lower bound 0.835; #10, #11:
    [`SPIKE-baseline.md`](SPIKE-baseline.md), [`SPIKE-n10-monitors.md`](SPIKE-n10-monitors.md)).
  - D14a (#12): first published result gated at **0.9**, a deliberate FAIL.
  - D9b (#1): bit-exact reproduction on any x86_64 AVX2 host under the image's pin.
  - Lane H (`reproduce`, #13): `fathomline reproduce <run-dir-or-result-id>` enforces the D9b pin,
    re-runs declared seeds, compares outcomes, action hashes (`first_divergence`), monitor flags
    and `gate.json` (`--fake`, `--json`), exiting 0 on bit-exact match or 1 on mismatch; CLI D10
    monitors wired into `eval`, `sweep`, and `reproduce`.
  - Fail-closed gate/persistence/report hardening: 60-case regression suite
    (`tests/test_codex_edge_cases.py`) and fixes for duplicate-seed gate inflation, non-boolean
    `success`, identical-infinity divergence `NaN`, offset-aware sweep UTC conversion, `max_steps`
    bounds in `read_run`, `OverflowError` in `report/load.py`, and `UnicodeDecodeError` handling.

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. Run `H2`: pull the pushed `ghcr.io/adbarc92/fathomline:main` digest on a local x86_64 AVX2 host under the D9b pin, compare smoke-set action hashes against CI, and record the outcome in `docs/SPIKE-cross-host-d9b.md`.
2. Lane H / D14a (`H3a`): run the `full` sweep (50 seeds, threshold 0.9 deliberate FAIL), commit under
   `results/`, and verify `docker run … reproduce <result-id>` exits 0.
3. On or after **2026-12-22** (30-day supply-chain age gate): upgrade `filelock` to `>=4.3.0` in `uv.lock` to clear 30 remaining Dependabot alerts.

**Known limitations**
- Cross-host determinism under D9b still rests on one host until `H2` compares the CI container against a local x86_64 AVX2 host.
- Dependency hygiene (`uv.lock`, Linux-only offline `--extra lerobot`; core `dependencies = []`): PR #21 upgraded `hydra-core` (`1.3.8`) and `opentelemetry-*` (`1.45.2`/`0.66b2`), reducing Dependabot alerts `82 -> 80`. Remaining 80 alerts are external constraints: 30 on `filelock < 4.3.0` (age-gated until `2026-12-22`) and 50 on `Pillow`/`setuptools`/`transformers`/`datasets`/`fsspec`/`torch` hard-capped by D1/D2-pinned `lerobot==0.6.1`.

---

## Session log

### 2026-12-18 — `H1b` green on `main`, Dependabot `uv.lock` upgrades (`#21`), & work-graph sync (`#19`–`#20`)

- Merged `#19` (`2cb16eb`, `G-GHCR` `done`), `#20` (`820bf30`, `STATUS.md`), and `#21` (`05842f3`, `hydra-core 1.3.8` + `opentelemetry 1.45.2` in `uv.lock`, Dependabot `82 -> 80`, 3/3 PR CI green including `container` in 12m29s).
- Verified `H1b` green on `main` push CI run `50388635706` (`ghcr.io/adbarc92/fathomline@sha256:33270fbaf4727c6bfa3a369fd37eae2abb97b69c257bbf9ff65f0fe35dfc30d5`, `eval --episodes 1` `steps=151/success=True`, smoke sweeps equal, `check_loaded_pipeline.py` 5/5 ok); marked `H1b` `done` in `docs/work-graph.json`, unblocking `H2`.
- State delta: 507 unit tests passing at 100.00% coverage, `ruff` and `mypy` clean; stale PR #13 worktree pruned.

### 2026-12-17 — Gate, persistence, and report edge-case hardening (9 bug fixes, `#18`)

- Added 60-case deterministic edge-case suite in `tests/test_codex_edge_cases.py` and fixed all
  9 confirmed defects across `gates/command.py`, `core/schema.py`, `persist/compare.py`,
  `persist/command.py`, `persist/rundir.py`, `persist/lock.py`, and `report/load.py`.
- State delta: 507 tests passing with 100% line+branch coverage; `ruff` and `mypy` clean.

### 2026-12-15 — Status sync, trim, and work-graph (#14, #16); PR #13 rebased

- Reconciled with `main`: archived the 2026-10-28 snapshot verbatim as
  [`Status-2026-12-15.md`](Status-2026-12-15.md) (#14), added `docs/work-graph.json` (#16), and
  rebased PR #13 onto `main`.
- State delta: `docs/STATUS.md` stays under 6 KB and matches `main` + PR #13.
