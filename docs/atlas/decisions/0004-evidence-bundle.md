# 0004 Evidence Bundle Form

## Status
Accepted (shadow mode, 2026-12-25)

## Context
Surge Wave AB3 (ADR 0035 Engine D) bridges Fathomline and Vedette with a shared offline `assurance-evidence/v1` bundle contract. Any silent relaxation of manifest digest checks, fail-closed verdict rules, or artifact inventory verification would allow forged or inconsistent assurance bundles to pass offline audits.

## Decision
Adopt `docs/atlas/forms/evidence-bundle.md` guarded by shadow gate `evidence-bundle.G1`. Sabotage fixture lives in `tests/test_atlas_sabotage.py::test_evidence_bundle_gate_catches_digest_bypass_sabotage`.

## Alternatives considered
- Unversioned informal JSON exports without cryptographic artifact binding: rejected because `gate.json` swaps and silent tampering cannot be caught offline.

## Consequences
Shadow gate runs in CI and commit hooks alongside the three existing Forms, raising Atlas Form coverage across `src/fathomline/evidence/**`.
