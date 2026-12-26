"""`fathomline reproduce`: re-run a persisted run directory and compare bit-for-bit.

Loads a persisted run directory (`run.json` + `result.json` + `trajectories/`,
and `gate.json` if present), re-runs its declared seed set through the harness
under the fixture's monitors and the D9b determinism pin, and compares the
manifest fields (`policy`, `env`, `max_steps`, `seeds`), per-episode
outcome/metric, action-trajectory hash (locating the first diverging step on
mismatch), monitor flags, and optional gate verdict.

Exit codes:

* 0 — bit-exact match on every episode's metrics, action hash, monitor flags,
  and (when present) gate verdict;
* 1 — the re-run completed, and at least one difference was found;
* 2 — nothing was run: target not found, run directory or gate verdict invalid,
  or torch is not under the determinism pin (D9b);
* 3 — the LeRobot fixture is not installed here (without `--fake`).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from fathomline.core.loop import run_sweep
from fathomline.core.protocols import Env, Monitor, Policy
from fathomline.core.types import RunResult
from fathomline.fakes import FakeEnv, FakePolicy
from fathomline.gates.gate import GateConfig, evaluate
from fathomline.monitors import flagged_episodes
from fathomline.persist.compare import compare_runs, first_divergence
from fathomline.persist.host import capture_host, pin_mismatches
from fathomline.persist.rundir import RunDirError, read_run
from fathomline.report.load import GateVerdict as ReportGateVerdict
from fathomline.report.load import ReportError, load_gate

EXIT_MATCH = 0
EXIT_MISMATCH = 1
EXIT_NOT_RUN = 2
EXIT_FIXTURE_UNAVAILABLE = 3

#: Where published results live when `target` is a result ID (ruling D13).
DEFAULT_RESULTS_DIR = Path("results")

#: Tolerance for comparing `gate.json`'s 4-decimal rounded `lower_bound`.
GATE_LOWER_BOUND_TOLERANCE = 1e-4


@dataclass(frozen=True, slots=True)
class TrajectoryDivergence:
    """First step where a seed's re-run trajectory diverged from the persisted one."""

    seed: int
    step: int
    max_abs_diff: float | None


@dataclass(frozen=True, slots=True)
class GateComparison:
    """Comparison between a persisted `gate.json` verdict and the re-run's gate verdict."""

    published_passed: bool
    rerun_passed: bool
    published_successes: int
    rerun_successes: int
    published_n: int
    rerun_n: int
    published_lower_bound: float
    rerun_lower_bound: float
    threshold: float
    min_n: int
    matched: bool
    differences: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ReproductionReport:
    """Structured result of reproducing one persisted run directory."""

    run_dir: str
    seed_set_name: str
    seeds: tuple[int, ...]
    matched: bool
    flagged: bool
    published_flagged_episodes: int
    rerun_flagged_episodes: int
    differences: tuple[str, ...]
    divergences: tuple[TrajectoryDivergence, ...]
    gate: GateComparison | None


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "target",
        help="path to a persisted run directory, or a result ID under --results-dir",
    )
    parser.add_argument(
        "--results-dir",
        type=Path,
        default=DEFAULT_RESULTS_DIR,
        help=f"directory searched when target is a result ID (default {DEFAULT_RESULTS_DIR})",
    )
    parser.add_argument(
        "--fake",
        action="store_true",
        help="re-run against the built-in deterministic fake fixture instead of LeRobot",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print the structured comparison report as JSON on stdout",
    )


def _resolve_run_dir(target: str, results_dir: Path) -> Path | None:
    if not target:
        return None
    direct = Path(target)
    # Accept an existing non-symlink filesystem path directly; otherwise resolve a
    # single-segment result ID strictly inside `--results-dir`.
    if direct.exists() and not direct.is_symlink():
        return direct
    if (
        "/" in target
        or "\\" in target
        or ":" in target
        or target in (".", "..")
        or Path(target).is_absolute()
    ):
        return None
    by_id = results_dir / target
    if by_id.is_symlink() or not by_id.exists():
        return None
    try:
        by_id.resolve().relative_to(results_dir.resolve())
    except ValueError:  # pragma: no cover - defense in depth after segment/symlink check
        return None
    return by_id


def _compare_gate(
    published: ReportGateVerdict, rerun: RunResult, config: GateConfig
) -> GateComparison:
    actual = evaluate(rerun, config)
    diffs: list[str] = []
    if published.passed != actual.passed:
        diffs.append(f"gate passed: {published.passed!r} != {actual.passed!r}")
    if published.successes != actual.successes:
        diffs.append(f"gate successes: {published.successes} != {actual.successes}")
    if published.n != actual.episodes:
        diffs.append(f"gate n: {published.n} != {actual.episodes}")
    if abs(published.lower_bound - actual.lower_bound) > GATE_LOWER_BOUND_TOLERANCE:
        diffs.append(f"gate lower_bound: {published.lower_bound:.4f} != {actual.lower_bound:.4f}")
    return GateComparison(
        published_passed=published.passed,
        rerun_passed=actual.passed,
        published_successes=published.successes,
        rerun_successes=actual.successes,
        published_n=published.n,
        rerun_n=actual.episodes,
        published_lower_bound=published.lower_bound,
        rerun_lower_bound=actual.lower_bound,
        threshold=published.threshold,
        min_n=published.min_n,
        matched=not diffs,
        differences=tuple(diffs),
    )


