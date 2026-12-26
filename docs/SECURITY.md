# Security & Threat Model — fathomline

Owner: Alex Barclay · Updated: 2026-12-25

## Trust boundaries
- **Persisted run directory & JSON boundary (`read_run`, `report`, `gate`, `reproduce`):** `result.json`, `run.json`, `trajectories/<seed>.json`, `gate.json`, and `tests.lock` are treated as untrusted inputs. Schema version (strict non-bool int), seed uniqueness & integer typing, step bounds, symlink/traversal checks, hex alignment, finite gate numbers, and SHA-256 `action_hash` are verified before any verdict or report is emitted.
- **Offline assurance evidence bundle boundary (`evidence/`, `bundle`, `verify-bundle`):** `assurance-evidence/v1` bundles (`manifest.json` + artifacts) are treated as untrusted cross-repo inputs (Fathomline and Vedette). Strict JSON (`allow_nan=False`), `bundle_sha256`, per-file SHA-256 & sizes, symlink/traversal rejection, zero unindexed files, canonical event hash chain, and fail-closed verdict consistency are verified offline.
- **D10 runtime monitor boundary (`monitors/`):** Policy actions, environment observations, task instructions, and loaded processor pipelines are untrusted runtime signals. Any out-of-envelope step flags the episode and forces the statistical gate to fail closed.
- **D9b/D11 artifact & container boundary (`adapters/lerobot/`, `Dockerfile`):** HuggingFace Hub snapshots and container threading/ISA state are verified against committed revision SHAs, `tree_digest` hashes, and `PINNED_TORCH` (`OMP_NUM_THREADS=2`, `ATEN_CPU_CAPABILITY=avx2`).
- **Core zero-dependency boundary (D11):** `src/fathomline` core (`dependencies = []`) never imports `torch`, `lerobot`, or `huggingface_hub`, and executes zero shell commands or network requests in unit/CLI evaluation paths.

## Assets
- Integrity of the Clopper-Pearson 95% lower-bound PASS/FAIL verdict (D6) and its fail-closed exit codes.
- Bit-exact IEEE-754 action trajectory hashes (`action_hash`, including NaN payloads and `+/-0.0`) and persisted run immutability (no silent overwrites).
- Pinned model/dataset digests (`POLICY`, `VLM`, `LIBERO_ASSETS`) and GHCR image supply chain (`Dockerfile` digest-pinned base images).

## In-scope threats
- **Tampered/truncated run directories, symlink escapes, or duplicate seeds inflating `n`** -> atomic staging write + read-back verification + symlink/traversal refusal + strict non-bool schema typing + SHA-256 `action_hash` + unique-seed enforcement -> `tests/test_persist.py`, `tests/test_fault_injection_and_evidence.py` & Atlas gate `persist-determinism.G1`.
- **Swapped `gate.json` or forged offline evidence bundles** -> content-addressed `assurance-evidence/v1` manifest (`bundle_sha256`), artifact SHA-256 inventory, canonical event chain, and `gate.json`-vs-`result.json` cross-checks -> `tests/test_fault_injection_and_evidence.py` & Atlas gate `evidence-bundle.G1`.
- **Float rounding overstating Clopper-Pearson lower bound (false PASS)** -> `_MARGIN = 1e-9` downward shade + exact rational arithmetic verification -> `tests/test_gates.py` & Atlas gate `statistical-gate.G1`.
- **Silent monitor bypass (`NaN` comparisons, misattributed flags, unmonitored runs)** -> `MonitorSuite` contract checks + NaN-safe closed-interval checks -> `tests/test_monitors.py` & Atlas gate `monitor-envelope.G1`.
- **Markdown injection in report tables** -> `_cell()` escaping of `\`, `|`, and newlines -> `tests/test_report.py`.
- **Unpinned upstream Hub weights or container drift** -> `pins.verify()` + `Dockerfile` D9b env pin check -> `tests/test_lerobot_pins.py`, `tests/test_persist.py`.

## Non-goals
- Hardening against malicious local Python code execution inside a user-supplied custom `Policy` or `Env` plugin (in-process trusted caller).
- Defending against compromised host kernels or malicious PyTorch/CUDA C++ binaries outside pinned image digests.
- Multi-tenant authentication or network API hardening (Fathomline is an offline CLI/container tool).

## Accepted risks
- **Non-fsynced atomic rename in `write_run`** (Owner: Alex Barclay, power-loss truncation is refused fail-closed on subsequent `read_run`).
- **Linux-only `lerobot` extra excluded from unit coverage (`adapters/lerobot/adapter.py`)** (Owner: Alex Barclay, D11; verified by CI container job + `check_loaded_pipeline.py`).

## Security seams & Atlas Forms
- `docs/atlas/forms/persist-determinism.md` — atomic staging, bit-exact float64/NaN round-trip, `action_hash` integrity, and `week2-run` compatibility.
- `docs/atlas/forms/statistical-gate.md` — exact rational Clopper-Pearson bound, D6 95% floor, and fail-closed exit codes.
- `docs/atlas/forms/monitor-envelope.md` — D10 monitor contracts, NaN rejection, pinned Hub artifact digests (`pins.py`), and 100% core coverage.
- `docs/atlas/forms/evidence-bundle.md` — `assurance-evidence/v1` manifest digest, symlink/traversal refusal, event-chain integrity, and Vedette cross-repo interoperability.
