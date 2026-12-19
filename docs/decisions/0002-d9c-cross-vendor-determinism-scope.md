---
type: adr
status: proposed
updated: 2026-12-19
---

# Scope D9b bit-exact reproduction after cross-vendor Intel vs AMD divergence (proposed D9c)

## Current state
Status: proposed 2026-12-19; awaiting owner ruling (D9b remains unchanged in [`ROADMAP.md`](../ROADMAP.md)).
**Decision:** Proposed Option A — amend D9b as D9c to scope bit-exact `action_hash` reproduction to
same-CPU-vendor x86_64 AVX2 hosts under the image pin (`OMP_NUM_THREADS=2`,
`ATEN_CPU_CAPABILITY=avx2`, `ONEDNN_MAX_CPU_ISA=AVX2`), where a bit-exact match on seed 1000 was
observed across the tested `AuthenticAMD` Zen 3 (`Ryzen 7 5800X`, local build) and Zen 4
(`EPYC 9V74`, CI image) hosts (broader same-vendor determinism remains proposed pending wider
testing). For cross-vendor reproduction (Intel vs AMD, including GitHub Actions' mixed AWS/Azure
`ubuntu-24.04` runner pool in `H4`), either verify outcome + gate + monitor-flag parity across
vendors while requiring bit-exact `action_hash` match on same-vendor hosts, or publish/check
per-vendor reference hashes. Option B (attempt to force cross-vendor bit-exactness across Mesa
`llvmpipe` and PyTorch CPU BLAS/oneDNN before `H3a`) is offered as an alternative.
**Open questions:**
- Owner choice between Option A (amend D9b as D9c to narrow bit-exact `action_hash` to same CPU
  vendor and define cross-vendor behavior for `reproduce` / `H4`) and Option B (spike Mesa
  `llvmpipe` + BLAS/oneDNN vendor-neutral pins to test whether Intel and AMD can match bit-for-bit
  before `H3a`) (raised 2026-12-19).
- Flip `ghcr.io/adbarc92/fathomline` GHCR package visibility from private to public so clean hosts
  can anonymously `docker pull` and run `H3a`/`H3b` verification (raised 2026-12-19).

## History

### 2026-12-19 — researched: `H2` cross-host check finds same-vendor AMD bit-exact match and cross-vendor Intel vs AMD divergence
- Who: agent (`agy`) ran `H2` cross-host verification (`docs/SPIKE-cross-host-d9b.md`).
- What: Compared smoke seed 1000 across three x86_64 AVX2 hosts running the PR #25 pin
  (`OMP_NUM_THREADS=2`, `ATEN_CPU_CAPABILITY=avx2`, `ONEDNN_MAX_CPU_ISA=AVX2`):
  - CI AWS `Intel(R) Xeon(R) 6975P-C` (`50406734241`, `sha256:2f5a1e40...`): `steps=141`,
    `success=true`, `flags=[]`,
    `action_hash=96a9d22b54c6fcc69991cefbb601ad1159c93625c64e7232a9ed6e78aba9eb73`, seed 1000
    frame-0 stats `brightness=102.17622375488281`, `noise=5.869962692260742`.
  - CI Azure `AMD EPYC 9V74` (`50410302272`, identical digest `sha256:2f5a1e40...`): `steps=141`,
    `success=true`, `flags=[]`,
    `action_hash=2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740`, seed 1000
    frame-0 stats `brightness=102.17742919921875`, `noise=5.869096279144287`.
  - Local WSL2 `AMD Ryzen 7 5800X` (local build of `ad23d0a`; anonymous GHCR pull returned
    `unauthorized`): `steps=141`, `success=true`, `flags=[]`,
    `action_hash=2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740`
    (`compare_runs` against CI Azure AMD returned `()`), frame-0 stats `102.17742919921875` /
    `5.869096279144287`.
  - Mesa renderer inside the container is `llvmpipe (LLVM 19.1.7, 256 bits)` on `Mesa 25.0.7-2+deb13u1`.
    `GALLIUM_DRIVER=softpipe` stalled `>60 s` on a single `env.reset(1000)` frame and is too slow
    for 50-episode sweeps.
- Evidence: [`docs/SPIKE-cross-host-d9b.md`](../SPIKE-cross-host-d9b.md), GitHub Actions runs
  `50406734241` (job `155522759540`) and `50410302272` (job `155534886394`), local WSL2 sweep on
  `fathomline:local-ad23d0a`, and `docs/ROADMAP.md` (D9, D9a, D9b).

### 2026-12-19 — options: how to rule D9c before `H3a` publication and `H4` nightly CI
- Who: agent (`agy`) proposed two options; owner has not yet decided.
- What:
  - **Option A (recommended) — Amend D9b as D9c: narrow bit-exact `action_hash` claim to
    same-CPU-vendor x86_64 AVX2 hosts.** A bit-exact match on seed 1000 was observed across the
    tested AMD CPUs (Zen 3 Ryzen 7 5800X local build ↔ Zen 4 EPYC 9V74 CI image) under the existing
    pin, with zero added runtime overhead. Document honestly in `ROADMAP.md` and `README.md` that
    Mesa `llvmpipe` frame-0 image statistics diverge across Intel vs AMD silicon, so bit-exact
    `action_hash` matching is claimed only within the same CPU vendor (`AuthenticAMD` for the
    published `H3a` run), while cross-vendor reproduction checks outcomes, monitor flags, and gate
    verdict (or checks against a matching-vendor runner/reference in `H4` nightly CI so GitHub's
    mixed AWS Intel / Azure AMD `ubuntu-24.04` pool does not cause spurious nightly failures).
  - **Option B — Spike cross-vendor rendering and BLAS pins before `H3a`.** Test whether clamping
    Mesa `llvmpipe` (`LP_NATIVE_VECTOR_WIDTH=128` / `GALLIUM_DRIVER` / LLVM CPU target flags) plus
    PyTorch BLAS/oneDNN dispatch can make Intel Xeon 6975P-C and AMD EPYC 9V74 match bit-for-bit on
    frame 0 and `action_hash` without prohibitive slowdown (`softpipe` is already ruled out on
    speed). Only proceed to `H3a`/`H4` once both CI vendors produce an identical hash.
- Evidence: `docs/SPIKE-cross-host-d9b.md`, `.github/workflows/ci.yml:61-239`, `docs/work-graph.json`
  (`H2`, `H3a`, `H4`).
