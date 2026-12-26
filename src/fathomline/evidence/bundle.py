"""`assurance-evidence/v1`: offline self-contained assurance bundle builder and verifier.

Zero runtime dependencies (ruling D11). Designed for byte-exact contract parity
between Fathomline (learned policy evaluation) and Vedette (autonomous flight
assurance): either repository's verifier can verify the other's `manifest.json`
without cross-package imports or network access.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import tempfile
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from fathomline import __version__
from fathomline.core.types import EpisodeResult, RunResult
from fathomline.gates.gate import GateConfig, evaluate
from fathomline.persist.rundir import (
    RESULT_FILENAME,
    RUN_FILENAME,
    TRAJECTORIES_DIRNAME,
    RunDirError,
    RunRecord,
    read_run,
)
from fathomline.report.load import (
    GATE_FILENAME,
    GATE_SCHEMA_VERSION,
    ReportError,
    load_gate,
)
from fathomline.report.load import GateVerdict as ReportGateVerdict
from fathomline.report.markdown import render_markdown

EVIDENCE_CONTRACT = "assurance-evidence/v1"
BUNDLE_SCHEMA_VERSION = "1.0.0"
EVENT_CHAIN_ALGORITHM = "sha256-canonical-jsonl-v1"
MANIFEST_FILENAME = "manifest.json"
REPORT_FILENAME = "REPORT.md"
VEDETTE_RUN_LOG_FILENAME = "run.jsonl"

_GATE_LOWER_BOUND_TOL = 1e-4
_ZERO_HASH = "0" * 64
_HEX64_RE = re.compile(r"^[0-9a-f]{64}\Z")
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
_UTC_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d{1,9})?Z\Z")
_VALID_SYSTEMS = frozenset({"fathomline", "vedette"})
_MANIFEST_KEYS = frozenset(
    {
        "contract",
        "bundle_schema_version",
        "run_id",
        "created_at",
        "producer",
        "host",
        "artifacts",
        "event_chain",
        "envelope_monitors",
        "verdict",
        "bundle_sha256",
    }
)
_ARTIFACT_KEYS = frozenset({"role", "path", "sha256", "size_bytes"})
_EVENT_CHAIN_KEYS = frozenset({"algorithm", "count", "root_sha256"})
_MONITOR_SUMMARY_KEYS = frozenset({"flagged_count", "monitors"})
_MONITOR_ENTRY_KEYS = frozenset({"count", "first_ref"})
_VERDICT_KEYS = frozenset({"passed", "admissible", "reasons", "metrics", "criteria"})


class EvidenceError(ValueError):
    """Raised when an assurance evidence bundle cannot be built."""


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """Structured fail-closed outcome of verifying an `assurance-evidence/v1` manifest or bundle."""

    valid: bool
    errors: tuple[str, ...]
    producer_system: str | None
    run_id: str | None
    bundle_sha256: str | None
    passed: bool | None
    admissible: bool | None


def canonical_json(obj: Any) -> str:
    """Deterministic strict ASCII JSON representation (rejects NaN and Infinity)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def compute_event_chain(events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Chained SHA-256 over canonical JSON encodings of ordered events."""
    current = _ZERO_HASH
    count = 0
    for event in events:
        payload = f"{current}\n{canonical_json(event)}".encode()
        current = hashlib.sha256(payload).hexdigest()
        count += 1
    return {
        "algorithm": EVENT_CHAIN_ALGORITHM,
        "count": count,
        "root_sha256": current,
    }


def sign_manifest_digest(manifest: Mapping[str, Any]) -> str:
    """SHA-256 over the canonical JSON of `manifest` excluding `bundle_sha256`."""
    body = {key: value for key, value in manifest.items() if key != "bundle_sha256"}
    return hashlib.sha256(canonical_json(body).encode()).hexdigest()


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_valid_utc_ts(value: object) -> bool:
    if not isinstance(value, str) or _UTC_TS_RE.fullmatch(value) is None:
        return False
    try:
        datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    return True


def _is_safe_rel_path(value: object) -> bool:
    if not isinstance(value, str) or not value or "\x00" in value or "\\" in value or ":" in value:
        return False
    if value.startswith("/") or value.endswith("/") or value == MANIFEST_FILENAME:
        return False
    parts = value.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _is_finite_json_value(value: object) -> bool:
    # Ints are always finite; `math.isfinite` would overflow on one beyond float64 range.
    if value is None or isinstance(value, bool | int | str):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_finite_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(
            isinstance(key, str) and _is_finite_json_value(val) for key, val in value.items()
        )
    return False


def _encode_metric(value: float) -> float | dict[str, str]:
    if math.isfinite(value):
        return value
    return {"__non_finite__": "NaN" if math.isnan(value) else repr(value)}


def _episode_events(result: RunResult) -> tuple[list[dict[str, Any]], bool]:
    """Canonical event list for Fathomline episodes plus whether any non-finite reward occurred."""
    events: list[dict[str, Any]] = []
    has_non_finite = False
    for ep in result.episodes:
        if not (math.isfinite(ep.sum_reward) and math.isfinite(ep.max_reward)):
            has_non_finite = True
        events.append(
            {
                "action_hash": ep.action_hash,
                "flags": [
                    {"monitor": flag.monitor, "reason": flag.reason, "step": flag.step}
                    for flag in ep.flags
                ],
                "max_reward": _encode_metric(ep.max_reward),
                "seed": ep.seed,
                "steps": ep.steps,
                "success": ep.success,
                "sum_reward": _encode_metric(ep.sum_reward),
            }
        )
    return events, has_non_finite


def _summarize_monitors(episodes: tuple[EpisodeResult, ...]) -> dict[str, Any]:
    flagged_count = 0
    monitors: dict[str, dict[str, Any]] = {}
    for ep in episodes:
        if ep.flags:
            flagged_count += 1
        for flag in ep.flags:
            entry = monitors.get(flag.monitor)
            if entry is None:
                monitors[flag.monitor] = {"count": 1, "first_ref": f"{ep.seed}:{flag.step}"}
            else:
                entry["count"] += 1
    return {
        "flagged_count": flagged_count,
        "monitors": {name: monitors[name] for name in sorted(monitors)},
    }


def _run_provenance(record: RunRecord) -> tuple[str, dict[str, Any]]:
    """The manifest's `producer.scenario` and `host`, as `run.json` declares them."""
    host = record.host
    host_document: dict[str, Any] = {
        "platform": host.platform or "unknown",
        "machine": host.machine or "unknown",
        "python_version": host.python_version or "unknown",
        "cpu_model": host.cpu_model,
        "cpu_flags": list(host.cpu_flags),
        "threading_env": dict(host.threading_env),
    }
    return record.seed_set.name, host_document


def _copy_and_hash_artifact(
    src_root: Path, dst_root: Path, rel_posix: str, role: str
) -> dict[str, Any]:
    raw = (src_root / rel_posix).read_bytes()
    (dst_root / rel_posix).write_bytes(raw)
    return {
        "role": role,
        "path": rel_posix,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size_bytes": len(raw),
    }


def _write_and_hash_text(dst_root: Path, rel_posix: str, role: str, text: str) -> dict[str, Any]:
    raw = text.encode("utf-8")
    (dst_root / rel_posix).write_bytes(raw)
    return {
        "role": role,
        "path": rel_posix,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size_bytes": len(raw),
    }


def _gate_document(gate: ReportGateVerdict, confidence: float) -> dict[str, Any]:
    return {
        "schema_version": GATE_SCHEMA_VERSION,
        "passed": gate.passed,
        "successes": gate.successes,
        "n": gate.n,
        "min_n": gate.min_n,
        "threshold": gate.threshold,
        "lower_bound": gate.lower_bound,
        "confidence": confidence,
    }


def _gate_metrics(gate: ReportGateVerdict, confidence: float) -> dict[str, Any]:
    """The `verdict.metrics` entries a gated manifest must carry, exactly as in `gate.json`."""
    return {
        "lower_bound": gate.lower_bound,
        "threshold": gate.threshold,
        "min_episodes": gate.min_n,
        "confidence": confidence,
    }


def _load_gate_config(
    gate_path: Path, gate: ReportGateVerdict, *, require_confidence: bool
) -> GateConfig:
    """The gate configuration `gate` records.

    `load_gate` validates a declared `confidence` and defaults an absent one, so whether
    `gate.json` declares it at all has to be read from the document.
    """
    if require_confidence:
        document = json.loads(gate_path.read_text(encoding="utf-8"))
        if "confidence" not in document:
            raise ValueError("confidence must be a float in (0.0, 1.0), but it is not declared")
    return GateConfig(
        threshold=gate.threshold,
        min_episodes=gate.min_n,
        confidence=gate.confidence,
    )


def _validate_gate_against_result(
    result: RunResult, gate: ReportGateVerdict, gate_path: Path, *, require_confidence: bool
) -> tuple[GateConfig | None, list[str]]:
    """Recompute the D6 Clopper-Pearson verdict and report every discrepancy with `gate`.

    The configuration is None when `gate.json` does not declare a valid one. A run
    directory's `gate.json` may omit `confidence` (the `GateConfig` default then has to
    reproduce its verdict); a bundle's must declare it.
    """
    errors: list[str] = []
    try:
        config = _load_gate_config(gate_path, gate, require_confidence=require_confidence)
    except (OSError, ValueError) as exc:
        return None, [f"gate.json has invalid gate configuration: {exc}"]

    actual = evaluate(result, config)
    if (gate.successes, gate.n) != (actual.successes, actual.episodes):
        errors.append(
            f"gate.json counts {gate.successes}/{gate.n} disagree with result.json "
            f"{actual.successes}/{actual.episodes}"
        )
    if gate.passed != actual.passed:
        errors.append(
            f"gate.json passed={gate.passed} disagrees with recomputed D6 verdict {actual.passed}"
        )
    if abs(gate.lower_bound - actual.lower_bound) > _GATE_LOWER_BOUND_TOL:
        errors.append(
            f"gate.json lower_bound {gate.lower_bound:.4f} disagrees with recomputed "
            f"{actual.lower_bound:.4f}"
        )
    # A bound within tolerance can still sit on the other side of the threshold, so the
    # recorded numbers must support the recorded verdict too. A flag fails any bound.
    flagged = any(ep.flags for ep in result.episodes)
    supported = gate.lower_bound >= gate.threshold and gate.n >= gate.min_n and not flagged
    if gate.passed != supported:
        errors.append(
            f"gate.json passed={gate.passed} contradicts its recorded lower_bound "
            f"{gate.lower_bound!r}, threshold {gate.threshold!r}, n {gate.n}, min_n {gate.min_n} "
            f"(run flagged: {flagged})"
        )
    return config, errors


def build_evidence_bundle(
    run_dir: Path,
    bundle_dir: Path,
    *,
    run_id: str | None = None,
    gate_config: GateConfig | None = None,
    git_sha: str | None = None,
    created_at: str | None = None,
) -> Path:
    """Build an atomic, offline-verifiable `assurance-evidence/v1` bundle from a persisted run."""
    if not bundle_dir.name or bundle_dir.name in (".", ".."):
        raise EvidenceError(f"bundle_dir must have a valid directory name, got {bundle_dir!r}")
    if bundle_dir.is_symlink() or bundle_dir.exists():
        raise EvidenceError(f"{bundle_dir} already exists; an evidence bundle is never overwritten")

    resolved_run_id = run_id if run_id is not None else run_dir.name
    if not _RUN_ID_RE.fullmatch(resolved_run_id):
        raise EvidenceError(f"invalid run_id {resolved_run_id!r}")

    timestamp = (
        created_at
        if created_at is not None
        else datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    )
    if not _is_valid_utc_ts(timestamp):
        raise EvidenceError(f"created_at must be ISO-8601 UTC ending in 'Z', got {timestamp!r}")
    if git_sha is not None and not _is_non_empty_str(git_sha):
        raise EvidenceError(f"git_sha must be a non-empty string or None, got {git_sha!r}")

    try:
        persisted = read_run(run_dir, decode_trajectories=False)
    except RunDirError as exc:
        raise EvidenceError(str(exc)) from exc

    existing_gate: ReportGateVerdict | None = None
    if gate_config is None:
        try:
            existing_gate = load_gate(run_dir)
        except ReportError as exc:
            raise EvidenceError(str(exc)) from exc

    events, has_non_finite = _episode_events(persisted.result)
    monitor_summary = _summarize_monitors(persisted.result.episodes)
    n_episodes = len(persisted.result.episodes)
    successes = sum(ep.success for ep in persisted.result.episodes)
    flagged_count: int = monitor_summary["flagged_count"]

    reasons: list[str] = []
    admissible = True
    if has_non_finite:
        admissible = False
        reasons.append("non-finite episode reward metric recorded")

    criteria: dict[str, str] = {
        "D10-monitor-envelope": "pass" if flagged_count == 0 else "fail",
    }
    metrics: dict[str, Any] = {
        "episodes": n_episodes,
        "successes": successes,
        "flagged_episodes": flagged_count,
    }
    report_gate: ReportGateVerdict | None = None
    gate_doc: dict[str, Any] | None = None

    if has_non_finite:
        # Forensic capture: never emit a passing gate.json beside an inadmissible NaN/Inf run.
        criteria["D6-statistical-gate"] = "fail"
    elif gate_config is not None:
        evaluated = evaluate(persisted.result, gate_config)
        report_gate = ReportGateVerdict(
            passed=evaluated.passed,
            successes=evaluated.successes,
            n=evaluated.episodes,
            min_n=gate_config.min_episodes,
            threshold=gate_config.threshold,
            lower_bound=evaluated.lower_bound,
            confidence=gate_config.confidence,
        )
        gate_doc = _gate_document(report_gate, gate_config.confidence)
        metrics.update(_gate_metrics(report_gate, gate_config.confidence))
        reasons.extend(evaluated.reasons)
        criteria["D6-statistical-gate"] = "pass" if evaluated.passed else "fail"
    elif existing_gate is not None:
        existing_config, gate_errors = _validate_gate_against_result(
            persisted.result, existing_gate, run_dir / GATE_FILENAME, require_confidence=False
        )
        if existing_config is None or gate_errors:
            raise EvidenceError("; ".join(gate_errors))
        report_gate = existing_gate
        gate_doc = _gate_document(existing_gate, existing_config.confidence)
        metrics.update(_gate_metrics(existing_gate, existing_config.confidence))
        if not existing_gate.passed:
            reasons.append("persisted gate.json failed the D6 statistical gate")
        criteria["D6-statistical-gate"] = "pass" if existing_gate.passed else "fail"
    else:
        # Fail closed: an ungated run never claims overall PASS.
        criteria["D6-statistical-gate"] = "fail"
        reasons.append("D6 statistical gate not evaluated")
        if flagged_count > 0:
            reasons.append(f"flagged: {flagged_count} episode(s) carry monitor flags")

    passed = (
        admissible
        and flagged_count == 0
        and not reasons
        and all(status == "pass" for status in criteria.values())
    )

    source = run_dir.resolve()
    dest = bundle_dir.resolve()
    if source == dest or source in dest.parents or dest in source.parents:
        raise EvidenceError(f"run_dir {run_dir} and bundle_dir {bundle_dir} overlap")

    try:
        bundle_dir.parent.mkdir(parents=True, exist_ok=True)
        staging_root = Path(
            tempfile.mkdtemp(dir=bundle_dir.parent, prefix=f".{bundle_dir.name}.partial-")
        )
    except OSError as exc:
        raise EvidenceError(f"cannot create staging for {bundle_dir}: {exc}") from exc
    # `mkdtemp` directories are mode 0700; the bundle is a child, so it gets the umask's mode.
    staging = staging_root / "bundle"

    try:
        (staging / TRAJECTORIES_DIRNAME).mkdir(parents=True)
        copy_tasks: list[tuple[str, str]] = [
            (RESULT_FILENAME, "result"),
            (RUN_FILENAME, "run-record"),
            *(
                (f"{TRAJECTORIES_DIRNAME}/{ep.seed}.json", "trajectory")
                for ep in persisted.result.episodes
            ),
        ]
        with ThreadPoolExecutor(max_workers=min(8, len(copy_tasks))) as pool:
            artifacts = list(
                pool.map(
                    lambda item: _copy_and_hash_artifact(run_dir, staging, item[0], item[1]),
                    copy_tasks,
                )
            )
        if gate_doc is not None:
            artifacts.append(
                _write_and_hash_text(
                    staging,
                    GATE_FILENAME,
                    "gate-verdict",
                    json.dumps(gate_doc, indent=2, allow_nan=False) + "\n",
                )
            )
        artifacts.append(
            _write_and_hash_text(
                staging,
                REPORT_FILENAME,
                "report",
                render_markdown(persisted.result, report_gate),
            )
        )
        artifacts.sort(key=lambda item: item["path"])

        scenario, host = _run_provenance(persisted.record)
        manifest_body: dict[str, Any] = {
            "contract": EVIDENCE_CONTRACT,
            "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
            "run_id": resolved_run_id,
            "created_at": timestamp,
            "producer": {
                "system": "fathomline",
                "version": __version__,
                "git_sha": git_sha,
                "scenario": scenario,
            },
            "host": host,
            "artifacts": artifacts,
            "event_chain": compute_event_chain(events),
            "envelope_monitors": monitor_summary,
            "verdict": {
                "passed": passed,
                "admissible": admissible,
                "reasons": reasons,
                "metrics": metrics,
                "criteria": criteria,
            },
        }
        manifest = {**manifest_body, "bundle_sha256": sign_manifest_digest(manifest_body)}
        (staging / MANIFEST_FILENAME).write_text(
            canonical_json(manifest) + "\n", encoding="utf-8", newline="\n"
        )
        # The check a recipient runs, on the staged bytes: files, run, gate and manifest.
        verified = verify_evidence_bundle(staging)
        if not verified.valid:
            raise EvidenceError(
                "staged bundle failed self-verification: " + "; ".join(verified.errors)
            )
        os.replace(staging, bundle_dir)
    except EvidenceError:
        raise
    except (OSError, ValueError) as exc:
        raise EvidenceError(f"cannot write evidence bundle {bundle_dir}: {exc}") from exc
    finally:
        # Only ever this invocation's own directory (empty once the bundle is renamed out).
        shutil.rmtree(staging_root, ignore_errors=True)
    return bundle_dir


def _reject_json_constant(name: str) -> NoReturn:
    raise ValueError(f"non-standard JSON constant {name!r} is forbidden")


def verify_evidence_manifest(document: Mapping[str, Any]) -> VerificationResult:
    """Verify an `assurance-evidence/v1` manifest dict fail-closed (Fathomline or Vedette)."""
    # Any field can be nested past the recursion limit, and the finiteness check, the
    # canonical encoding and the `repr` in an error message all recurse into it.
    try:
        return _verify_manifest_fields(document)
    except RecursionError as exc:
        return VerificationResult(
            valid=False,
            errors=(f"manifest is nested too deeply to verify: {exc}",),
            producer_system=None,
            run_id=None,
            bundle_sha256=None,
            passed=None,
            admissible=None,
        )


def _verify_manifest_fields(document: Mapping[str, Any]) -> VerificationResult:
    errors: list[str] = []
    if set(document.keys()) != _MANIFEST_KEYS:
        missing = sorted(_MANIFEST_KEYS - set(document.keys()))
        extra = sorted(set(document.keys()) - _MANIFEST_KEYS)
        errors.append(f"manifest keys mismatch: missing={missing}, unexpected={extra}")

    if document.get("contract") != EVIDENCE_CONTRACT:
        errors.append(f"unsupported contract {document.get('contract')!r}")
    if document.get("bundle_schema_version") != BUNDLE_SCHEMA_VERSION:
        errors.append(
            f"unsupported bundle_schema_version {document.get('bundle_schema_version')!r}"
        )

    run_id = document.get("run_id")
    if not isinstance(run_id, str) or _RUN_ID_RE.fullmatch(run_id) is None:
        errors.append(f"invalid run_id {run_id!r}")
        run_id_out: str | None = None
    else:
        run_id_out = run_id

    if not _is_valid_utc_ts(document.get("created_at")):
        errors.append(f"invalid created_at {document.get('created_at')!r}")

    producer = document.get("producer")
    producer_system: str | None = None
    if not isinstance(producer, Mapping) or set(producer.keys()) != {
        "system",
        "version",
        "git_sha",
        "scenario",
    }:
        errors.append(
            "producer must be an object with exact keys {system, version, git_sha, scenario}"
        )
    else:
        system = producer["system"]
        if not isinstance(system, str) or system not in _VALID_SYSTEMS:
            errors.append(f"unsupported producer.system {system!r}")
        else:
            producer_system = system
        if not _is_non_empty_str(producer["version"]):
            errors.append("producer.version must be a non-empty string")
        if producer["git_sha"] is not None and not _is_non_empty_str(producer["git_sha"]):
            errors.append("producer.git_sha must be null or a non-empty string")
        if not _is_non_empty_str(producer["scenario"]):
            errors.append("producer.scenario must be a non-empty string")

    host = document.get("host")
    if (
        not isinstance(host, Mapping)
        or not all(
            _is_non_empty_str(host.get(key)) for key in ("platform", "machine", "python_version")
        )
        or not _is_finite_json_value(dict(host))
    ):
        errors.append(
            "host must be a finite JSON object declaring non-empty platform, machine, "
            "and python_version strings"
        )

    artifacts = document.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        errors.append("artifacts must be a non-empty list")
    else:
        seen_paths: list[str] = []
        for idx, item in enumerate(artifacts):
            if not isinstance(item, Mapping) or set(item.keys()) != _ARTIFACT_KEYS:
                errors.append(f"artifacts[{idx}] must have exact keys {sorted(_ARTIFACT_KEYS)}")
                continue
            if not _is_non_empty_str(item["role"]):
                errors.append(f"artifacts[{idx}].role must be a non-empty string")
            art_path = item["path"]
            if not _is_safe_rel_path(art_path):
                errors.append(f"artifacts[{idx}].path is unsafe: {art_path!r}")
            else:
                seen_paths.append(art_path)
            sha = item["sha256"]
            if not isinstance(sha, str) or _HEX64_RE.fullmatch(sha) is None:
                errors.append(f"artifacts[{idx}].sha256 must be 64 lowercase hex chars")
            size = item["size_bytes"]
            if not _is_int(size) or size < 0:
                errors.append(f"artifacts[{idx}].size_bytes must be a non-negative integer")
        if seen_paths != sorted(set(seen_paths)):
            errors.append("artifacts paths must be unique and sorted strictly ascending")

    chain = document.get("event_chain")
    if not isinstance(chain, Mapping) or set(chain.keys()) != _EVENT_CHAIN_KEYS:
        errors.append(f"event_chain must have exact keys {sorted(_EVENT_CHAIN_KEYS)}")
    else:
        if chain["algorithm"] != EVENT_CHAIN_ALGORITHM:
            errors.append(f"unsupported event_chain.algorithm {chain['algorithm']!r}")
        count = chain["count"]
        root = chain["root_sha256"]
        if not _is_int(count) or count < 0:
            errors.append("event_chain.count must be a non-negative integer")
        if not isinstance(root, str) or _HEX64_RE.fullmatch(root) is None:
            errors.append("event_chain.root_sha256 must be 64 lowercase hex chars")
        elif _is_int(count) and count == 0 and root != _ZERO_HASH:
            errors.append("event_chain.root_sha256 must be all zeros when count == 0")

    env_mon = document.get("envelope_monitors")
    flagged_count_val: int | None = None
    if not isinstance(env_mon, Mapping) or set(env_mon.keys()) != _MONITOR_SUMMARY_KEYS:
        errors.append("envelope_monitors must have exact keys {flagged_count, monitors}")
    else:
        fc = env_mon["flagged_count"]
        mons = env_mon["monitors"]
        if not _is_int(fc) or fc < 0:
            errors.append("envelope_monitors.flagged_count must be a non-negative integer")
        else:
            flagged_count_val = fc
        if not isinstance(mons, Mapping):
            errors.append("envelope_monitors.monitors must be an object")
        else:
            for name, entry in mons.items():
                if not _is_non_empty_str(name):
                    errors.append("monitor name must be a non-empty string")
                if not isinstance(entry, Mapping) or set(entry.keys()) != _MONITOR_ENTRY_KEYS:
                    errors.append(f"monitor {name!r} entry must have keys {{count, first_ref}}")
                    continue
                if not _is_int(entry["count"]) or entry["count"] < 1:
                    errors.append(f"monitor {name!r} count must be >= 1")
                if not _is_non_empty_str(entry["first_ref"]):
                    errors.append(f"monitor {name!r} first_ref must be a non-empty string")
            if flagged_count_val is not None:
                if flagged_count_val == 0 and mons:
                    errors.append(
                        "envelope_monitors.monitors must be empty when flagged_count == 0"
                    )
                if flagged_count_val > 0 and not mons:
                    errors.append(
                        "envelope_monitors.monitors must be non-empty when flagged_count > 0"
                    )

    verdict = document.get("verdict")
    passed_out: bool | None = None
    admissible_out: bool | None = None
    if not isinstance(verdict, Mapping) or set(verdict.keys()) != _VERDICT_KEYS:
        errors.append(f"verdict must have exact keys {sorted(_VERDICT_KEYS)}")
    else:
        passed_v = verdict["passed"]
        admissible_v = verdict["admissible"]
        reasons_v = verdict["reasons"]
        metrics_v = verdict["metrics"]
        criteria_v = verdict["criteria"]
        if not isinstance(passed_v, bool):
            errors.append("verdict.passed must be a boolean")
        else:
            passed_out = passed_v
        if not isinstance(admissible_v, bool):
            errors.append("verdict.admissible must be a boolean")
        else:
            admissible_out = admissible_v
        if not isinstance(reasons_v, list) or not all(_is_non_empty_str(r) for r in reasons_v):
            errors.append("verdict.reasons must be a list of non-empty strings")
        if not isinstance(metrics_v, Mapping) or not _is_finite_json_value(dict(metrics_v)):
            errors.append("verdict.metrics must be an object of finite JSON values")
        if not isinstance(criteria_v, Mapping) or not all(
            _is_non_empty_str(k) and v in ("pass", "fail") for k, v in criteria_v.items()
        ):
            errors.append("verdict.criteria must map non-empty strings to 'pass' or 'fail'")
        elif passed_out is True:
            if admissible_out is not True:
                errors.append("verdict.passed cannot be true when verdict.admissible is false")
            if flagged_count_val is not None and flagged_count_val > 0:
                errors.append("verdict.passed cannot be true when envelope_monitors are flagged")
            if isinstance(reasons_v, list) and reasons_v:
                errors.append("verdict.passed cannot be true with non-empty verdict.reasons")
            if any(v == "fail" for v in criteria_v.values()):
                errors.append("verdict.passed cannot be true when any criterion failed")

    declared_sha = document.get("bundle_sha256")
    bundle_sha_out: str | None = None
    if not isinstance(declared_sha, str) or _HEX64_RE.fullmatch(declared_sha) is None:
        errors.append("bundle_sha256 must be 64 lowercase hex chars")
    else:
        bundle_sha_out = declared_sha
        if _is_finite_json_value(dict(document)):
            recomputed = sign_manifest_digest(document)
            if declared_sha != recomputed:
                errors.append(
                    f"bundle_sha256 mismatch: declared {declared_sha}, computed {recomputed}"
                )
        else:
            errors.append(
                "manifest contains non-finite or non-JSON values; bundle_sha256 cannot be verified"
            )

    return VerificationResult(
        valid=not errors,
        errors=tuple(errors),
        producer_system=producer_system,
        run_id=run_id_out,
        bundle_sha256=bundle_sha_out,
        passed=passed_out,
        admissible=admissible_out,
    )


def verify_evidence_bundle(bundle_dir: Path) -> VerificationResult:
    """Offline fail-closed verification of a materialized `assurance-evidence/v1` directory."""
    if bundle_dir.is_symlink() or not bundle_dir.is_dir():
        return VerificationResult(
            valid=False,
            errors=(f"{bundle_dir}: must be a real directory (not missing or symlink)",),
            producer_system=None,
            run_id=None,
            bundle_sha256=None,
            passed=None,
            admissible=None,
        )

    actual_files: set[str] = set()
    scan_errors: list[str] = []
    # `os.walk` skips a directory it cannot list unless told otherwise, hiding what is in it.
    walk_errors: list[OSError] = []
    for dirpath, dirnames, filenames in os.walk(bundle_dir, onerror=walk_errors.append):
        current_dir = Path(dirpath)
        for dirname in list(dirnames):
            candidate = current_dir / dirname
            if candidate.is_symlink():
                scan_errors.append(f"symlink directory forbidden in bundle: {candidate}")
                dirnames.remove(dirname)
        for filename in filenames:
            candidate = current_dir / filename
            if candidate.is_symlink():
                scan_errors.append(f"symlink file forbidden in bundle: {candidate}")
                continue
            actual_files.add(candidate.relative_to(bundle_dir).as_posix())
    scan_errors.extend(f"cannot enumerate bundle directory: {exc}" for exc in walk_errors)

    manifest_path = bundle_dir / MANIFEST_FILENAME
    if MANIFEST_FILENAME not in actual_files:
        return VerificationResult(
            valid=False,
            errors=tuple([*scan_errors, f"missing {MANIFEST_FILENAME}"]),
            producer_system=None,
            run_id=None,
            bundle_sha256=None,
            passed=None,
            admissible=None,
        )

    try:
        raw_manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            parse_constant=_reject_json_constant,
        )
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        return VerificationResult(
            valid=False,
            errors=tuple([*scan_errors, f"{MANIFEST_FILENAME}: {exc}"]),
            producer_system=None,
            run_id=None,
            bundle_sha256=None,
            passed=None,
            admissible=None,
        )

    if not isinstance(raw_manifest, dict):
        return VerificationResult(
            valid=False,
            errors=tuple([*scan_errors, f"{MANIFEST_FILENAME}: must be a JSON object"]),
            producer_system=None,
            run_id=None,
            bundle_sha256=None,
            passed=None,
            admissible=None,
        )

    manifest_res = verify_evidence_manifest(raw_manifest)
    errors = [*scan_errors, *manifest_res.errors]

    if not manifest_res.valid:
        return VerificationResult(
            valid=False,
            errors=tuple(errors),
            producer_system=manifest_res.producer_system,
            run_id=manifest_res.run_id,
            bundle_sha256=manifest_res.bundle_sha256,
            passed=manifest_res.passed,
            admissible=manifest_res.admissible,
        )

    indexed_paths: set[str] = set()
    to_check: list[dict[str, Any]] = []
    for art in raw_manifest["artifacts"]:
        rel_path = art["path"]
        indexed_paths.add(rel_path)
        if rel_path not in actual_files:
            errors.append(f"artifact missing on disk: {rel_path}")
        else:
            to_check.append(art)

    def _check_artifact(art: dict[str, Any]) -> list[str]:
        rel_path = art["path"]
        try:
            raw = (bundle_dir / rel_path).read_bytes()
        except OSError as exc:
            return [f"artifact {rel_path} unreadable: {exc}"]
        art_errors: list[str] = []
        if len(raw) != art["size_bytes"]:
            art_errors.append(
                f"artifact {rel_path} size_bytes mismatch: {len(raw)} != {art['size_bytes']}"
            )
        actual_sha = hashlib.sha256(raw).hexdigest()
        if actual_sha != art["sha256"]:
            art_errors.append(
                f"artifact {rel_path} sha256 mismatch: {actual_sha} != {art['sha256']}"
            )
        return art_errors

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(to_check)))) as pool:
        for art_errs in pool.map(_check_artifact, to_check):
            errors.extend(art_errs)

    unindexed = sorted(actual_files - indexed_paths - {MANIFEST_FILENAME})
    if unindexed:
        errors.append(f"unindexed files present in bundle: {unindexed}")

    if not errors and manifest_res.producer_system == "fathomline":
        _verify_fathomline_contents(bundle_dir, raw_manifest, errors)
    elif not errors and manifest_res.producer_system == "vedette":
        _verify_vedette_contents(bundle_dir, raw_manifest, errors)

    return VerificationResult(
        valid=not errors,
        errors=tuple(errors),
        producer_system=manifest_res.producer_system,
        run_id=manifest_res.run_id,
        bundle_sha256=manifest_res.bundle_sha256,
        passed=manifest_res.passed,
        admissible=manifest_res.admissible,
    )


