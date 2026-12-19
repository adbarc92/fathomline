# Spike — D9b cross-host check (CI container vs local x86_64 AVX2) @ 2026-12-19

_Evidence, not a build (`H2`, D9b in [`ROADMAP.md`](ROADMAP.md#decision-register)). Asks one question: under the image's
D9b determinism pin (`OMP_NUM_THREADS=2`, `ATEN_CPU_CAPABILITY=avx2`, `ONEDNN_MAX_CPU_ISA=AVX2`),
do different x86_64 AVX2 hosts produce bit-exact action-trajectory hashes on the `smoke` seed set?
Nothing in `src/` or `Dockerfile` changes here._

## Outcome

- **D9b's broad cross-host claim ("bit-exact reproduction on any x86_64 host with AVX2") is NOT
  supported under the current pin; no cross-vendor x86_64 bit-exact claim is made.**
- **Cross-vendor divergence on the exact same OCI image digest:** Running the identical pushed image
  `ghcr.io/adbarc92/fathomline@sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415`
  on two GitHub Actions `ubuntu-24.04` runners produced **different `action_hash` values** on seed
  1000 (both succeeded at `steps=141`, `max_reward=1.0`, `flags=[]`):
  - AWS `Intel(R) Xeon(R) 6975P-C` (`50406734241`):
    `96a9d22b54c6fcc69991cefbb601ad1159c93625c64e7232a9ed6e78aba9eb73`
  - Azure `AMD EPYC 9V74 80-Core Processor` (`50410302272`):
    `2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740`
- **Earliest observed divergence is in seed 1000's frame-0 image statistics:** In
  `check_loaded_pipeline.py`, seed 1000's rendered first frame already differs between Intel and AMD
  under Mesa `llvmpipe` (`Mesa 25.0.7-2+deb13u1`, `llvmpipe (LLVM 19.1.7, 256 bits)`):
  - Intel Xeon 6975P-C (`50406734241`): `image.brightness = 102.17622375488281`,
    `image.noise = 5.869962692260742`
  - All AMD runs (both post-PR-#25 AMD hosts in the table below — EPYC `avx512f: no` and local
    Ryzen 7 5800X — plus the pre-PR-#25 baseline EPYC runs with `avx512f: yes`):
    `image.brightness = 102.17742919921875`, `image.noise = 5.869096279144287`
  Because frame 0 is fed to SmolVLA at step 0, differing rendered observations enter the policy at
  step 0.
- **Same-vendor cross-host AMD match holds bit-for-bit:** Local WSL2 `AMD Ryzen 7 5800X` (Zen 3,
  16 logical CPUs, `torch.num_interop_threads=16`, built locally from commit `ad23d0a` because
  `ghcr.io/adbarc92/fathomline` is currently private and returns `unauthorized` to anonymous pull)
  matched CI Azure `AMD EPYC 9V74` (`50410302272`, Zen 4, 4 logical CPUs, `num_interop_threads=4`)
  bit-for-bit (`compare_runs(...) == ()`,
  `action_hash = 2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740`).
- **H2 status (partial — exact-digest local pull pending public GHCR):** CI-to-CI cross-vendor
  divergence is established on the identical pushed digest `sha256:2f5a1e40...`, and the local
  Ryzen 7 5800X build from `ad23d0a` matched CI Azure AMD bit-for-bit. Because `H2`'s `done_when`
  explicitly requires running the **same GHCR image digest** on the local host (currently blocked by
  private GHCR visibility returning `unauthorized`), `H2` remains open in `docs/work-graph.json`
  until the owner flips `ghcr.io/adbarc92/fathomline` to public (or grants `read:packages`) and the
  local smoke sweep is re-run against `@sha256:2f5a1e40...`.
- **Next step:** Owner ruling needed on proposed ADR
  [`0002-d9c-cross-vendor-determinism-scope.md`](decisions/0002-d9c-cross-vendor-determinism-scope.md)
  (amend D9b as D9c before `H3a` publishes a result and before `H4` runs nightly on GitHub's mixed
  Intel/AMD `ubuntu-24.04` runner pool), plus flipping `ghcr.io/adbarc92/fathomline` package
  visibility to public to close `H2`'s exact-digest local pull and unblock `H3a`/`H3b` verification.

## Measurements

All post-PR-#25 runs use commit `f99204b` / `ad23d0a` (PR #26 touched only `docs/STATUS.md`, so the
CI container build hit cache and pushed the identical OCI digest), `tests.lock` seed set `smoke`
(`seeds=[1000]`, digest `40510175845988f13f6162ed8526f0b09f73384467fa855e1e79b44a56562a58`), and the
image pin `OMP_NUM_THREADS=2`, `ATEN_CPU_CAPABILITY=avx2`, `ONEDNN_MAX_CPU_ISA=AVX2`.

| Run | Host CPU | Vendor / ISA (`avx2`/`avx512f`/`amx_tile`) | Image | Seed 1000 frame 0 (`brightness`, `noise`) | Seed 1000 metrics | Seed 1000 `action_hash` |
|---|---|---|---|---|---|---|
| CI AWS `50406734241` (job `155522759540`, PR #25 `f99204b`) | `Intel(R) Xeon(R) 6975P-C` | `GenuineIntel` (`yes`/`yes`/`yes`) | `ghcr.io/adbarc92/fathomline@sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415` | `102.17622375488281`, `5.869962692260742` | `steps=141`, `success=true`, `max_reward=1.0`, `flags=[]` | `96a9d22b54c6fcc69991cefbb601ad1159c93625c64e7232a9ed6e78aba9eb73` |
| CI Azure `50410302272` (job `155534886394`, `main` `ad23d0a`) | `AMD EPYC 9V74 80-Core Processor` | `AuthenticAMD` (`yes`/`no`/`no`) | `ghcr.io/adbarc92/fathomline@sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415` | `102.17742919921875`, `5.869096279144287` | `steps=141`, `success=true`, `max_reward=1.0`, `flags=[]` | `2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740` |
| Local WSL2 (`2026-12-19`, built from `ad23d0a`) | `AMD Ryzen 7 5800X 8-Core Processor` | `AuthenticAMD` (`yes`/`no`/`no`) | `fathomline:local-ad23d0a` (`sha256:a742a01287fddc7c028c6f5641b7d80e7ccae640dd455e85b4e2072b698f46d6`) | `102.17742919921875`, `5.869096279144287` | `steps=141`, `success=true`, `max_reward=1.0`, `flags=[]` | `2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740` |

### Pre-PR-#25 baseline note (`ONEDNN_MAX_CPU_ISA` unset)

Two pre-PR-#25 CI runs on `AMD EPYC 9V74` with `avx512f: yes` (`50388635706`, `sha256:33270fba...`,
and `50399080602`, `sha256:8bbcf2b7...`) both produced the exact same frame-0 statistics
(`102.17742919921875`, `5.869096279144287`) as the post-PR-#25 AMD runs, confirming that `avx512f`
exposure did not change Mesa `llvmpipe` frame 0 on AMD EPYC, while clamping `ONEDNN_MAX_CPU_ISA=AVX2`
in PR #25 shifted the AMD trajectory from `steps=151` (`4083aa442973cbfe67cad68863c5c4b83301d353dd22c1f65d47d35e283b93e6`)
to `steps=141` (`2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740`).

### Why the local run used a local build

Anonymous pull of the pushed GHCR digest failed with `unauthorized`:

```text
$ docker pull -q ghcr.io/adbarc92/fathomline@sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415
Error response from daemon: Get "https://ghcr.io/v2/adbarc92/fathomline/manifests/sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415": unauthorized
```

The `ghcr.io/adbarc92/fathomline` package is still private and the local `gh` CLI token has scopes
`gist, read:org, repo, workflow` (no `read:packages`). The local Ryzen 7 5800X run therefore built
`Dockerfile` cleanly from `ad23d0a` (`uv.lock` `--locked`, digest-pinned base images and verified
Hub snapshots). The cross-vendor divergence claim does **not** rely on that local build: CI AWS
(`50406734241`) and CI Azure (`50410302272`) ran the **exact same pushed OCI manifest digest**
`sha256:2f5a1e4079beb1caddf7a96989e7163ac10b3280bb6bab899c5bed45be04f415`.

## `compare_runs` output

Executed locally with `fathomline.persist.compare_runs` against the `result.json` emitted by each
run:

```text
local (Ryzen 7 5800X) vs CI AMD EPYC 9V74 (50410302272): ()
local (Ryzen 7 5800X) vs CI Intel Xeon 6975P-C (50406734241): ("seed 1000: action_hash '96a9d22b54c6fcc69991cefbb601ad1159c93625c64e7232a9ed6e78aba9eb73' != '2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740'",)
CI AMD EPYC 9V74 (50410302272) vs CI Intel Xeon 6975P-C (50406734241): ("seed 1000: action_hash '2c0e6bd61d8ed20a9f1e1d69067a32b6aba0fccfa60e5925d12d938f220ec740' != '96a9d22b54c6fcc69991cefbb601ad1159c93625c64e7232a9ed6e78aba9eb73'",)
```

Note on trajectory `first_divergence`: the CI `container` job prints `run.json` and `result.json`
to the job log rather than uploading `trajectories/1000.json` as an artifact, so the exact scalar
`max_abs_diff` at step 0 between CI Intel and CI AMD was not computed directly. However, because
`check_loaded_pipeline.py` already shows a pixel-level difference in seed 1000's frame 0 before any
policy step executes, the input to SmolVLA diverges at step 0.

## Renderer diagnostic

Inside `fathomline:local-ad23d0a` on Ryzen 7 5800X:

```text
GL_VENDOR: b'Mesa'
GL_RENDERER: b'llvmpipe (LLVM 19.1.7, 256 bits)'
GL_VERSION: b'4.5 (Compatibility Profile) Mesa 25.0.7-2+deb13u1'
```

- Mesa `llvmpipe` JIT-compiles software OpenGL shaders for the host CPU via LLVM. Candidate
  hypotheses for the observed frame-0 difference between Intel Xeon 6975P-C and AMD EPYC 9V74
  (`102.176224` vs `102.177429` mean brightness) include `llvmpipe` vector-width selection on
  AVX-512 Intel vs AMD CPUs and vendor-specific x86 approximate-math instructions
  (`vrcpps`/`vrsqrtps`); the exact internal cause was not isolated in this spike.
- Testing `GALLIUM_DRIVER=softpipe` as an LLVM-free reference software rasterizer stalled for
  `>60 s` on `env.reset(1000)` alone (canceled at 120 s total; `llvmpipe` completes reset + act +
  step + two fault probes in 82 s), making `softpipe` impractical for 141-step episodes across 50
  seeds.
- Even if rendering were pinned to identical pixels, PyTorch's CPU BLAS/oneDNN kernels have not yet
  been proven bit-identical across Intel vs AMD under `ONEDNN_MAX_CPU_ISA=AVX2`.

## Quoted `run.json` host blocks

### 1. CI AWS — `Intel(R) Xeon(R) 6975P-C` (`50406734241`, `pr-25`)

```json
  "host": {
    "platform": "Linux-7.0.0-1018-aws-x86_64-with-glibc2.41",
    "machine": "x86_64",
    "cpu_model": "Intel(R) Xeon(R) 6975P-C",
    "cpu_flags": [
      "amx_bf16", "amx_int8", "amx_tile", "avx", "avx2",
      "avx512_bf16", "avx512_bitalg", "avx512_fp16", "avx512_vbmi2",
      "avx512_vnni", "avx512_vpopcntdq", "avx512bw", "avx512cd",
      "avx512dq", "avx512f", "avx512ifma", "avx512vbmi", "avx512vl",
      "avx_vnni", "f16c", "fma", "sse", "sse2", "sse4_1", "sse4_2", "ssse3"
    ],
    "logical_cpus": 4,
    "usable_cpus": 4,
    "python_version": "3.12.15",
    "threading_env": {
      "OMP_NUM_THREADS": "2",
      "ATEN_CPU_CAPABILITY": "avx2",
      "ONEDNN_MAX_CPU_ISA": "AVX2"
    },
    "torch": {
      "version": "2.11.0+cpu",
      "num_threads": 2,
      "num_interop_threads": 2,
      "cpu_capability": "AVX2"
    }
  }
```

### 2. CI Azure — `AMD EPYC 9V74 80-Core Processor` (`50410302272`, `main`)

```json
  "host": {
    "platform": "Linux-7.0.0-1020-azure-x86_64-with-glibc2.41",
    "machine": "x86_64",
    "cpu_model": "AMD EPYC 9V74 80-Core Processor",
    "cpu_flags": [
      "avx", "avx2", "f16c", "fma",
      "sse", "sse2", "sse4_1", "sse4_2", "sse4a", "ssse3"
    ],
    "logical_cpus": 4,
    "usable_cpus": 4,
    "python_version": "3.12.15",
    "threading_env": {
      "OMP_NUM_THREADS": "2",
      "ATEN_CPU_CAPABILITY": "avx2",
      "ONEDNN_MAX_CPU_ISA": "AVX2"
    },
    "torch": {
      "version": "2.11.0+cpu",
      "num_threads": 2,
      "num_interop_threads": 4,
      "cpu_capability": "AVX2"
    }
  }
```

### 3. Local WSL2 — `AMD Ryzen 7 5800X 8-Core Processor` (`2026-12-19`)

```json
  "host": {
    "platform": "Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.41",
    "machine": "x86_64",
    "cpu_model": "AMD Ryzen 7 5800X 8-Core Processor",
    "cpu_flags": [
      "avx", "avx2", "f16c", "fma",
      "sse", "sse2", "sse4_1", "sse4_2", "sse4a", "ssse3"
    ],
    "logical_cpus": 16,
    "usable_cpus": 16,
    "python_version": "3.12.15",
    "threading_env": {
      "OMP_NUM_THREADS": "2",
      "ATEN_CPU_CAPABILITY": "avx2",
      "ONEDNN_MAX_CPU_ISA": "AVX2"
    },
    "torch": {
      "version": "2.11.0+cpu",
      "num_threads": 2,
      "num_interop_threads": 16,
      "cpu_capability": "AVX2"
    }
  }
```

## Implications for `H3a` and `H4`

1. GitHub Actions `ubuntu-24.04` runners were observed landing on both AWS
   `Intel(R) Xeon(R) 6975P-C` and Azure `AMD EPYC 9V74` hosts (consecutive PRs #25 and #26 hit one
   of each within 25 minutes).
2. Under unamended D9b, a published result recorded on the observed AMD hosts (`2c0e6bd6...`) will
   fail `fathomline reproduce` (exit 1, `action_hash` mismatch) when re-run on the observed Intel
   Xeon 6975P-C runner (`96a9d22b...`), and vice versa — creating a concrete mixed-runner failure
   risk for nightly `H4` runs on `ubuntu-24.04`.
3. Options for amending D9b (proposed D9c) are recorded in
   [`docs/decisions/0002-d9c-cross-vendor-determinism-scope.md`](decisions/0002-d9c-cross-vendor-determinism-scope.md)
   for owner ruling before `H3a` runs the 50-seed sweep (~5.9 hours sequential at ~425 s/episode
   under `OMP_NUM_THREADS=2` on Ryzen 7 5800X).
