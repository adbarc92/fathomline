---
stage: Build
readiness: "Lanes 0, A, B, C, D, E, F, G merged (PRs #1–#12: D1a, D9b, D14a ruled; all four D10 monitors); PR #13 adds CLI D10 monitor wiring, Lane G follow-ups, and Lane H reproduce (live container/cross-host check awaits owner GHCR write_package permission); no result published yet"
updated: "2026-12-15"
name: "Fathomline"
base_branch: "main"
test_cmd: "uv run pytest --cov=fathomline --cov-report=term-missing"
---

# Fathomline — STATUS

_Canonical, living status. The **State summary** is rewritten in place each session; the
**Session log** keeps the last 3 entries, newest first. The full pre-#7 determinism hash table
and the 2026-10-25..28 session logs are frozen in [`Status-2026-12-15.md`](Status-2026-12-15.md)._

## State summary

**As of 2026-12-15, PRs #1–#12, #14 and #16 are merged on `main` (lanes 0, A, B, C, D, E, F and
all four D10 runtime monitors of lane G, plus D1a/D9b/D10/D14a rulings, trimmed status and
`work-graph.json`). PR #13 (`feat/g01-monitors-and-reproduce`) wires the D10 monitors into the
CLI, closes the code-level Lane G follow-ups, and implements Lane H's `fathomline reproduce`.
Its `container` job fails at the GHCR push (`denied: permission_denied: write_package`), an
owner-side package permission. No result is published yet.** The plan and the rulings are in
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
- **What PR #13 (`feat/g01-monitors-and-reproduce`) adds.**
  - **CLI monitor wiring:** `eval`, `sweep` and `reproduce` attach `fixture_monitors()` via
    `adapters.lerobot.load_monitors`; flagged runs surface `FLAGGED` and fail `gate`.
  - **Lane G follow-ups:** `docs/monitor-checks/check_monitors.py` shares `frame_statistics`
    (with `camera` parameter) with `adapter.py`; `FrameBand` refuses degenerate `low == high`.
  - **Lane H `reproduce`:** `fathomline reproduce <run-dir-or-result-id>` enforces the D9b pin,
    re-runs declared seeds, compares outcomes, action hashes (`first_divergence`), monitor flags
    and `gate.json` (`--fake`, `--json`), exiting 0 on bit-exact match or 1 on mismatch.

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. Owner: grant GHCR `write_package` permission on `ghcr.io/adbarc92/fathomline` so the CI
   `container` job goes green and runs `check_loaded_pipeline.py` (0.01 frame tolerance).
2. Merge PR #13 (`feat/g01-monitors-and-reproduce`, D8).
3. Verify the `n_action_steps=10` smoke set's action hash under the D9b pin on a second x86_64
   host (CI container) before any cross-host claim.
4. Lane H / D14a: run the `full` sweep (50 seeds, threshold 0.9 deliberate FAIL), commit under
   `results/`, and verify `docker run … reproduce <result-id>` exits 0.

**Known limitations**
- Cross-host determinism under D9b still rests on one host until the CI container runs under the pin.
- `check_loaded_pipeline.py`'s 0.01 frame-statistics tolerance has not yet run on CI (blocked on GHCR push).

---

## Session log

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

### 2026-10-28..12-04 — PRs #1–#12 merged; all four Lane G monitors on `main`

- Merged Lane B with D9b pin (#1), Lane E spike (#2), D10/D14 rulings (#3), all four Lane G
  monitors (#4, #5, #6, #8), D1a `n_action_steps=10` (#7), ROADMAP follow-ups (#9), baseline
  evidence (#10, #11: 47/50 clean, 0/50 flagged), and D1a/D14a rulings (#12).
- State delta: D9b, D1a, D10, D14a ruled; all four Lane G monitors merged.
