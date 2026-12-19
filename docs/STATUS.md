---
stage: Build
readiness: "PRs #1–#27 on main; H4 nightly.yml pending merge (skips until H3a commits a result); H2 open pending public GHCR pull + D9c"
updated: "2026-12-19"
name: "Fathomline"
base_branch: "main"
test_cmd: "uv run pytest --cov=fathomline --cov-report=term-missing"
---

# Fathomline — STATUS

_Canonical, living status. The **State summary** is rewritten in place each session; the
**Session log** keeps the last 3 entries, newest first. The full pre-#7 determinism hash table
and the 2026-10-25..28 session logs are frozen in [`Status-2026-12-15.md`](Status-2026-12-15.md)._

## State summary

**As of 2026-12-19, PRs #1–#27 are on `main`: `H1b` is green (`50410302272`, `sha256:2f5a1e40...`) and the `H2` spike is recorded ([`SPIKE-cross-host-d9b.md`](SPIKE-cross-host-d9b.md)). This PR (pending merge) adds `.github/workflows/nightly.yml` (`H4` scaffold) and frozen contract tests `tests/test_nightly_workflow.py`.** `H2` stays open until GHCR is public for an exact-digest local pull; `H3a` waits on `H2` and an owner D9c ruling (ADR `0002`). No result is published, so `nightly.yml` verifies nothing yet: with no `results/<result-id>/result.json`, runs without a `result_id` skip cleanly with a `::notice::`; an explicit invalid or missing one fails closed. Plan and rulings: [`ROADMAP.md`](ROADMAP.md).

- **What exists on `main` (PRs #1–#27).**
  - Lanes 0, A–G + Lane H `reproduce` (#13) + hardening (#18): protocols, owned step loop,
    action hash, provenance, schema v1, LeRobot image (`ONEDNN_MAX_CPU_ISA=AVX2` #25),
    Clopper-Pearson gate, JSON → Markdown report, D10 monitors, Node 24 CI (#23).
- **Rulings in force.**
  - D1a (#7): `n_action_steps=10`; clean baseline **47/50** (94%, 95% CP lower bound 0.835; [`SPIKE-baseline.md`](SPIKE-baseline.md), [`SPIKE-n10-monitors.md`](SPIKE-n10-monitors.md)).
  - D14a (#12): first published result gated at **0.9** (deliberate FAIL).
  - D9b (#1): bit-exact x86_64 AVX2 pin — **challenged by `H2`** (Intel↔AMD diverges at frame 0; proposed D9c in ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md)).

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. **Owner ruling (D9c, ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md)):** choose Option A (narrow bit-exact `action_hash` to same CPU vendor; cross-vendor outcome/gate parity for `H4` on GitHub's mixed Intel/AMD runners) vs Option B (spike vendor-neutral renderer/BLAS pins before `H3a`).
2. **Owner GHCR visibility:** flip `ghcr.io/adbarc92/fathomline` package from private to public (anonymous pull currently returns `unauthorized`), unblocking `H2`'s exact-digest local pull and clean-host `H3a`/`H3b` verification.
3. **Lane H / D14a (`H3a` → `H4`; `H3a` → `G-G01` → `H3b`):** after D9c, run the 50-seed `full` sweep (0.9 deliberate FAIL), commit it under `results/` + update `README.md` proving table; `nightly.yml` then activates, and `H4` closes only after a live full-sweep MATCH.
4. **Owner decision on ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md)** (Option A vs B); on or after **2026-12-22**, bump `filelock >= 4.3.0` in `uv.lock` (`80 -> 50` alerts).

**Known limitations**
- Cross-vendor x86_64 determinism does not hold under the current D9b pin: Intel Xeon 6975P-C vs AMD EPYC 9V74 diverge at Mesa `llvmpipe` frame 0 (`SPIKE-cross-host-d9b.md`); bit-exact match was observed on seed 1000 across the tested AMD hosts (Ryzen 7 5800X ↔ EPYC 9V74).
- `nightly.yml` has not run a full sweep; a green run before `H3a` is a `::notice::` skip. Its bit-exact `compare_runs` is expected to fail on runners whose CPU vendor differs from the result's host until D9c is resolved (`H2`).
- `ghcr.io/adbarc92/fathomline` is currently private (`unauthorized` on anonymous `docker pull`).
- Dependency hygiene (`uv.lock`, Linux-only `--extra lerobot`; core `dependencies = []`): 80 open alerts remain (30 `filelock < 4.3.0` age-gated until `2026-12-22T02:15:02Z`, 50 capped by `lerobot==0.6.1`; ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md)).

---

## Session log

### 2026-12-19 — `H4` nightly sweep workflow

- Added `.github/workflows/nightly.yml` (cron, push to `main`, `workflow_dispatch`; `packages: read`; `ci.yml` SHA pins): pulls `ghcr.io/adbarc92/fathomline:main`, asserts its D9b env pin, runs `sweep --seed-set full` with `fixture_monitors()`, and fails on `compare_runs` diffs or `flagged_episodes`. `ci.yml` untouched.
- Added frozen contract tests `tests/test_nightly_workflow.py`. With no `results/` entry, runs without a `result_id` skip with `::notice::`; an invalid/missing one fails closed. `H4` stays `todo` pending `H3a` and a live run.

### 2026-12-19 — `H2` cross-host D9b check & proposed D9c ADR

- Recorded `H2` spike ([`SPIKE-cross-host-d9b.md`](SPIKE-cross-host-d9b.md)): identical GHCR digest `sha256:2f5a1e40...` diverged across CI AWS `Intel Xeon 6975P-C` (`50406734241`, `96a9d22b...`, frame0 `102.176224`) vs CI Azure `AMD EPYC 9V74` (`50410302272`, `2c0e6bd6...`, frame0 `102.177429`); local WSL2 `AMD Ryzen 7 5800X` build of `ad23d0a` matched CI Azure AMD bit-for-bit (`compare_runs() == ()`).
- Added proposed ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md) (D9c options); kept `H2` open in `docs/work-graph.json` pending public GHCR visibility for exact-digest local pull. 507 tests, 100.00% coverage, `ruff`/`mypy` clean.

### 2026-12-18 — `ONEDNN_MAX_CPU_ISA=AVX2` fix & CI hardening (`#25`, `#26`)

- Merged `#25` (`f99204b`): added `ONEDNN_MAX_CPU_ISA=AVX2` in `Dockerfile` + comment-stripped pin assertion in `tests/test_persist.py`, `persist-credentials: false` across all CI checkouts, weekly grouped `.github/dependabot.yml` (`github-actions`, 7d cooldown), and `container` `timeout-minutes: 45`.
- Verified 3/3 green on `Intel(R) Xeon(R) 6975P-C` (`50406734241`, 18m11s) and `AMD EPYC 9V74` (`50410302272`, 23m40s); 507 unit tests at 100.00% coverage.
