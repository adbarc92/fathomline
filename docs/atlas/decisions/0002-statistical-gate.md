# 0002 Statistical Gate Form

## Status
Accepted (shadow mode, 2026-12-24)

## Context
D6 requires an exact fail-closed 95% Clopper-Pearson lower bound. Root-finding optimizations (Wilson-seeded Newton-Raphson) can silently overstate the bound or crash on extreme confidence values if unguarded.

## Decision
Adopt `docs/atlas/forms/statistical-gate.md` guarded by shadow gate `statistical-gate.G1`. Sabotage fixture lives in `tests/test_atlas_sabotage.py::test_statistical_gate_catches_overstated_bound_sabotage`.

## Alternatives considered
- Replacing stdlib Clopper-Pearson with SciPy: rejected under D11 (zero core runtime dependencies).

## Consequences
Any change to `src/fathomline/gates/**` triggers `statistical-gate.G1` in shadow mode and requires a decision record if invariants change.
