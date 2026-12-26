---
stage: Build
readiness: "PRs #1–#27 on main; Surge AB3 (`feat/surge-ab3-assurance-v2` off `feat/w3-perf-l4`) adds `assurance-evidence/v1` bundles, adversarial hardening, Atlas Form #4, and perf ratchets; H2/H3a/H4 still wait on public GHCR + D9c"
updated: "2026-12-26"
name: "Fathomline"
base_branch: "main"
test_cmd: "uv run pytest --cov=fathomline --cov-report=term-missing"
---

# Fathomline — STATUS

_Canonical, living status. The **State summary** is rewritten in place each session; the
**Session log** keeps the last 3 entries, newest first. Older logs are frozen in
[`Status-2026-12-15.md`](Status-2026-12-15.md)._

## State summary

**As of 2026-12-26, PRs #1–#27 are on `main`, and Surge Wave AB3 (`feat/surge-ab3-assurance-v2` off `feat/w3-perf-l4` `edf4571`) is local-CI green & pre-reviewed.** It ships the zero-dependency `assurance-evidence/v1` offline evidence bundle builder/verifier (`fathomline bundle` & `fathomline verify-bundle`, byte-interoperable with Vedette), closes adversarial boundary/security gaps (bool/NaN/overflow/symlink/traversal/D6-recomputation verification), adds Atlas v2 Form #4 (`evidence-bundle.md`, ADR `0004`, shadow gate `evidence-bundle.G1`, 4th sabotage fixture), updates `docs/SECURITY.md`, and ratchets `benchmarks/perf_oracle.py` (`evidence_bundle_roundtrip` **286.51 ms**, `Peak 306.0 KiB`, 6/6 PASS). `H2` stays open until GHCR is public for an exact-digest local pull; `H3a`/`H4` wait on `H2` and an owner D9c ruling (ADR `0002`). Plan and rulings: [`ROADMAP.md`](ROADMAP.md).

- **Rulings in force.**
  - D1a (#7): `n_action_steps=10`; clean baseline **47/50** (94%, 95% CP lower bound 0.835).
  - D11: core `dependencies = []` (pure Python stdlib, preserved across `fathomline.evidence`).
  - D14a (#12): first published result gated at **0.9** (deliberate FAIL).
  - D9b (#1): bit-exact x86_64 AVX2 pin — **challenged by `H2`** (proposed D9c in ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md)).

**Next steps** — each points into [`ROADMAP.md`](ROADMAP.md)
1. **Morning sweep (Tier-1 PR):** push `feat/surge-ab3-assurance-v2`, run cross-family `codex` Stage 1 + Stage 2 review + CI (`unit`, `lint`, `container`), and merge ([`PR-READY-surge-ab3-fathomline.md`](./PR-READY-surge-ab3-fathomline.md)).
2. **Owner ruling (D9c, ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md)):** choose Option A (same-CPU-vendor bit-exact `action_hash`; cross-vendor gate/outcome parity) vs Option B (spike vendor-neutral renderer/BLAS pins).
3. **Owner GHCR visibility:** flip `ghcr.io/adbarc92/fathomline` package from private to public, unblocking `H2` exact-digest local pull and `H3a`/`H3b`/`H4`.
4. **Owner decision on ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md)** and `filelock >= 4.3.0` bump in `uv.lock` (`80 -> 50` alerts).

**Known limitations**
- Cross-vendor x86_64 determinism does not hold under D9b (Intel Xeon 6975P-C vs AMD EPYC 9V74 diverge at Mesa `llvmpipe` frame 0; [`SPIKE-cross-host-d9b.md`](SPIKE-cross-host-d9b.md)).
- `nightly.yml` skips with `::notice::` until `H3a` commits a `results/` entry; `ghcr.io/adbarc92/fathomline` is currently private.
- `uv.lock` (Linux-only `--extra lerobot`; core `dependencies = []`): 80 open alerts remain (ADR [`0001`](decisions/0001-lerobot-061-dependency-constraints.md)).

---

## Session log

### 2026-12-26 — Surge Wave AB3 Evidence Contract, Hardening & Perf Ratchet (`feat/surge-ab3-assurance-v2`)
- Shipped pure-stdlib `src/fathomline/evidence/` (`assurance-evidence/v1`, CLI `bundle` & `verify-bundle`, cross-repo Vedette parity), hardened `core`, `persist`, `reproduce`, `report`, `gates`, `monitors`, and `adapters/lerobot/pins.py` against bool/NaN/overflow/symlink/path-traversal/forged-gate attacks, added Atlas v2 Form #4 (`evidence-bundle.md`, `0004-evidence-bundle.md`, `evidence-bundle.G1`, 4th sabotage fixture) + `docs/SECURITY.md`, and added `decode_trajectories=False` + single-pass `struct.Struct.iter_unpack` perf optimizations (`evidence_bundle_roundtrip` `286.51 ms`, `Peak 306.0 KiB`).
- Fresh-context adversarial pre-review surfaced 3 P0, 6 P1, 5 P2 findings; all 14 (+ RFC-3339 `24:00:00Z` sync) fixed and re-verified: **537 tests**, **100.00% line+branch cov** (`2,182/2,182` stmts, `700/700` branches), `ruff check`/`format` 0, `mypy --strict` 0 (59 files), `perf_oracle` 6/6 PASS, Atlas `lint: ok`, 4/4 shadow gates PASS, `parity E0 0.67`, `formchange: ok`.

### 2026-12-19 — `H4` nightly sweep workflow
- Added `.github/workflows/nightly.yml` (`H4` scaffold) + frozen contract tests `tests/test_nightly_workflow.py`. Skips cleanly with `::notice::` until `H3a` commits a result; fails closed on invalid/missing `result_id`.

### 2026-12-19 — `H2` cross-host D9b check & proposed D9c ADR
- Recorded `H2` spike (`SPIKE-cross-host-d9b.md`: Intel Xeon vs AMD EPYC diverge at frame 0; local AMD Ryzen matched CI Azure AMD bit-for-bit) and proposed ADR [`0002`](decisions/0002-d9c-cross-vendor-determinism-scope.md). 507 tests, 100.00% cov, `ruff`/`mypy` clean.