def _parse_jsonl_objects(raw: bytes) -> list[dict[str, Any]]:
    """Strict JSONL: every line is one JSON object; blank lines are refused."""
    text = raw.decode("utf-8")
    # Not `splitlines`, which also splits on U+2028 and others that JSON strings may hold.
    lines = text.removesuffix("\n").split("\n") if text else []
    records: list[dict[str, Any]] = []
    for number, line in enumerate(lines, start=1):
        record = json.loads(line, parse_constant=_reject_json_constant)
        if not isinstance(record, dict):
            raise ValueError(f"line {number} is not a JSON object")
        records.append(record)
    return records


def _verify_vedette_contents(
    bundle_dir: Path, manifest: Mapping[str, Any], errors: list[str]
) -> None:
    if all(art["path"] != VEDETTE_RUN_LOG_FILENAME for art in manifest["artifacts"]):
        errors.append(
            f"vedette bundle has no {VEDETTE_RUN_LOG_FILENAME} artifact to verify event_chain"
        )
        return
    try:
        raw = (bundle_dir / VEDETTE_RUN_LOG_FILENAME).read_bytes()
        recomputed_chain = compute_event_chain(_parse_jsonl_objects(raw))
    except (OSError, ValueError, RecursionError) as exc:
        errors.append(f"{VEDETTE_RUN_LOG_FILENAME} verification failed: {exc}")
        return
    if recomputed_chain != manifest["event_chain"]:
        errors.append(
            f"event_chain mismatch: declared {manifest['event_chain']}, "
            f"recomputed {recomputed_chain}"
        )


