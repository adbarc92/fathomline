"""Atlas v2 sabotage fixtures: prove every registered gate fails non-zero on a real violation.

Each test copies `src/` + `tests/` into an isolated temp directory, injects a minimal
invariant violation, runs the exact `check` command from `docs/atlas/gates.json`, and
asserts a non-zero exit code.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GATES_PATH = ROOT / "docs" / "atlas" / "gates.json"


def _gate_command(gate_id: str) -> list[str]:
    doc = json.loads(GATES_PATH.read_text(encoding="utf-8"))
    for gate in doc["gates"]:
        if gate["id"] == gate_id:
            parts = shlex.split(gate["check"])
            if parts and parts[0] == "pytest":
                return [sys.executable, "-m", "pytest", *parts[1:]]
            return parts
    raise AssertionError(f"gate {gate_id!r} not found in {GATES_PATH}")


def _stage_copy(tmp_path: Path) -> Path:
    work = tmp_path / "repo"
    shutil.copytree(ROOT / "src", work / "src")
    shutil.copytree(ROOT / "tests", work / "tests")
    shutil.copytree(ROOT / "docs" / "monitor-checks", work / "docs" / "monitor-checks")
    for extra in ("pyproject.toml", "Dockerfile", "tests.lock"):
        shutil.copy2(ROOT / extra, work / extra)
    return work


def _run_gate(work: Path, gate_id: str) -> subprocess.CompletedProcess[str]:
    # Strip parent pytest-cov env vars so sabotage subprocesses do not inherit coverage tracing.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("COV_CORE_", "COVERAGE_"))
    }
    env["PYTHONPATH"] = str(work / "src")
    return subprocess.run(
        _gate_command(gate_id),
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_persist_determinism_gate_catches_signed_zero_sabotage(tmp_path: Path) -> None:
    work = _stage_copy(tmp_path)
    clean = _run_gate(work, "persist-determinism.G1")
    assert clean.returncode == 0, clean.stdout + clean.stderr
    target = work / "src" / "fathomline" / "persist" / "compare.py"
    original = target.read_text(encoding="utf-8")
    sabotaged = original.replace("if left == right and 0.0 not in left:", "if left == right:")
    assert sabotaged != original
    target.write_text(sabotaged, encoding="utf-8")
    proc = _run_gate(work, "persist-determinism.G1")
    assert proc.returncode != 0, proc.stdout + proc.stderr


def test_statistical_gate_catches_overstated_bound_sabotage(tmp_path: Path) -> None:
    work = _stage_copy(tmp_path)
    clean = _run_gate(work, "statistical-gate.G1")
    assert clean.returncode == 0, clean.stdout + clean.stderr
    target = work / "src" / "fathomline" / "gates" / "clopper_pearson.py"
    original = target.read_text(encoding="utf-8")
    sabotaged = original.replace("_MARGIN = 1e-9", "_MARGIN = -1e-3")
    assert sabotaged != original
    target.write_text(sabotaged, encoding="utf-8")
    proc = _run_gate(work, "statistical-gate.G1")
    assert proc.returncode != 0, proc.stdout + proc.stderr


def test_monitor_envelope_gate_catches_nan_bypass_sabotage(tmp_path: Path) -> None:
    work = _stage_copy(tmp_path)
    clean = _run_gate(work, "monitor-envelope.G1")
    assert clean.returncode == 0, clean.stdout + clean.stderr
    target = work / "src" / "fathomline" / "monitors" / "action_bound.py"
    original = target.read_text(encoding="utf-8")
    sabotaged = original.replace(
        "if not neg_limit <= action[dim] <= limit:",
        "if action[dim] > limit or action[dim] < neg_limit:",
    )
    assert sabotaged != original
    target.write_text(sabotaged, encoding="utf-8")
    proc = _run_gate(work, "monitor-envelope.G1")
    assert proc.returncode != 0, proc.stdout + proc.stderr


def test_evidence_bundle_gate_catches_digest_bypass_sabotage(tmp_path: Path) -> None:
    work = _stage_copy(tmp_path)
    clean = _run_gate(work, "evidence-bundle.G1")
    assert clean.returncode == 0, clean.stdout + clean.stderr
    target = work / "src" / "fathomline" / "evidence" / "bundle.py"
    original = target.read_text(encoding="utf-8")
    sabotaged = original.replace("if declared_sha != recomputed:", "if False:")
    assert sabotaged != original
    target.write_text(sabotaged, encoding="utf-8")
    proc = _run_gate(work, "evidence-bundle.G1")
    assert proc.returncode != 0, proc.stdout + proc.stderr
