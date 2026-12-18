---
type: adr
status: proposed
updated: 2026-12-18
---

# Keep `lerobot==0.6.1` through G0.1 and accept offline-fixture alerts until post-G0.1 re-baseline

## Current state
Status: proposed 2026-12-18; awaiting owner decision (D1/D2 remain unchanged in [`ROADMAP.md`](../ROADMAP.md)).
**Decision:** Proposed Option A — keep D1/D2 pinned at `lerobot[smolvla,libero,evaluation]==0.6.1` through G0.1 (documenting risk acceptance for the 50 upper-bounded alerts strictly at runtime under the documented invocation of the Linux-only `--extra lerobot` container fixture, where core `dependencies = []`, the image sets `HF_HUB_OFFLINE=1` after build, and CI/README invoke Docker with `--network none`), and schedule a surgical `filelock >= 4.3.0` lockfile bump on or after **2026-12-22** (clears 30 alerts once the 30-day supply-chain age gate passes). Option B (amend D1/D2 to `lerobot==0.7.0`, refactor `adapters/lerobot/adapter.py`, re-baseline action hashes and D10/baseline/envelope spikes, and resolve two `depcheck.mjs` licence refusals) is deferred to post-G0.1 unless the owner directs otherwise.
**Open questions:**
- Owner choice between Option A (keep `lerobot==0.6.1` through G0.1, risk-accept the 50 upper-bounded offline-fixture alerts, bump `filelock >= 4.3.0` on or after 2026-12-22) and Option B (amend D1/D2 to `lerobot==0.7.0` before G0.1) (raised 2026-12-18).
- Under Option B (or post-G0.1 upgrade), `supply-chain-check` (`policy.json` `PROPOSED`, `sha256:7529428eb35f`) refuses `pillow@13.0.0` (`MIT-CMU: not on the allow-list`) and `transformers@5.22.0` (unparseable free-text `"Apache 2.0 License"`), and `lerobot==0.7.1` is age-gated until `2027-01-09` (raised 2026-12-18).

## History

