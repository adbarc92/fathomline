---
stage: Build
readiness: "Lanes 0, A, B, C, D, E, F, G merged (PRs #1–#12: D1a, D9b, D14a ruled; all four D10 monitors); PR #13 open (CLI D10 monitor wiring, Lane G follow-ups, Lane H reproduce), awaiting owner GHCR write_package permission; no result published yet"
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

**As of 2026-12-15, `main` is `c9036ba`. Lanes 0, A, B, C, D, E, F and G are merged (PRs
#1–#12); D1a, D9b, D10, D14 and D14a are ruled, and all four D10 runtime monitors are on `main`.
PR #13 wires the monitors into the CLI, closes the Lane G follow-ups and builds Lane H's
`reproduce`. It is open: its `container` job fails at the GHCR push
(`denied: permission_denied: write_package`), an owner-side package permission. No result is
published yet.** The plan and the rulings are in [`ROADMAP.md`](ROADMAP.md).

- **What exists on `main`.**
  - Lanes 0, A, C, D, F (the initial commit, from an earlier private repo): the protocols, the
    owned step loop with an action-trajectory hash, provenance, result schema v1; the LeRobot
    adapter and image (SmolVLA on LIBERO `libero_object` task 0, offline); the Clopper-Pearson
    gate; the JSON → Markdown report; the monitor framework (a flagged run never passes).
  - Lane B (#1): `sweep --seed-set NAME` over the sets in [`tests.lock`](../tests.lock), and
    persisted run directories ([`run-directory.md`](run-directory.md)) that `report` and `gate`
    read with no re-run. The determinism test fails when the seed is removed.
  - Lane E (#2): 290 envelope episodes over 9 conditions ([`SPIKE-envelope.md`](SPIKE-envelope.md)).
  - Lane G ([`MONITORS.md`](MONITORS.md)): provenance (D10 condition 1, #6), action bound ±1.1
    (2, #4), observation shift (3, #8), instruction set (4, #5). Condition 5 holds by construction.
- **Rulings in force.**
  - D1a (#7): the fixture replans every 10 actions (`n_action_steps=10`). Clean baseline
    **47/50** (94%, 95% Clopper-Pearson lower bound 0.835; #10, #11:
    [`SPIKE-baseline.md`](SPIKE-baseline.md), [`SPIKE-n10-monitors.md`](SPIKE-n10-monitors.md)).
  - D14a (#12): the first published result is gated at **0.9**, a deliberate FAIL.
  - D9b (#1): bit-exact reproduction on any x86_64 AVX2 host under the image's pin,
    `OMP_NUM_THREADS=2` and `ATEN_CPU_CAPABILITY=avx2`; `sweep` exits 2 off the pin.
- **Not on `main` yet (in PR #13).** `eval` and `sweep` do not attach `fixture_monitors()`, so
  CLI runs are unmonitored; `reproduce` exits 2.

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. Owner: grant the GHCR `write_package` permission, so the `container` job goes green.
2. Merge PR #13 (Follow-ups; Lane H `reproduce`).
3. Verify the smoke set's action hash under the D9b pin on a second x86_64 host (the CI
   container) before any cross-host claim.
4. Lane H: publish the first result, gated at 0.9 (the G0.1-early target row).

**Known limitations**
- The D9b cross-host claim still rests on one host until the CI container runs under the pin.
- The GHCR push failure blocks every in-image CI check.

---

## Session log

### 2026-12-15 — Status sync and trim

- Reconciled with GitHub and `main` (`c9036ba`): dropped stale claims that #1 and #7 are
  unmerged and that G and H are not started. Archived the 2026-10-28 snapshot verbatim as
  [`Status-2026-12-15.md`](Status-2026-12-15.md).
- State delta: none in code; this file matches `main`.

### 2026-11-16..12-04 — Lane G monitors #8 and #6 merged; PR #13 opened

- Merged #8 (observation shift, 2026-11-16) and #6 (provenance, 2026-12-04): all four Lane G
  monitors are on `main`.
- Opened PR #13 (CLI monitor wiring, Lane G follow-ups, Lane H `reproduce`); its `container`
  job waits on the owner's GHCR `write_package` permission.
- State delta: Lane G merged; Lane H in review.

### 2026-10-28..29 — PRs #1–#5, #7, #9–#12 merged

- Merged Lane B with the D9b pin (#1), the Lane E spike (#2), the D10/D14 rulings (#3), the
  action-bound (#4) and instruction (#5) monitors, D1a (#7), the ROADMAP follow-ups (#9), the
  baseline evidence (#10, #11) and the D1a/D14a rulings (#12).
- State delta: D9b, D1a and D14a ruled; clean baseline 47/50 at `n_action_steps=10`.
