---
stage: Build
readiness: "Lanes 0, A–H merged (PRs #1–#19); G-GHCR write_package granted; H1b container CI proof ready"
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

**As of 2026-12-18, PRs #1–#19 are on `main` (lanes 0, A–H including CLI D10 monitors and `fathomline reproduce`, 60-case edge-case regression suite with 9 fail-closed fixes in #18, and `G-GHCR` marked `done` in #19 after owner granted `write_package` on `ghcr.io/adbarc92/fathomline` and triggered main CI rerun `49861484834`). `H1b` (container CI proof on `main`) is now ready. No result is published yet.** The plan and the rulings are in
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
1. Confirm `H1b` main CI `container` job green (`ghcr.io/adbarc92/fathomline:main` pushed, `eval --episodes 1`, smoke sweep equality, and `check_loaded_pipeline.py` at 0.01 frame tolerance).
2. Verify the `n_action_steps=10` smoke set's action hash under the D9b pin on a second x86_64
   host (CI container) before any cross-host claim (`H2`).
3. Lane H / D14a (`H3a`): run the `full` sweep (50 seeds, threshold 0.9 deliberate FAIL), commit under
   `results/`, and verify `docker run … reproduce <result-id>` exits 0.

**Known limitations**
- Cross-host determinism under D9b still rests on one host until the CI container runs under the pin (`H1b`/`H2`).
- `check_loaded_pipeline.py`'s 0.01 frame-statistics tolerance awaits confirmed green `H1b` container CI run.

---

## Session log

### 2026-12-18 — K8 work-graph sync (`#19`) & STATUS refresh

- Merged `#19` (`2cb16eb`): marked `G-GHCR` `done` in `docs/work-graph.json` (`write_package` granted on `ghcr.io/adbarc92/fathomline`, rerun `49861484834 --failed` triggered 2026-12-17) and re-rendered `docs/work-graph.md`, unblocking `H1b`.
- Synced `docs/STATUS.md` through PR #19; 507 unit tests passing at 100.00% coverage, `ruff` and `mypy` clean.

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
