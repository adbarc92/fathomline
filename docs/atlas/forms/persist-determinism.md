---
form: persist-determinism
owner: alex
status: active
globs: ["src/fathomline/persist/**", "src/fathomline/core/loop.py"]
level: E1
last-drill: never
---

## Purpose
Preserve bit-exact action trajectory hashes, atomic run-directory persistence, and deterministic run comparison across hosts and schema versions.

## Interface
See map modules `persist` and `core`.
Entry points: `write_run`, `read_run`, `compare_runs`, `first_divergence`, `action_hash`.

## Invariants
I1: `action_hash`, `run_episode`, and `_read_trajectory` hash identical length-prefixed little-endian IEEE-754 float64 bytes (`<I` + `<Nd`), preserving NaN sign/payload and `+0.0` vs `-0.0`.
I2: `write_run` refuses existing targets and never promotes a `.partial` staging directory if read-back validation fails.
I3: `tests/fixtures/persist/week2-run` parses unmodified and `first_divergence` distinguishes `+0.0` from `-0.0` and distinct NaN payloads.

## Hidden decisions
<!-- UNVERIFIED -->
- Trajectories are stored as hex-encoded IEEE-754 bytes rather than JSON numbers because JSON collapses `-0.0` and NaN payloads.
- `write_run` validates staging without retaining unpacked float tuples in memory so peak RAM stays bounded on large sweeps.

## Hazards
<!-- UNVERIFIED -->
- Optimizing `first_divergence` with plain `left == right` silently treats `+0.0` and `-0.0` as equal; `0.0 in left` must fall through to packed bytes.
- Bypassing `_encode` when monkeypatched breaks `test_a_directory_that_would_not_read_back_is_never_renamed_into_place`.

## Gates
| ID | Guards | Mode |
|----|--------|------|
| persist-determinism.G1 | I1, I2, I3 | shadow |

## Unenforced
None.

## Decisions
- [0001 Persist Determinism Form](../decisions/0001-persist-determinism.md)
