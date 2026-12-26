"""Offline cryptographic assurance evidence bundles (`assurance-evidence/v1`).

Pure-stdlib content-addressed evidence contract shared across Fathomline and
Vedette (ADR 0035 Engine D): canonical JSON, SHA-256 event hash chain,
artifact digest manifest, fail-closed verdict consistency, and offline verification.
"""

from __future__ import annotations

from fathomline.evidence.bundle import (
    BUNDLE_SCHEMA_VERSION,
    EVENT_CHAIN_ALGORITHM,
    EVIDENCE_CONTRACT,
    MANIFEST_FILENAME,
    REPORT_FILENAME,
    EvidenceError,
    VerificationResult,
    build_evidence_bundle,
    canonical_json,
    compute_event_chain,
    sign_manifest_digest,
    verify_evidence_bundle,
    verify_evidence_manifest,
)

__all__ = [
    "BUNDLE_SCHEMA_VERSION",
    "EVENT_CHAIN_ALGORITHM",
    "EVIDENCE_CONTRACT",
    "MANIFEST_FILENAME",
    "REPORT_FILENAME",
    "EvidenceError",
    "VerificationResult",
    "build_evidence_bundle",
    "canonical_json",
    "compute_event_chain",
    "sign_manifest_digest",
    "verify_evidence_bundle",
    "verify_evidence_manifest",
]
