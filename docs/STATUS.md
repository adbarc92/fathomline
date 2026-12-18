---
stage: Build
readiness: "Lanes 0, A–H merged (PRs #1–#25); Node 24 CI + ONEDNN_MAX_CPU_ISA=AVX2 green on AMX Xeon; H2 ready"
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

**As of 2026-12-18, PRs #1–#25 are on `main`. `H1b` is green (`50388635706`, `ghcr.io/adbarc92/fathomline@sha256:33270fbaf4727c6bfa3a369fd37eae2abb97b69c257bbf9ff65f0fe35dfc30d5`, 0.01 frame tolerance). PR #23 (`a8d18c3`) pinned CI actions to Node 24 SHAs (0 annotations) and added proposed ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md). PR #25 (`f99204b`) clamped `ONEDNN_MAX_CPU_ISA=AVX2` (fixing `pack_vnni2` on `Intel Xeon 6975P-C` AMX runners, `50406734241` 3/3 green in 18m11s), hardened checkouts (`persist-credentials: false`), added `.github/dependabot.yml`, and raised `container` timeout to 45m. `H2` is ready. No result is published yet.** Plan and rulings: [`ROADMAP.md`](ROADMAP.md).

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
  - Hardening (`#18`): 60-case suite (`tests/test_codex_edge_cases.py`) and 9 fail-closed gate/persist/report fixes.

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. Run `H2`: pull the pushed `ghcr.io/adbarc92/fathomline:main` digest on a local x86_64 AVX2 host under the D9b pin, compare smoke-set action hashes against CI, and record the outcome in `docs/SPIKE-cross-host-d9b.md`.
2. Lane H / D14a (`H3a`): run the `full` sweep (50 seeds, threshold 0.9 deliberate FAIL), commit under
   `results/`, and verify `docker run … reproduce <result-id>` exits 0.
3. Owner decision pending on ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md) (Option A vs B); on or after **2026-12-22** (30-day supply-chain age gate), upgrade `filelock` to `>=4.3.0` in `uv.lock` to clear 30 of 80 open alerts (`80 -> 50`).

**Known limitations**
- Cross-host determinism under D9b still rests on one host until `H2` compares the CI container against a local x86_64 AVX2 host.
- Dependency hygiene (`uv.lock`, Linux-only `--extra lerobot`; core `dependencies = []`): 80 open alerts remain after `#21`. See proposed ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md): 30 `filelock < 4.3.0` (age-gated until `2026-12-22T02:15:02Z`), 50 capped by D1/D2-pinned `lerobot==0.6.1` (`datasets==4.8.5` for `fsspec`).

---

## Session log

### 2026-12-18 — `ONEDNN_MAX_CPU_ISA=AVX2` fix & CI hardening (`#25`)

- Merged `#25` (`f99204b`): added `ONEDNN_MAX_CPU_ISA=AVX2` in `Dockerfile` + comment-stripped pin assertion in `tests/test_persist.py`, `persist-credentials: false` across all CI checkouts, weekly grouped `.github/dependabot.yml` (`github-actions`, 7d cooldown), and `container` `timeout-minutes: 45`.
- Verified 3/3 green on `Intel(R) Xeon(R) 6975P-C` (`amx_tile: yes`, run `50406734241`, 18m11s, `eval` `steps=141/success=True`, smoke equal, `check_loaded_pipeline.py` ok); 507 unit tests at 100.00% coverage.

### 2026-12-18 — CI Node 24 SHAs & proposed `lerobot==0.6.1` ADR (`#23`, `#24`)

- Merged `#23` (`a8d18c3`): pinned `checkout` `v7.0.1`, `setup-uv` `v10.4.2`, and `login-action` `v4.8.0` to Node 24 SHAs (`50399080602` 3/3 green, `container` 7m50s, 0 annotations); added proposed ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md).
- `uv.lock` untouched (`filelock==4.3.0` age-gated until `2026-12-22T02:15:02Z`). 507 tests, 100% coverage, `ruff`/`mypy` clean.

### 2026-12-18 — `H1b` green, Dependabot `uv.lock` (`#21`), & graph sync (`#19`–`#20`)

- Merged `#19` (`G-GHCR` done), `#20` (`STATUS.md`), and `#21` (`hydra-core 1.3.8`, `opentelemetry 1.45.2`; alerts `82 -> 80`).
- `H1b` green on `main` (`50388635706`, `eval` `steps=151/success=True`, smoke equal, `check_loaded_pipeline.py` 5/5 ok); marked `done` in `docs/work-graph.json`.
