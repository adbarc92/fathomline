"""Frozen contract and security tests for `.github/workflows/nightly.yml` (Lane H4)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
NIGHTLY_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "nightly.yml"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _read_nightly() -> str:
    assert NIGHTLY_WORKFLOW.is_file(), "nightly.yml must exist"
    return NIGHTLY_WORKFLOW.read_text(encoding="utf-8")


def test_nightly_triggers_and_concurrency() -> None:
    text = _read_nightly()
    assert re.search(r"^\s{2}schedule:\s*$", text, re.MULTILINE)
    assert re.search(r"^\s{4}-\s+cron:\s*['\"][^'\"]+['\"]\s*$", text, re.MULTILINE)
    assert re.search(r"^\s{2}push:\s*$", text, re.MULTILINE)
    assert re.search(r"^\s{4}branches:\s*\[main\]\s*$", text, re.MULTILINE)
    assert re.search(r"^\s{2}workflow_dispatch:\s*$", text, re.MULTILINE)
    assert re.search(r"^\s{2}cancel-in-progress:\s*false\s*$", text, re.MULTILINE)


def test_nightly_least_privilege_and_sha_pins_match_ci() -> None:
    nightly = _read_nightly()
    ci = CI_WORKFLOW.read_text(encoding="utf-8")

    # Never request packages: write in the nightly verification job.
    assert "packages: write" not in nightly
    assert "packages: read" in nightly
    assert "persist-credentials: false" in nightly

    # Every third-party action is pinned to a full 40-char SHA matching ci.yml.
    nightly_uses = re.findall(r"uses:\s*([^\s#]+)", nightly)
    assert len(nightly_uses) >= 2
    for ref in nightly_uses:
        assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}", ref), (
            f"Unpinned action in nightly.yml: {ref!r}"
        )
        assert ref in ci, f"Action pin {ref!r} does not match ci.yml"


def test_nightly_avoids_direct_input_interpolation_and_checks_d9b_pin() -> None:
    text = _read_nightly()
    for match in re.finditer(r"^\s+run:\s*\|?\s*\n((?:\s{10,}.*\n?)+)", text, re.MULTILINE):
        body = match.group(1)
        assert "${{ inputs." not in body, (
            f"Unsafe direct inputs.* interpolation in run block: {body!r}"
        )

    for pin in (
        "OMP_NUM_THREADS",
        "ATEN_CPU_CAPABILITY",
        "ONEDNN_MAX_CPU_ISA",
        "avx2",
        "AVX2",
    ):
        assert pin in text, f"Missing D9b pin check for {pin!r}"


def test_nightly_runs_full_sweep_compares_results_and_fails_on_flags() -> None:
    text = _read_nightly()
    assert "sweep --seed-set full --run-dir runs/nightly" in text
    assert "compare_runs" in text
    assert "flagged_episodes" in text
    assert "first_divergence" in text
    assert "read_run" in text
    assert "if differences or flagged:" in text
    assert "raise SystemExit(1)" in text
    # Pre-H3a safety: skips cleanly with notice when no results/*/result.json exists.
    assert "No committed results/<result-id>/result.json found yet" in text
    # Explicit invalid/missing or auto-selected result_id fails closed with symlink guards.
    assert 're.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}"' in text
    assert "validate_result_id(requested)" in text
    assert "validate_result_id(selected)" in text
    assert "is_symlink()" in text
    assert "is_relative_to(root_resolved)" in text
    assert "Missing committed result:" in text
    # Never override piped stdin with a heredoc (regression guard from Stage 2 audit).
    assert "| python3 - <<'PY'" not in text
    assert 'json.loads(os.environ["ENV_JSON"])' in text