def _verify_fathomline_contents(
    bundle_dir: Path, manifest: Mapping[str, Any], errors: list[str]
) -> None:
    try:
        persisted = read_run(bundle_dir, decode_trajectories=False)
    except RunDirError as exc:
        errors.append(f"fathomline run verification failed: {exc}")
        return

    scenario, host = _run_provenance(persisted.record)
    if manifest["producer"]["scenario"] != scenario:
        errors.append(
            f"producer.scenario {manifest['producer']['scenario']!r} disagrees with "
            f"run.json {scenario!r}"
        )
    if manifest["host"] != host:
        errors.append(f"host {manifest['host']!r} disagrees with run.json {host!r}")

    events, has_non_finite = _episode_events(persisted.result)
    recomputed_chain = compute_event_chain(events)
    if recomputed_chain != manifest["event_chain"]:
        errors.append(
            f"event_chain mismatch: declared {manifest['event_chain']}, "
            f"recomputed {recomputed_chain}"
        )

    recomputed_monitors = _summarize_monitors(persisted.result.episodes)
    if recomputed_monitors != manifest["envelope_monitors"]:
        errors.append("envelope_monitors disagrees with result.json flags")

    verdict = manifest["verdict"]
    n_episodes = len(persisted.result.episodes)
    successes = sum(ep.success for ep in persisted.result.episodes)
    flagged_count: int = recomputed_monitors["flagged_count"]
    metrics = verdict["metrics"]
    counts = {"episodes": n_episodes, "successes": successes, "flagged_episodes": flagged_count}
    # `_is_int`: JSON true and false would otherwise equal 1 and 0.
    if any(
        not _is_int(metrics.get(name)) or metrics[name] != expected
        for name, expected in counts.items()
    ):
        errors.append("verdict.metrics counts disagree with result.json")

    expected_d10 = "pass" if flagged_count == 0 else "fail"
    if verdict["criteria"].get("D10-monitor-envelope") != expected_d10:
        errors.append("verdict.criteria['D10-monitor-envelope'] disagrees with monitor flags")

    if has_non_finite and verdict["admissible"] is True:
        errors.append("verdict.admissible cannot be true with non-finite episode rewards")

    try:
        gate = load_gate(bundle_dir)
    except ReportError as exc:
        errors.append(f"gate.json verification failed: {exc}")
        return

    if gate is None:
        if verdict["passed"] is True:
            errors.append("verdict.passed cannot be true without a verified gate.json")
        if verdict["criteria"].get("D6-statistical-gate") == "pass":
            errors.append(
                "verdict.criteria['D6-statistical-gate'] cannot be 'pass' without gate.json"
            )
        return

    config, gate_errors = _validate_gate_against_result(
        persisted.result, gate, bundle_dir / GATE_FILENAME, require_confidence=True
    )
    errors.extend(gate_errors)
    if config is not None:
        for name, expected in _gate_metrics(gate, config.confidence).items():
            declared = metrics.get(name)
            if isinstance(declared, bool) or declared != expected:
                errors.append(
                    f"verdict.metrics[{name!r}] {declared!r} disagrees with gate.json {expected!r}"
                )
    expected_d6 = "pass" if gate.passed and not gate_errors else "fail"
    if verdict["criteria"].get("D6-statistical-gate") != expected_d6:
        errors.append("verdict.criteria['D6-statistical-gate'] disagrees with gate.json verdict")
    if verdict["passed"] is True and not gate.passed:
        errors.append("verdict.passed cannot be true when gate.json failed")
