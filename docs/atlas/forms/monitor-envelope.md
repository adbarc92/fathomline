---
form: monitor-envelope
owner: alex
status: active
globs: ["src/fathomline/monitors/**", "src/fathomline/adapters/lerobot/pins.py"]
level: E1
last-drill: never
---

## Purpose
Enforce D10 runtime out-of-envelope monitors and D9b/D11 pinned artifact integrity so out-of-envelope steps or drifted snapshots never pass as clean measurements.

## Interface
See map modules `monitors` and `adapters`.
Entry points: `MonitorSuite`, `ActionBound`, `FrameBand`, `InstructionSet`, `Provenance`, `pins.verify`.

## Invariants
I1: `MonitorSuite` rejects empty suites, duplicate monitor names, and any `Flag` with mismatched `monitor` or `step` (`MonitorContractError`).
I2: `ActionBound` and `FrameBand` flag `NaN` and `+/-inf` and raise `ValueError` on missing dimensions or statistics; `InstructionSet` exact-matches without normalization.
I3: `pins.tree_digest` hashes every non-`.cache` file sorted by POSIX path string and refuses empty directories or digest mismatches (`DigestMismatch`).

## Hidden decisions
<!-- UNVERIFIED -->
- `ActionBound` uses `not (-limit <= x <= limit)` rather than `abs(x) > limit` so `NaN` always trips the flag.
- `adapters/lerobot/pins.py` stays stdlib-only so unit tests verify pin invariants on non-Linux hosts without `torch` or `lerobot` (D11).

## Hazards
<!-- UNVERIFIED -->
- Comparing `x > limit` or `x < low` silently passes `NaN` because all ordered comparisons with `NaN` evaluate to `False`.

## Gates
| ID | Guards | Mode |
|----|--------|------|
| monitor-envelope.G1 | I1, I2, I3 | shadow |

## Unenforced
None.

## Decisions
- [0003 Monitor Envelope Form](../decisions/0003-monitor-envelope.md)