def _format_text(report: ReproductionReport) -> str:
    n = len(report.seeds)
    if report.matched:
        lines = [
            f"reproduce MATCH: {report.seed_set_name} ({n} episodes matched bit-for-bit)",
        ]
    else:
        total_diffs = len(report.differences) + (
            len(report.gate.differences) if report.gate is not None else 0
        )
        lines = [
            f"reproduce MISMATCH: {report.seed_set_name} "
            f"({total_diffs} difference(s) across {n} episodes)",
        ]
    if report.flagged:
        lines.append(
            f"  FLAGGED: published {report.published_flagged_episodes}/{n}, "
            f"rerun {report.rerun_flagged_episodes}/{n} episode(s) carry monitor flags"
        )
    if report.gate is not None:
        pub_label = "PASS" if report.gate.published_passed else "FAIL"
        rerun_label = "PASS" if report.gate.rerun_passed else "FAIL"
        status = "MATCH" if report.gate.matched else "MISMATCH"
        lines.append(f"  gate: {status} (published={pub_label}, rerun={rerun_label})")
    for diff in report.differences:
        lines.append(f"  - {diff}")
    for div in report.divergences:
        detail = (
            f"max_abs_diff={div.max_abs_diff:g}"
            if div.max_abs_diff is not None
            else "length mismatch"
        )
        lines.append(
            f"  - seed {div.seed}: trajectory first diverges at step {div.step} ({detail})"
        )
    if report.gate is not None:
        for diff in report.gate.differences:
            lines.append(f"  - {diff}")
    return "\n".join(lines)


def run(
    args: argparse.Namespace,
    *,
    fixture_installed: Callable[[], bool],
    load_fixture: Callable[[], tuple[Env, Policy, int]],
    load_monitors: Callable[[Env, Policy], Sequence[Monitor]],
) -> int:
    run_dir = _resolve_run_dir(args.target, args.results_dir)
    if run_dir is None:
        print(
            f"fathomline reproduce: run directory or result ID not found: {args.target}",
            file=sys.stderr,
        )
        return EXIT_NOT_RUN

    try:
        published = read_run(run_dir)
    except RunDirError as exc:
        print(f"fathomline reproduce: {exc}", file=sys.stderr)
        return EXIT_NOT_RUN

    gate_spec: tuple[ReportGateVerdict, GateConfig] | None = None
    try:
        published_gate = load_gate(run_dir)
    except ReportError as exc:
        print(f"fathomline reproduce: {exc}", file=sys.stderr)
        return EXIT_NOT_RUN
    if published_gate is not None:
        try:
            gate_config = GateConfig(
                threshold=published_gate.threshold,
                min_episodes=published_gate.min_n,
                confidence=published_gate.confidence,
            )
        except ValueError as exc:
            print(
                f"fathomline reproduce: invalid gate verdict in {run_dir}: {exc}",
                file=sys.stderr,
            )
            return EXIT_NOT_RUN
        gate_spec = (published_gate, gate_config)

    if args.fake:
        env: Env = FakeEnv(success_rate=1.0)
        policy: Policy = FakePolicy()
        max_steps = published.result.manifest.max_steps
        monitors: Sequence[Monitor] = ()
    else:
        if not fixture_installed():
            print(
                "fathomline reproduce: the LeRobot fixture is not installed here (no `lerobot`). "
                "It is Linux-only and runs in the container image.",
                file=sys.stderr,
            )
            return EXIT_FIXTURE_UNAVAILABLE
        with contextlib.redirect_stdout(sys.stderr):
            env, policy, max_steps = load_fixture()
            monitors = load_monitors(env, policy)
        host = capture_host()
        if mismatches := pin_mismatches(host):
            print(
                "fathomline reproduce: not run: off the determinism pin (D9b): "
                + "; ".join(mismatches),
                file=sys.stderr,
            )
            return EXIT_NOT_RUN

    with contextlib.redirect_stdout(sys.stderr):
        rerun = run_sweep(
            env,
            policy,
            seeds=published.record.seed_set.seeds,
            max_steps=max_steps,
            monitors=monitors,
        )

    differences = compare_runs(published.result, rerun.result)
    divergences = tuple(
        TrajectoryDivergence(seed=seed, step=div.step, max_abs_diff=div.max_abs_diff)
        for seed, expected_actions, actual_actions in zip(
            published.result.manifest.seeds,
            published.trajectories,
            rerun.trajectories,
            strict=True,
        )
        if (div := first_divergence(expected_actions, actual_actions)) is not None
    )
    gate_comparison = (
        _compare_gate(gate_spec[0], rerun.result, gate_spec[1]) if gate_spec is not None else None
    )
    pub_flagged = len(flagged_episodes(published.result))
    rerun_flagged = len(flagged_episodes(rerun.result))
    flagged = bool(pub_flagged or rerun_flagged)
    matched = not differences and (gate_comparison is None or gate_comparison.matched)
    report = ReproductionReport(
        run_dir=str(run_dir),
        seed_set_name=published.record.seed_set.name,
        seeds=published.record.seed_set.seeds,
        matched=matched,
        flagged=flagged,
        published_flagged_episodes=pub_flagged,
        rerun_flagged_episodes=rerun_flagged,
        differences=differences,
        divergences=divergences,
        gate=gate_comparison,
    )
    if flagged:
        n = len(report.seeds)
        print(
            f"fathomline reproduce: FLAGGED: published {pub_flagged}/{n}, "
            f"rerun {rerun_flagged}/{n} episode(s) raised monitor flags",
            file=sys.stderr,
        )
    if args.as_json:
        print(json.dumps(dataclasses.asdict(report), indent=2))
    else:
        print(_format_text(report))
    return EXIT_MATCH if report.matched else EXIT_MISMATCH
