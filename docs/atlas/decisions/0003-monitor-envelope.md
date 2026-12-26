# 0003 Monitor Envelope Form

## Status
Accepted (shadow mode, 2026-12-24)

## Context
D10 runtime monitors and D11/D9b pin digests catch silent policy/environment drift. Subtle bugs like `NaN` comparison fallthrough or `.cache` inclusion in `tree_digest` can pass superficial checks while masking invalid evaluations.

## Decision
Adopt `docs/atlas/forms/monitor-envelope.md` guarded by shadow gate `monitor-envelope.G1`. Sabotage fixture lives in `tests/test_atlas_sabotage.py::test_monitor_envelope_gate_catches_nan_bypass_sabotage`.

## Alternatives considered
- Prose-only monitor rules in `CONTRIBUTING.md`: rejected because agents miss subtle `NaN` comparison traps during refactors.

## Consequences
Shadow gate `monitor-envelope.G1` runs the full monitor and pin unit suites on every CI run and commit.
