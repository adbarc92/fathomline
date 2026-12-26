"""Frozen whole-pipeline stress benchmark oracle for fathomline (Wave 2 Neon perf-audit).

Exercises every hot path at 10x-100x production scale with strict correctness
assertions, deterministic inputs, median/p95 wall-clock timing, throughput, and
peak `tracemalloc` memory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from fathomline.core.loop import Sweep, action_hash, run_sweep
from fathomline.core.schema import from_document, to_document
from fathomline.core.types import (
    Action,
    ArtifactRef,
    EpisodeResult,
    Flag,
    Observation,
    RunManifest,
    RunResult,
    Transition,
)
from fathomline.evidence import build_evidence_bundle, verify_evidence_bundle
from fathomline.fakes import FakeEnv, FakePolicy
from fathomline.gates.clopper_pearson import clopper_pearson_lower
from fathomline.gates.gate import GateConfig, evaluate
from fathomline.monitors.action_bound import ActionBound
from fathomline.monitors.envelope import (
    ARM_ACTION_LIMIT,
    LIBERO_ARM_DIMS,
    LIBERO_FRAME_BANDS,
    LIBERO_INSTRUCTIONS,
    LIBERO_LOADED_PIPELINE,
)
from fathomline.monitors.framework import MonitorSuite
from fathomline.monitors.instruction import InstructionSet
from fathomline.monitors.observation_shift import FrameBand
from fathomline.monitors.provenance import Provenance
from fathomline.persist.compare import compare_runs, first_divergence
from fathomline.persist.host import Host
from fathomline.persist.lock import SeedSet, load_lock, seed_digest
from fathomline.persist.rundir import read_run, write_run
from fathomline.report.markdown import render_markdown

# Regression ceilings (median ms) — ratcheted ~2.5x-3x above verified Wave 3 post-audit floor.
CEILINGS_MS: dict[str, float] = {
    "clopper_pearson_scale": 8.0,
    "sweep_unique_seeds_scale": 90.0,
    "monitored_sweep_hotloop": 650.0,
    "schema_and_persist_roundtrip": 1_100.0,
    "report_and_gate_pipeline": 14.0,
    "evidence_bundle_roundtrip": 2_400.0,
}

CEILINGS_PEAK_KIB: dict[str, float] = {
    "clopper_pearson_scale": 16.0,
    "sweep_unique_seeds_scale": 3_000.0,
    "monitored_sweep_hotloop": 28_000.0,
    "schema_and_persist_roundtrip": 16_000.0,
    "report_and_gate_pipeline": 1_200.0,
    "evidence_bundle_roundtrip": 16_000.0,
}


class _BenchEnv:
    """Deterministic 7-DoF LIBERO-shaped environment for hot-loop benchmarking."""

    ref = ArtifactRef(name="bench-libero-env", revision="perf-v1")

    def __init__(self, horizon: int) -> None:
        self._horizon = horizon
        self._step = 0
        self._seed = 0
        self._task = next(iter(LIBERO_INSTRUCTIONS))

    def reset(self, seed: int) -> Observation:
        self._seed = seed
        self._step = 0
        return {"task": self._task, "state": float(seed % 100) * 0.01}

    def step(self, action: Action) -> Transition:
        self._step += 1
        done = self._step >= self._horizon
        reward = 1.0 if done else -0.001 * abs(action[0])
        return Transition(
            observation={"task": self._task, "state": action[0]},
            reward=reward,
            done=done,
            success=done and (self._seed % 5 != 0),
        )


class _BenchPolicy:
    """Deterministic 7-DoF policy returning LIBERO-shaped actions."""

    ref = ArtifactRef(name="bench-smolvla-policy", revision="perf-v1")

    def __init__(self) -> None:
        self._seed = 0
        self._step = 0

    def reset(self, seed: int) -> None:
        self._seed = seed
        self._step = 0

    def act(self, observation: Observation) -> Action:
        self._step += 1
        base = ((self._seed + self._step) % 100) * 0.005
        return (
            base,
            -base,
            base * 0.5,
            -base * 0.5,
            base * 0.25,
            -base * 0.25,
            1.0 if self._step % 2 else -1.0,
        )


@dataclass(frozen=True, slots=True)
class BenchResult:
    name: str
    median_ms: float
    p95_ms: float
    throughput: float
    unit: str
    peak_kib: float


def _time_workload(
    name: str,
    fn: Callable[[], None],
    *,
    work_units: float,
    unit: str,
    rounds: int = 5,
) -> BenchResult:
    # Warmup + peak memory measurement
    tracemalloc.start()
    fn()
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    samples_ms: list[float] = []
    for _ in range(rounds):
        t0 = time.perf_counter()
        fn()
        samples_ms.append((time.perf_counter() - t0) * 1000.0)

    samples_ms.sort()
    median_ms = statistics.median(samples_ms)
    p95_idx = min(len(samples_ms) - 1, math.ceil(0.95 * len(samples_ms)) - 1)
    p95_ms = samples_ms[p95_idx]
    throughput = work_units / (median_ms / 1000.0) if median_ms > 0 else float("inf")
    return BenchResult(
        name=name,
        median_ms=median_ms,
        p95_ms=p95_ms,
        throughput=throughput,
        unit=unit,
        peak_kib=peak_bytes / 1024.0,
    )


def _bench_clopper_pearson() -> BenchResult:
    # 10x-100x scale: n=5000 and n=10000 across multiple success rates
    cases = [
        (2_500, 5_000, 0.486044, 0.486055),
        (4_000, 5_000, 0.788630, 0.788645),
        (4_500, 5_000, 0.891340, 0.891355),
        (5_000, 10_000, 0.490150, 0.490165),
        (8_000, 10_000, 0.792020, 0.792035),
        (9_000, 10_000, 0.893950, 0.893965),
        (9_500, 10_000, 0.945540, 0.945555),
        (1, 10_000, 2.5e-6, 2.6e-6),
        (10_000, 10_000, 0.99963, 0.99964),
    ]

    def run() -> None:
        prev = -1.0
        for k, n, lo, hi in cases:
            bound = clopper_pearson_lower(k, n, confidence=0.95)
            assert lo <= bound <= hi, (
                f"clopper_pearson_lower({k}, {n}) = {bound} not in [{lo}, {hi}]"
            )
            if n == 10_000 and k in (5_000, 8_000, 9_000, 9_500):
                assert bound > prev
                prev = bound

    return _time_workload(
        "clopper_pearson_scale",
        run,
        work_units=len(cases),
        unit="evals/s",
        rounds=5,
    )


def _bench_unique_seeds() -> BenchResult:
    # 2,000 unique seeds through run_sweep (horizon=1) + load_lock
    n_seeds = 2_000
    seeds = tuple(range(10_000, 10_000 + n_seeds))
    digest = seed_digest(seeds)
    lock_text = (
        "version = 1\n\n"
        "[seed_sets.scale]\n"
        'description = "2000 unique seeds"\n'
        f"seeds = {list(seeds)!r}\n"
        f'digest = "{digest}"\n'
    )

    with tempfile.TemporaryDirectory() as tmp:
        lock_path = Path(tmp) / "tests.lock"
        lock_path.write_text(lock_text, encoding="utf-8")

        def run() -> None:
            loaded = load_lock(lock_path)
            assert len(loaded["scale"].seeds) == n_seeds
            sweep = run_sweep(
                FakeEnv(success_rate=0.8, horizon=1),
                FakePolicy(),
                seeds=seeds,
                max_steps=1,
            )
            assert len(sweep.result.episodes) == n_seeds
            assert sweep.result.manifest.seeds == seeds

        return _time_workload(
            "sweep_unique_seeds_scale",
            run,
            work_units=n_seeds,
            unit="seeds/s",
            rounds=5,
        )


def _bench_monitored_sweep() -> BenchResult:
    # 200 episodes x 280 steps = 56,000 monitored steps with full D10 MonitorSuite
    n_episodes = 200
    horizon = 280
    seeds = tuple(range(1_000, 1_000 + n_episodes))
    declared_pipeline = dict(LIBERO_LOADED_PIPELINE)
    clean_stats = {"image.brightness": 100.0, "image.noise": 6.0}

    suite = MonitorSuite(
        [
            Provenance(declared=LIBERO_LOADED_PIPELINE, probe=lambda: declared_pipeline),
            ActionBound(limit=ARM_ACTION_LIMIT, dims=LIBERO_ARM_DIMS),
            FrameBand(bands=LIBERO_FRAME_BANDS, extract=lambda _obs: clean_stats),
            InstructionSet(declared=LIBERO_INSTRUCTIONS),
        ]
    )

    expected_first_hash: str | None = None

    def run() -> None:
        nonlocal expected_first_hash
        sweep = run_sweep(
            _BenchEnv(horizon=horizon),
            _BenchPolicy(),
            seeds=seeds,
            max_steps=horizon,
            monitors=(suite,),
        )
        assert len(sweep.result.episodes) == n_episodes
        assert all(ep.steps == horizon for ep in sweep.result.episodes)
        assert all(not ep.flags for ep in sweep.result.episodes)
        first_hash = sweep.result.episodes[0].action_hash
        assert first_hash == action_hash(sweep.trajectories[0])
        if expected_first_hash is None:
            expected_first_hash = first_hash
        else:
            assert first_hash == expected_first_hash

    return _time_workload(
        "monitored_sweep_hotloop",
        run,
        work_units=n_episodes * horizon,
        unit="steps/s",
        rounds=5,
    )


def _bench_schema_and_persist() -> BenchResult:
    # 100 episodes x 280 steps = 28,000 7-DoF actions serialized, written, read back, and compared
    n_episodes = 100
    horizon = 280
    seeds = tuple(range(2_000, 2_000 + n_episodes))
    sweep: Sweep = run_sweep(
        _BenchEnv(horizon=horizon),
        _BenchPolicy(),
        seeds=seeds,
        max_steps=horizon,
    )
    seed_set_obj = SeedSet(name="perf-100", seeds=seeds, description="perf benchmark")
    host = Host(
        platform="bench-platform",
        machine="x86_64",
        cpu_model="bench-cpu",
        cpu_flags=("avx", "avx2"),
        logical_cpus=8,
        usable_cpus=8,
        python_version="3.12.10",
        threading_env={"OMP_NUM_THREADS": "2"},
        torch=None,
    )

    with tempfile.TemporaryDirectory() as tmp:
        counter = 0

        def run() -> None:
            nonlocal counter
            counter += 1
            doc = to_document(sweep.result)
            restored = from_document(doc)
            assert restored == sweep.result

            run_dir = Path(tmp) / f"run-{counter}"
            write_run(
                run_dir,
                sweep,
                seed_set=seed_set_obj,
                host=host,
                started_at="2026-12-20T00:00:00Z",
                argv=("sweep", "--seed-set", "perf-100"),
            )
            persisted = read_run(run_dir)
            assert compare_runs(sweep.result, persisted.result) == ()
            for a, b in zip(sweep.trajectories, persisted.trajectories, strict=True):
                assert first_divergence(a, b) is None

        return _time_workload(
            "schema_and_persist_roundtrip",
            run,
            work_units=n_episodes * horizon,
            unit="actions/s",
            rounds=5,
        )


def _bench_report_and_gate() -> BenchResult:
    # 2,000-episode RunResult through evaluate() + render_markdown()
    n_episodes = 2_000
    seeds = tuple(range(5_000, 5_000 + n_episodes))
    dummy_hash = hashlib.sha256(b"bench").hexdigest()
    episodes = tuple(
        EpisodeResult(
            seed=seed,
            steps=280,
            success=(seed % 10 != 0),
            sum_reward=1.0 if seed % 10 != 0 else -0.25,
            max_reward=1.0 if seed % 10 != 0 else 0.0,
            action_hash=dummy_hash,
            flags=(
                (
                    Flag(
                        monitor="action-bound", step=10, reason="action outside +/-1.1: dim 0 = 1.2"
                    ),
                )
                if seed % 20 == 0
                else ()
            ),
        )
        for seed in seeds
    )
    run_result = RunResult(
        manifest=RunManifest(
            fathomline_version="0.0.1",
            policy=ArtifactRef(name="bench-policy", revision="rev1"),
            env=ArtifactRef(name="bench-env", revision="rev1"),
            seeds=seeds,
            max_steps=280,
            python_version="3.12.10",
            platform="bench-x86_64",
        ),
        episodes=episodes,
    )
    config = GateConfig(threshold=0.85, min_episodes=100)

    def run() -> None:
        verdict = evaluate(run_result, config)
        assert verdict.passed is False  # flagged episodes fail the gate
        assert verdict.successes == 1_800
        assert verdict.flagged_episodes == 100
        assert 0.885 < verdict.lower_bound < 0.887
        md = render_markdown(run_result)
        assert "# Fathomline run report: FLAGGED" in md
        assert "## Episodes" in md

    return _time_workload(
        "report_and_gate_pipeline",
        run,
        work_units=n_episodes,
        unit="episodes/s",
        rounds=5,
    )


def _bench_evidence_bundle() -> BenchResult:
    # 50 episodes x 100 steps packaged into an offline assurance-evidence/v1 bundle and verified
    n_episodes = 50
    horizon = 100
    seeds = tuple(range(3_000, 3_000 + n_episodes))
    sweep: Sweep = run_sweep(
        _BenchEnv(horizon=horizon),
        _BenchPolicy(),
        seeds=seeds,
        max_steps=horizon,
    )
    seed_set_obj = SeedSet(name="evidence-50", seeds=seeds, description="evidence perf benchmark")
    host = Host(
        platform="bench-platform",
        machine="x86_64",
        cpu_model="bench-cpu",
        cpu_flags=("avx", "avx2"),
        logical_cpus=8,
        usable_cpus=8,
        python_version="3.12.10",
        threading_env={"OMP_NUM_THREADS": "2"},
        torch=None,
    )
    gate_cfg = GateConfig(threshold=0.5, min_episodes=n_episodes)

    with tempfile.TemporaryDirectory() as tmp:
        run_dir = write_run(
            Path(tmp) / "source-run",
            sweep,
            seed_set=seed_set_obj,
            host=host,
            started_at="2026-12-25T00:00:00Z",
            argv=("sweep", "--seed-set", "evidence-50"),
        )
        counter = 0

        def run() -> None:
            nonlocal counter
            counter += 1
            out_dir = Path(tmp) / f"bundle-{counter}"
            build_evidence_bundle(
                run_dir,
                out_dir,
                run_id=f"bench-evidence-{counter}",
                gate_config=gate_cfg,
                created_at="2026-12-25T15:00:00Z",
            )
            verified = verify_evidence_bundle(out_dir)
            assert verified.valid is True, verified.errors
            assert verified.admissible is True

        return _time_workload(
            "evidence_bundle_roundtrip",
            run,
            work_units=n_episodes,
            unit="episodes/s",
            rounds=5,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fathomline whole-pipeline stress benchmark.")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    results = [
        _bench_clopper_pearson(),
        _bench_unique_seeds(),
        _bench_monitored_sweep(),
        _bench_schema_and_persist(),
        _bench_report_and_gate(),
        _bench_evidence_bundle(),
    ]

    failures: list[str] = []
    for r in results:
        if r.median_ms > CEILINGS_MS[r.name]:
            failures.append(
                f"{r.name}: median {r.median_ms:.2f} ms > ceiling {CEILINGS_MS[r.name]:.2f} ms"
            )
        if r.peak_kib > CEILINGS_PEAK_KIB[r.name]:
            failures.append(
                f"{r.name}: peak {r.peak_kib:.1f} KiB > ceiling {CEILINGS_PEAK_KIB[r.name]:.1f} KiB"
            )

    if args.as_json:
        print(
            json.dumps(
                [
                    {
                        "name": r.name,
                        "median_ms": round(r.median_ms, 3),
                        "p95_ms": round(r.p95_ms, 3),
                        "throughput": round(r.throughput, 2),
                        "unit": r.unit,
                        "peak_kib": round(r.peak_kib, 2),
                        "ceiling_ms": CEILINGS_MS[r.name],
                        "ceiling_peak_kib": CEILINGS_PEAK_KIB[r.name],
                    }
                    for r in results
                ],
                indent=2,
            )
        )
    else:
        print(
            f"{'Workload':<30} {'Median(ms)':>10} {'p95(ms)':>10} "
            f"{'Throughput':>16} {'Peak(KiB)':>10} {'Ceil(ms)':>10}"
        )
        print("-" * 92)
        for r in results:
            print(
                f"{r.name:<30} {r.median_ms:>10.2f} {r.p95_ms:>10.2f} "
                f"{r.throughput:>10.1f} {r.unit:<5} "
                f"{r.peak_kib:>10.1f} {CEILINGS_MS[r.name]:>10.1f}"
            )

    if failures:
        print("\nCEILING FAILURES:", file=sys.stderr)
        for msg in failures:
            print(f"  - {msg}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