### 2026-12-18 — researched: Dependabot alert breakdown and PyPI `lerobot` > `0.6.1` audit
- Who: agent (`agy`) researched at the owner's request (PR #21 follow-up).
- What: After PR #21 (`05842f3`) upgraded `hydra-core` (`1.3.7 -> 1.3.8`) and `opentelemetry-*` (`1.45.1 -> 1.45.2` / `0.66b1 -> 0.66b2`), 80 open Dependabot alerts remain (`5 critical, 27 high, 21 moderate, 27 low`). Core package `dependencies = []` in `pyproject.toml`; all 80 alerts live strictly in the Linux-only `--extra lerobot` container fixture (built online at `Dockerfile:54,67`, then `HF_HUB_OFFLINE=1` at `Dockerfile:70`; CI runs containers with `--network none` at `.github/workflows/ci.yml:183,207,211,230`).
  - **30 alerts — `filelock` locked at `4.2.4`** (`5 medium, 25 low`): 26 alerts require `>= 4.3.0` (`< 4.3.0`), 3 alerts require `>= 4.2.13` (`>= 4.2.1, <= 4.2.12`), and 1 alert is patched in `4.2.12` (`<= 4.2.11`). Thus `4.2.12` leaves 29 open alerts; clearing all 30 requires `filelock >= 4.3.0`. `filelock==4.3.0` was published `2026-11-22T02:15:01Z` (`26.8` days old on `2026-12-18`), so `depcheck.mjs` refuses it until `2026-12-22T02:15:02Z` (30-day age floor).
  - **50 alerts — upper-bounded by `lerobot==0.6.1` and its transitive pin** (`5 critical, 27 high, 16 medium, 2 low`):
    - `Pillow` / `pillow` `12.3.0` (43 alerts: `5 critical, 24 high, 14 medium`; patched in `13.0.0`, published `2026-10-16`): capped by `lerobot==0.6.1` (`Pillow<13.0.0,>=10.0.0`). Note GitHub returns 31 under `Pillow` and 12 under `pillow` (43 total).
    - `setuptools` `81.0.0` (2 alerts: `1 medium, 1 low`; `GHSA-h35f-9h28-mq5c` patched `83.0.0`, `GHSA-xmj3-9gf7-h52w` patched `84.1.0`, published `2026-10-19`): capped by `lerobot==0.6.1` (`setuptools<82.0.0,>=71.0.0`).
    - `transformers` `5.5.4` (2 alerts: `2 high`; `GHSA-xrqw-3rrv-vx5w` patched `5.10.0`, `GHSA-x9r9-c232-4q39` range `>= 4.49.0, <= 5.8.1` with no `first_patched_version` field): capped by `lerobot==0.6.1` (`transformers<5.6.0,>=5.4.0`).
    - `datasets` `4.8.5` (1 alert: `1 medium`; `GHSA-379c-qx7v-6h59` patched `5.0.1`, published `2026-07-28`): capped by `lerobot==0.6.1` (`datasets<5.0.0,>=4.8.0`).
    - `fsspec` `2026.2.0` (1 alert: `1 high`; `GHSA-27vj-qcqg-25rc` patched `2026.6.0`, published `2026-06-16`): capped transitively by `datasets==4.8.5` (`fsspec[http]<=2026.2.0,>=2023.1.0`); `datasets==5.0.1` raises that bound to `<=2026.6.0`.
    - `torch` `2.11.0+cpu` (1 alert: `1 low`; `GHSA-rrmf-rvhw-rf47` patched `2.13.0`, published `2026-07-08`): capped by `lerobot==0.6.1` (`torch<2.12.0,>=2.7`).
  - **Newer PyPI `lerobot` releases:**
    - `lerobot==0.7.0` (published `2026-11-05T17:13:33Z`, `43.2` days old): **PASSES** `depcheck.mjs` pre-add (`0` known in OSV, `Apache-2.0`). Raises bounds to `Pillow<14.0.0`, `setuptools<85.0.0`, `transformers<5.23.0,>=5.22.0`, `datasets<6.0.0`, `fsspec<2027.0.0`, `torch<2.16.0`, `torchvision<0.30.0`, `huggingface-hub<3.0.0,>=1.31.0`, `filelock<5.0.0,>=4.2.1`. However, `v0.7.0` introduces breaking API changes: `lerobot.envs.<sim>` moved to `lerobot.sim.integrations.<sim>` (`LiberoEnv -> LiberoEnvConfig`), `select_action`/`predict_action_chunk` may return a `PolicyOutput` dict instead of a bare tensor, and Linux default `torch` wheels moved to CUDA 13 (requiring re-verification of the `pytorch-cpu` index override). `src/fathomline/adapters/lerobot/adapter.py` lines 29–31 import directly from `lerobot.envs`.
    - `lerobot==0.7.1` (published `2026-12-10T15:58:18Z`, `8.2` days old): **REFUSED** by `depcheck.mjs` age gate until `2027-01-09` (only relaxes `numpy<2.6.0` vs `0.7.0`'s `<2.3.0` among the inspected bounds).
  - **Transitive `depcheck.mjs` pre-add check (`policy.json` `PROPOSED`, `sha256:7529428eb35f`):**
    - PASS: `setuptools@84.1.0` (`60d`, `MIT`), `datasets@5.0.1` (`143.4d`, `Apache-2.0`), `fsspec@2026.6.0` (`185.8d`, `BSD-3-Clause`), `torch@2.13.0` (`163.2d`, allowed SPDX compound). Note: `depcheck.mjs pypi torch==2.13.0` checked PyPI, **not** the explicit CPU wheel index `https://download.pytorch.org/whl/cpu` (`uv.lock:2974`), so that pre-add pass does not cover the CPU wheel artifact.
    - REFUSE: `pillow@13.0.0` (`62.9d`, `0` OSV, **licence fail**: `MIT-CMU: not on the allow-list`), `transformers@5.22.0` (`50.3d`, `0` OSV, **licence fail**: unparseable `"Apache 2.0 License"`), and `filelock@4.3.0` (`26.8d` today, `0` OSV, `MIT`, **age fail** until `2026-12-22`).
- Evidence:
  - `gh api "repos/adbarc92/fathomline/dependabot/alerts?state=open&per_page=100"` (queried `2026-12-18`: 80 open alerts).
  - PyPI JSON API for `lerobot` (`0.6.1`, `0.7.0`, `0.7.1`), `datasets` (`4.8.5`, `5.0.1`), and patched releases listed above.
  - GitHub release notes for `huggingface/lerobot` tag `v0.7.0` (`2026-11-05T17:13:20Z`).
  - `depcheck.mjs pypi <pkg>==<ver>` outputs run `2026-12-18T22:01–22:04Z` against `PROPOSED` policy `sha256:7529428eb35f`.
  - `pyproject.toml:6-21`, `Dockerfile:54,67,70`, `.github/workflows/ci.yml:183,207,211,230`, `src/fathomline/adapters/lerobot/adapter.py:29-31`, `uv.lock:633,791,892,2149,2832,2973-2974,3057` (locked versions only; upper bounds come from PyPI metadata above).

### 2026-12-18 — options: how to address the 80 remaining `--extra lerobot` alerts relative to G0.1
- Who: agent (`agy`) proposed two options; owner has not yet decided.
- What:
  - **Option A (recommended) — Keep `lerobot==0.6.1` through G0.1; schedule `filelock >= 4.3.0` on 2026-12-22.** Leave D1/D2 intact for `H2` (ready on `ghcr.io/adbarc92/fathomline@sha256:33270fbaf4727c6bfa3a369fd37eae2abb97b69c257bbf9ff65f0fe35dfc30d5`) and `H3a`/`G-G01`, preserving the validated `47/50` baseline (`SPIKE-baseline.md`), 290-episode envelope calibration (`SPIKE-envelope.md`), and `check_loaded_pipeline.py` pins. Document risk acceptance for the 50 upper-bounded alerts at runtime under the documented invocation (`--network none` + `HF_HUB_OFFLINE=1`; inputs are simulator frames and hash-pinned Hub snapshots rather than untrusted user files, and core `dependencies = []`). Execute a lockfile-only `filelock >= 4.3.0` bump on or after `2026-12-22T02:15:02Z` (`80 -> 50` alerts). Revisit `lerobot` `0.7.x` in a dedicated post-G0.1 milestone.
  - **Option B — Amend D1/D2 to upgrade to `lerobot==0.7.0` before G0.1.** Unlocks patched versions for all 50 upper-bounded alerts (and clears the remaining 30 via `filelock >= 4.3.0` on or after `2026-12-22`). Costs: amend D1/D2 in `docs/ROADMAP.md`, refactor `src/fathomline/adapters/lerobot/adapter.py` for the `lerobot.sim.integrations` move and `PolicyOutput` API, re-verify `pytorch-cpu` resolution, resolve the `depcheck.mjs` licence refusals for `pillow@13.0.0` (`MIT-CMU`) and `transformers@5.22.0` (`"Apache 2.0 License"`), and re-run `H1b`/`H2` plus re-baseline action hashes, `SPIKE-baseline.md`, `SPIKE-envelope.md`, and `check_loaded_pipeline.py` pins.
- Evidence: Options synthesized from the `2026-12-18` research entry above and `docs/ROADMAP.md` (D1, D1a, D2, D9b, D10, D14a).
