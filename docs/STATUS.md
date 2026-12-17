---
stage: Build
readiness: "Lanes 0, A–H merged (PRs #1–#14, #16, #17); 9 gate/persist/report edge-case bugs fixed with 60-case regression suite; live container/cross-host check awaits owner GHCR write_package permission"
updated: "2026-12-17"
name: "Fathomline"
base_branch: "main"
test_cmd: "uv run pytest --cov=fathomline --cov-report=term-missing"
---

# Fathomline — STATUS

_Canonical, living status. The **State summary** is rewritten in place each session; the
**Session log** keeps the last 3 entries, newest first. The full pre-#7 determinism hash table
and the 2026-10-25..28 session logs are frozen in [`Status-2026-12-15.md`](Status-2026-12-15.md)._

## State summary

**As of 2026-12-17, PRs #1–#14, #16, #17, and the Codex-verified gate/persistence/report bugfix PR are on `main` (lanes 0, A–H including CLI D10 monitors and `fathomline reproduce`, plus 60-case edge-case regression suite and 9 fail-closed fixes). The CI `container` job awaits owner GHCR `write_package` permission (`denied: permission_denied: write_package`). No result is published yet.** The plan and the rulings are in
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
1. Owner: grant GHCR `write_package` permission on `ghcr.io/adbarc92/fathomline` so the CI
   `container` job goes green and runs `check_loaded_pipeline.py` (0.01 frame tolerance).
2. Verify the `n_action_steps=10` smoke set's action hash under the D9b pin on a second x86_64
   host (CI container) before any cross-host claim.
3. Lane H / D14a: run the `full` sweep (50 seeds, threshold 0.9 deliberate FAIL), commit under
   `results/`, and verify `docker run … reproduce <result-id>` exits 0.

**Known limitations**
- Cross-host determinism under D9b still rests on one host until the CI container runs under the pin.
- `check_loaded_pipeline.py`'s 0.01 frame-statistics tolerance has not yet run on CI (blocked on GHCR push).

---

## Session log

### 2026-12-17 — Gate, persistence, and report edge-case hardening (9 bug fixes)

- Added 60-case deterministic edge-case suite in `tests/test_codex_edge_cases.py` and fixed all
  9 confirmed defects across `gates/command.py`, `core/schema.py`, `persist/compare.py`,
  `persist/command.py`, `persist/rundir.py`, `persist/lock.py`, and `report/load.py`.
- State delta: 507 tests passing with 100% line+branch coverage; `ruff` and `mypy` clean.

### 2026-12-15 — Status sync, trim, and work-graph (#14, #16); PR #13 rebased

- Reconciled with `main`: archived the 2026-10-28 snapshot verbatim as
  [`Status-2026-12-15.md`](Status-2026-12-15.md) (#14), added `docs/work-graph.json` (#16), and
  rebased PR #13 onto `main`.
- State delta: `docs/STATUS.md` stays under 6 KB and matches `main` + PR #13.

### 2026-12-13 — G0.1 launch readiness: CLI monitors, Lane G follow-ups, `reproduce` (PR #13)

- Wired `fixture_monitors()` into `eval`, `sweep`, and `reproduce` via `adapters.lerobot.load_monitors`;
  added TDD tests proving flagged CLI runs surface `FLAGGED` and fail `gate`.
- Closed code-level Lane G follow-ups (`frame_statistics` camera parameter shared with
  `check_monitors.py`; `FrameBand` refuses `low == high`) and implemented `fathomline reproduce`
  with D9b pin checks, `gate.json` verification, and fail-closed manifest validation.
- State delta: Lane H `reproduce` and CLI monitor wiring built; awaiting owner GHCR permission.
