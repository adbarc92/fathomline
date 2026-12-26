---
form: evidence-bundle
owner: alex
status: active
globs: ["src/fathomline/evidence/**"]
level: E0
last-drill: never
---

## Purpose
Guarantee that offline `assurance-evidence/v1` bundles are content-addressed, canonical, symlink-free, fail-closed, and byte-interoperable with Vedette.

## Interface
See map module `evidence`.
Entry points: `build_evidence_bundle`, `verify_evidence_bundle`, `verify_evidence_manifest`, `compute_event_chain`, `sign_manifest_digest`.

## Invariants
I1: Every `manifest.json` passes strict JSON parsing (`allow_nan=False`), closed key validation, and exact SHA-256 `bundle_sha256` verification over canonical sorted JSON.
I2: `verify_evidence_bundle` rejects any symlink, path traversal, artifact SHA-256/size mismatch, unindexed file, event-chain divergence, or contradictory `gate.json`.
I3: A verdict with `passed: true` is refused whenever `admissible` is false, any monitor is flagged, `reasons` is non-empty, or any criterion failed.

## Hidden decisions
<!-- UNVERIFIED -->
- Non-finite episode rewards are captured forensically in the canonical event chain using explicit `{"__non_finite__": ...}` sentinels while forcing `admissible=false` and `passed=false`.
- `assurance-evidence/v1` uses zero third-party dependencies so Fathomline and Vedette verify each other's manifests independently.

## Hazards
<!-- UNVERIFIED -->
- Skipping `bundle_sha256` verification or allowing unindexed files lets a tampered artifact or swapped `gate.json` pass offline review silently.
- Allowing Python `NaN`/`Infinity` tokens in `manifest.json` breaks strict cross-repo JSON portability and comparison monotonicity.

## Gates
| ID | Guards | Mode |
|----|--------|------|
| evidence-bundle.G1 | I1, I2, I3 | shadow |

## Unenforced
None.

## Decisions
- [0004 Evidence Bundle Form](../decisions/0004-evidence-bundle.md)
