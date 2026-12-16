---
stage: Build
readiness: "Lanes 0, A, B, C, D, F and G merged; lane E spike done; D1a, D9b, D10, D14a ruled; Lane H in review (PR #13); no result published yet"
updated: "2026-12-15"
name: "Fathomline"
base_branch: "main"
test_cmd: "uv run pytest --cov=fathomline --cov-report=term-missing"
---

# Fathomline — STATUS

_Canonical, living status. The **State summary** is rewritten in place each session; the
**Session log** is appended newest-first and keeps the 3 latest entries._

> **Archive.** The full status as of 2026-10-28, with the older session log and the pre-#7
> determinism evidence, is frozen in [Status-2026-12-15.md](Status-2026-12-15.md).

## State summary

**As of 2026-12-15, lanes 0, A, B, C, D, F and G are merged on `main`, and lane H is in review
as PR #13. No result is published yet: on `main`, `reproduce` still exits 2.** The plan and the
rulings are in [`ROADMAP.md`](ROADMAP.md).

- **What exists on `main`.**
  - Lanes 0, A, C, D, F: the protocols, the owned step loop with an action-trajectory hash and
    result schema v1; the LeRobot adapter and image; the Clopper-Pearson gate; the JSON →
    Markdown report; the monitor framework, under which a flagged run is never passed.
  - Lane B (PR #1): `sweep --seed-set` over [`tests.lock`](../tests.lock), persisted run
    directories ([`run-directory.md`](run-directory.md)), the determinism tests and the D9b pin.
  - Lane G (PRs #4, #6, #8): monitors for provenance, action bound, observation shift and
    instruction; unseen init is held by construction ([`MONITORS.md`](MONITORS.md)). PR #6
    (`lane/g-provenance`) is merged as `c9036ba`.
  - PR #7, ruled as D1a: the fixture replans every 10 actions and scores 47/50 clean. D14a sets
    the first published result's gate at 0.9, a deliberate FAIL.
  - Lane E: the envelope evidence, [`SPIKE-envelope.md`](SPIKE-envelope.md).
- **In review.** Lane H (publication), PR #13.
- **Not yet done.** `eval` and `sweep` do not attach `fixture_monitors()`, so CLI runs carry no
  monitor flags. This blocks the first published result (ROADMAP follow-ups).
- **Determinism (D9b).** Bit-exact on any x86_64 AVX2 host under `OMP_NUM_THREADS=2` and
  `ATEN_CPU_CAPABILITY=avx2`, which the image sets and `sweep` enforces. Every action hash this
  file has recorded predates #7, so a current run should not reproduce it (see the archive).

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. Review and merge lane H (PR #13).
2. Attach `fixture_monitors()` to `eval` and `sweep`, so a flagged CLI run fails the gate.
3. Owner: fix the GHCR package permission, so the `container` job runs its in-image checks.
4. Record the smoke set's action hash under the D9b pin, then show the same hash on a second
   x86_64 host before a cross-host claim is published.
5. The lane G small follow-ups.

**Known limitations**
- The ROADMAP's 2026-11-09 G0.1-early date has passed with no result published.
- The D9b cross-host claim rests on one host: no second host has yet run under the pin.
- Per the ROADMAP follow-ups, the `container` job has not yet got past the GHCR push.

---

## Session log

### 2026-12-15 — STATUS archived, trimmed and reconciled with `main`

- Archived the 2026-10-28 STATUS verbatim as [Status-2026-12-15.md](Status-2026-12-15.md) and
  trimmed this file under its 6 KB budget.
- Fixed the stale "G and H are not started": lane G is merged (PRs #4, #6, #8; #6 as `c9036ba`)
  and lane H is open as PR #13. Lane B (PR #1) and PR #7 are merged too, and D1a and D14a are
  ruled (PR #12). None of that work had a session entry here.
- State delta: G is merged; H is in review.

### 2026-10-28 — Lane B: main merged in; the D9b pin

- Merged `main` into PR #1 twice: lane E (`docs/STATUS.md` conflicted) and the D10/D14 rulings
  (`docs/ROADMAP.md` conflicted). Both sides were kept each time.
- Alex ruled D9a as D9b. The image now sets `OMP_NUM_THREADS=2` and `ATEN_CPU_CAPABILITY=avx2`,
  and `sweep` refuses to run off the pin, test-first (the refusal tests were seen red).
- State delta: D9a is ruled; the action hashes recorded so far are marked as pre-#7 values.

### 2026-10-27 — Lane B: sweep, seed sets, persisted runs (PR #1)

- Built `sweep`, `tests.lock`, the run directory (`persist/`) and the determinism tests, test-first.
  - The equality test was seen red: `FakePolicy` was seeded with a constant, so a policy that lost
    its seed was invisible.
  - The fake now draws from OS entropy until it is reset.
  - Removing the seed from the loop turns three tests red.
- A separate review agent requested changes: NaN actions did not round-trip, episode and manifest
  seeds went unchecked, and the CI trigger missed `persist/`. All were fixed, and it then approved.
- Measured on the real fixture, locally: same-host equality holds, and a third host hash was
  recorded (see the State summary).
- State delta: Lane B is in review; D9a has new evidence.
