---
stage: Build
readiness: "PRs #1–#26 on main; H2 spike recorded (CI Intel↔AMD diverges on same digest; local AMD matched CI AMD); H2 open pending public GHCR pull + D9c"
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

**As of 2026-12-19, PRs #1–#26 are on `main`, `H1b` is green (`50410302272`, `ghcr.io/adbarc92/fathomline@sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415`), and the `H2` spike is recorded ([`SPIKE-cross-host-d9b.md`](SPIKE-cross-host-d9b.md)).** On seed 1000, cross-vendor reproduction diverged on the exact same OCI digest `sha256:2f5a1e40...`: CI AWS `Intel(R) Xeon(R) 6975P-C` (`50406734241`) vs CI Azure `AMD EPYC 9V74` (`50410302272`) gave `96a9d22b...` vs `2c0e6bd6...` (both `steps=141`, `success=True`, `flags=[]`), with earliest observed divergence in frame-0 image statistics under Mesa `llvmpipe` (`brightness 102.176224` vs `102.177429`). A local WSL2 `AMD Ryzen 7 5800X` build of `ad23d0a` (`sha256:a742a012...`) matched CI Azure AMD bit-for-bit (`compare_runs() == ()`), but `H2` stays open in `docs/work-graph.json` until `ghcr.io/adbarc92/fathomline` is made public (anonymous pull returned `unauthorized`) to run the exact GHCR digest locally. Proposed ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md) offers D9c options before `H3a`/`H4`. No result is published yet. Plan and rulings: [`ROADMAP.md`](ROADMAP.md).

- **What exists on `main` (PRs #1–#26).**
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
3. **Lane H / D14a (`H3a` → `H4` → `G-G01`):** after D9c ruling, run the 50-seed `full` sweep (threshold 0.9 deliberate FAIL), commit under `results/` + update `README.md` proving table, then add `.github/workflows/nightly.yml` (`H4`).
4. **Owner decision on ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md)** (Option A vs B); on or after **2026-12-22**, bump `filelock >= 4.3.0` in `uv.lock` (`80 -> 50` alerts).

**Known limitations**
- Cross-vendor x86_64 determinism does not hold under the current D9b pin: Intel Xeon 6975P-C vs AMD EPYC 9V74 diverge at Mesa `llvmpipe` frame 0 (`SPIKE-cross-host-d9b.md`); bit-exact match was observed on seed 1000 across the tested AMD hosts (Ryzen 7 5800X ↔ EPYC 9V74).
- `ghcr.io/adbarc92/fathomline` is currently private (`unauthorized` on anonymous `docker pull`).
- Dependency hygiene (`uv.lock`, Linux-only `--extra lerobot`; core `dependencies = []`): 80 open alerts remain (30 `filelock < 4.3.0` age-gated until `2026-12-22T02:15:02Z`, 50 capped by `lerobot==0.6.1`; ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md)).

---

## Session log

### 2026-12-19 — `H2` cross-host D9b check & proposed D9c ADR

- Recorded `H2` spike ([`SPIKE-cross-host-d9b.md`](SPIKE-cross-host-d9b.md)): identical GHCR digest `sha256:2f5a1e40...` diverged across CI AWS `Intel Xeon 6975P-C` (`50406734241`, `96a9d22b...`, frame0 `102.176224`) vs CI Azure `AMD EPYC 9V74` (`50410302272`, `2c0e6bd6...`, frame0 `102.177429`); local WSL2 `AMD Ryzen 7 5800X` build of `ad23d0a` matched CI Azure AMD bit-for-bit (`compare_runs() == ()`).
- Added proposed ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md) (D9c options); kept `H2` open in `docs/work-graph.json` pending public GHCR visibility for exact-digest local pull. 507 tests, 100.00% coverage, `ruff`/`mypy` clean.

### 2026-12-18 — `ONEDNN_MAX_CPU_ISA=AVX2` fix & CI hardening (`#25`, `#26`)

- Merged `#25` (`f99204b`): added `ONEDNN_MAX_CPU_ISA=AVX2` in `Dockerfile` + comment-stripped pin assertion in `tests/test_persist.py`, `persist-credentials: false` across all CI checkouts, weekly grouped `.github/dependabot.yml` (`github-actions`, 7d cooldown), and `container` `timeout-minutes: 45`.
- Verified 3/3 green on `Intel(R) Xeon(R) 6975P-C` (`50406734241`, 18m11s) and `AMD EPYC 9V74` (`50410302272`, 23m40s); 507 unit tests at 100.00% coverage.

### 2026-12-18 — CI Node 24 SHAs & proposed `lerobot==0.6.1` ADR (`#23`, `#24`)

- Merged `#23` (`a8d18c3`): pinned `checkout` `v7.0.1`, `setup-uv` `v10.4.2`, and `login-action` `v4.8.0` to Node 24 SHAs (`50399080602` 3/3 green, `container` 7m50s, 0 annotations); added proposed ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md).
- `uv.lock` untouched (`filelock==4.3.0` age-gated until `2026-12-22T02:15:02Z`). 507 tests, 100% coverage, `ruff`/`mypy` clean.
