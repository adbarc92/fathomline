# 0001 Persist Determinism Form

## Status
Accepted (shadow mode, 2026-12-24)

## Context
Trajectory persistence and bitwise float64 comparison underpin Fathomline's `reproduce` contract (D9). A silent codec or comparison bug (such as conflating `+0.0` and `-0.0` or promoting partial staging directories) invalidates determinism proofs without tripping type checks.

## Decision
Adopt `docs/atlas/forms/persist-determinism.md` guarded by shadow gate `persist-determinism.G1`. Sabotage fixture lives in `tests/test_atlas_sabotage.py::test_persist_determinism_gate_catches_signed_zero_sabotage`.

## Alternatives considered
- Relying only on code review for `rundir.py` and `compare.py`: rejected because Wave 3 perf optimizations rewrite the hot codec path.

## Consequences
Shadow gate logs outcomes in CI and commit hooks until ledger evidence supports promotion to block mode by Alex.
