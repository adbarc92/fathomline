---
form: statistical-gate
owner: alex
status: active
globs: ["src/fathomline/gates/**"]
level: E1
last-drill: never
---

## Purpose
Keep the D6 Clopper-Pearson statistical pass/fail gate strictly fail-closed so floating-point error, duplicate seeds, or monitor flags never produce a false PASS.

## Interface
See map module `gates`.
Entry points: `clopper_pearson_lower`, `evaluate`, `gates.command.main`.

## Invariants
I1: `clopper_pearson_lower(k, n)` never overstates the exact rational binomial lower bound (`_exact_upper_tail(k, n, Fraction(bound)) <= (1 - confidence) / 2`).
I2: Gate confidence stays fixed at 95% (D6) with no CLI override; `clopper_pearson_lower(0, n) == 0.0` and extreme confidence values near `1.0` stay monotonic without overflow.
I3: Any monitor flag, `episodes < min_episodes`, or unreadable/duplicate-seed result fails closed (`passed=False`, non-zero exit code).

## Hidden decisions
<!-- UNVERIFIED -->
- Implemented on stdlib math (Lentz continued fraction + Wilson-seeded safeguarded Newton) rather than SciPy to keep core `dependencies = []` (D11).
- Downward `_MARGIN = 1e-9` shading ensures rounding error only understates the bound.

## Hazards
<!-- UNVERIFIED -->
- Computing `NormalDist().inv_cdf(1.0 - target)` fails when `confidence = nextafter(1.0, 0.0)` because `1.0 - target` rounds to `1.0`; use `-inv_cdf(target)`.

## Gates
| ID | Guards | Mode |
|----|--------|------|
| statistical-gate.G1 | I1, I2, I3 | shadow |

## Unenforced
None.

## Decisions
- [0002 Statistical Gate Form](../decisions/0002-statistical-gate.md)
