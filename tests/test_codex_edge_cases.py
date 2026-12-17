"""Deterministic boundary and property checks for the dependency-free harness."""

from __future__ import annotations

import json
import math
import shutil
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from itertools import pairwise, permutations, product
from pathlib import Path

import pytest

from fathomline import cli
from fathomline.adapters.lerobot import pins, warm
from fathomline.core import Action, StepRecord, from_document, to_document
from fathomline.core.loop import action_hash, run_sweep
from fathomline.fakes import FakeEnv, FakePolicy
from fathomline.gates import GateConfig, clopper_pearson_lower, evaluate
from fathomline.monitors import (
    ActionBound,
    FrameBand,
    InstructionSet,
    MonitorSuite,
    Provenance,
    flagged_episodes,
)
from fathomline.persist import (
    Divergence,
    LockError,
    RunDirError,
    compare_runs,
    first_divergence,
    load_lock,
    read_run,
    seed_digest,
)
from fathomline.persist import command as sweep_command

WEEK2 = Path(__file__).parent / "fixtures" / "persist" / "week2-run"
SMALLEST = math.ulp(0.0)
LARGEST = sys.float_info.max


@pytest.mark.parametrize("limit", [SMALLEST, sys.float_info.min, 1.0, LARGEST])
def test_symmetric_monitors_agree_at_adjacent_floats(limit: float) -> None:
    stats: dict[str, float] = {}
    suite = MonitorSuite(
        [
            ActionBound(limit=limit, dims=[0]),
            FrameBand(bands={"x": (-limit, limit)}, extract=lambda _: stats),
        ]
    )
    inside = (0.0, math.nextafter(limit, 0.0), limit)
    outside = (math.nextafter(limit, math.inf), math.inf, math.nan)
    for sign, magnitude in product((-1.0, 1.0), inside + outside):
        value = math.copysign(magnitude, sign)
        stats["x"] = value
        record = StepRecord(index=0, observation={}, action=(value,), reward=0.0)
        flags = suite.on_step(record)
        expected = [] if magnitude in inside else ["action-bound", "observation-shift"]
        assert [flag.monitor for flag in flags] == expected, value
        assert suite.on_step(record) == flags


@pytest.mark.parametrize("constant", [0.0, -1.0, SMALLEST, LARGEST])
def test_zero_width_calibration_is_refused(constant: float) -> None:
    with pytest.raises(ValueError, match="low < high"):
        FrameBand(bands={"flat": (constant, constant)}, extract=lambda _: {"flat": constant})


@pytest.mark.parametrize("steps", [1, 7])
@pytest.mark.parametrize("noise", [0.0, SMALLEST, math.nan, math.inf])
def test_constant_series_counts_flagged_episodes_once(steps: int, noise: float) -> None:
    monitor = FrameBand(bands={"noise": (0.0, 1.0)}, extract=lambda _: {"noise": noise})
    sweep = run_sweep(
        FakeEnv(success_rate=1.0, horizon=steps),
        FakePolicy(),
        seeds=(31, 0, 2),
        max_steps=steps,
        monitors=[monitor],
        clock=lambda: 7.0,
    )
    run = sweep.result
    assert sweep.durations == (0.0,) * 3
    clean = math.isfinite(noise)
    for episode in run.episodes:
        assert [flag.step for flag in episode.flags] == ([] if clean else list(range(steps)))
    assert flagged_episodes(run) == (() if clean else run.episodes)
    verdict = evaluate(run, GateConfig(threshold=0.1, min_episodes=3))
    assert verdict.successes == verdict.episodes == 3
    assert verdict.flagged_episodes == (0 if clean else 3)
    assert verdict.passed is clean


def test_monitor_replay_preserves_indices_and_exact_unicode() -> None:
    task = "déplacer ☕ | 'A'\n"
    monitor = InstructionSet(declared=[task], key="指令", name="tâche|1")
    batch = (task, task.replace("é", "e\u0301"))
    for index in (7, 0, 7, 3):
        record = StepRecord(index, {"指令": batch}, (), 0.0)
        (flag,) = monitor.on_step(record)
        assert (flag.monitor, flag.step) == ("tâche|1", index)
        assert repr(batch[1]) in flag.reason
        assert repr(task) not in flag.reason
        assert not monitor.on_step(replace(record, observation={"指令": task}))


def test_provenance_is_independent_of_probe_order_and_tracks_recovery() -> None:
    declared = {"β": "v1", "a b": "v2"}
    loaded: dict[str, str] = {}
    monitor = Provenance(declared=declared, probe=lambda: loaded)
    record = StepRecord(0, {}, (), 0.0)
    faults = {"β": "v3", "z|x": "v4", "ñ": "v5"}
    reasons = set()
    for entries in permutations(faults.items()):
        loaded.clear()
        loaded.update(entries)
        (flag,) = monitor.on_step(record)
        reasons.add(flag.reason)
        loaded.clear()
        loaded.update(declared)
        assert not monitor.on_step(record)
    (reason,) = reasons
    assert all(name in reason for name in (*declared, *faults))


@pytest.mark.parametrize("max_steps", [1, 4, 5, 6])
def test_sweep_permutations_preserve_measurements_by_seed(max_steps: int) -> None:
    env, policy = FakeEnv(success_rate=0.5), FakePolicy()
    seeds = (0, 1, 2**63 - 1)
    baseline = run_sweep(env, policy, seeds=seeds, max_steps=max_steps)
    assert {e.success for e in baseline.result.episodes} == (
        {False} if max_steps < 5 else {False, True}
    )
    for order in permutations(seeds):
        sweep = run_sweep(env, policy, seeds=order, max_steps=max_steps)
        assert sweep.result.manifest.seeds == order
        assert tuple(e.seed for e in sweep.result.episodes) == order
        for episode, actions in zip(sweep.result.episodes, sweep.trajectories, strict=True):
            original = seeds.index(episode.seed)
            assert episode == baseline.result.episodes[original]
            assert actions == baseline.trajectories[original]
            assert len(actions) == episode.steps == min(5, max_steps)
            assert action_hash(iter(actions)) == episode.action_hash
        document = json.loads(json.dumps(to_document(sweep.result), allow_nan=False))
        assert from_document(document) == sweep.result


@pytest.mark.parametrize(
    ("seeds", "message"),
    [((), "at least one seed"), ((2, 9, 2, 0, 9), "repeated: 2, 9")],
)
def test_invalid_sweep_never_starts_an_episode(seeds: tuple[int, ...], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        run_sweep(
            FakeEnv(success_rate=1.0),
            FakePolicy(),
            seeds=seeds,
            max_steps=1,
            clock=lambda: pytest.fail("clock read before seed validation"),
        )


@pytest.mark.parametrize("confidence", [0.95, 0.99, math.nextafter(1.0, 0.0)])
def test_appending_failures_weakens_the_bound_even_at_extreme_confidence(
    confidence: float,
) -> None:
    for successes in (1, 2, 11):
        bounds = [
            clopper_pearson_lower(successes, successes + misses, confidence=confidence)
            for misses in range(12)
        ]
        assert all(0 < after < before < 1 for before, after in pairwise(bounds))
        # For one success solve 1 - (1-p)**n = alpha/2 without cancellation.
        if successes == 1:
            target = (1 - confidence) / 2
            for n, bound in enumerate(bounds, start=1):
                exact = -math.expm1(math.log1p(-target) / n)
                assert exact * (1 - 1e-8) <= bound <= exact


def test_gate_boundary_and_empty_sample() -> None:
    run = read_run(WEEK2).result
    threshold = clopper_pearson_lower(1, 1)
    config = GateConfig(threshold=threshold, min_episodes=1)
    assert evaluate(run, config).passed
    assert not evaluate(run, replace(config, threshold=math.nextafter(threshold, 1.0))).passed
    empty = replace(run, episodes=(), manifest=replace(run.manifest, seeds=()))
    verdict = evaluate(empty, config)
    assert not verdict.passed
    assert verdict.successes == verdict.episodes == verdict.flagged_episodes == 0
    assert verdict.lower_bound == 0.0
    assert len(verdict.reasons) == 2


def test_hash_and_divergence_agree_on_empty_steps_and_step_boundaries() -> None:
    actions: tuple[Action, ...] = ((), (-0.0,), (0.0,), (0.0, -0.0), (LARGEST, -LARGEST))
    traces = [(), *product(actions, repeat=1), *product(actions, repeat=2)]
    for left, right in product(traces, repeat=2):
        # Compare the sign of zero independently of tuple equality and the binary encoding.
        a = [tuple(map(float.hex, step)) for step in left]
        b = [tuple(map(float.hex, step)) for step in right]
        divergence = first_divergence(left, right)
        assert (divergence is None) == (a == b) == (action_hash(left) == action_hash(right))
        if divergence is not None:
            step = divergence.step
            assert a[:step] == b[:step]
            assert a[step : step + 1] != b[step : step + 1]


def test_extreme_action_difference_can_overflow_without_losing_the_step() -> None:
    prefix = [(math.nan,), ()]
    left, right = [*prefix, (LARGEST,)], [*prefix, (-LARGEST,)]
    assert first_divergence(left, right) == Divergence(step=2, max_abs_diff=math.inf)


def test_identical_infinite_channel_does_not_hide_a_finite_change() -> None:
    """# BUG_FOUND: subtracting identical infinities poisons the maximum difference."""
    left, right = [(math.inf, 1.0)], [(math.inf, 4.0)]
    assert first_divergence(left, right) == Divergence(step=0, max_abs_diff=3.0)


@pytest.mark.parametrize("broken", ["", "assets: [", "datasets: stale\n"])
def test_warm_replaces_incomplete_yaml_idempotently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    root = tmp_path / "package with spaces" / "libero"
    monkeypatch.setattr(pins, "libero_package_dir", lambda: root)
    monkeypatch.setenv("LIBERO_CONFIG_PATH", str(tmp_path))
    path = tmp_path / "config.yaml"
    path.write_text(broken, encoding="utf-8")
    assert warm.write_libero_config() == path
    rebuilt = path.read_bytes()
    assert path.read_text().splitlines() == [
        f"benchmark_root: {root}",
        f"bddl_files: {root / 'bddl_files'}",
        f"init_states: {root / 'init_files'}",
        f"datasets: {root.parent / 'datasets'}",
        f"assets: {root / 'assets'}",
    ]
    warm.write_libero_config()
    assert path.read_bytes() == rebuilt


@pytest.mark.parametrize(
    ("seeds", "message"),
    [
        ("[]", "non-empty"),
        ("[true, 0]", "integer"),
        ("[1.0]", "integer"),
        ("[9, -7, 9, -7]", r"repeated seeds \[-7, 9\]"),
        ("[0", "not valid TOML"),
    ],
)
def test_sweep_rejects_bad_locks_before_fixture_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seeds: str, message: str
) -> None:
    path = tmp_path / "tests.lock"
    path.write_text(f"version = 1\n[seed_sets.bad]\nseeds = {seeds}\n", encoding="utf-8")
    with pytest.raises(LockError, match=message):
        load_lock(path)
    monkeypatch.setattr(cli, "_fixture_installed", lambda: pytest.fail("fixture probe"))
    assert cli.main(["sweep", "--seed-set", "bad", "--lock", str(path)]) == 2


SET_NAME = "初回 #1.β"


@pytest.fixture
def sweep_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "tests.lock"
    path.write_text(
        f'version = 1\n[seed_sets."{SET_NAME}"]\n'
        'description = "café & tea"\nseeds = [19, 0, 3]\n'
        f'digest = "{seed_digest((19, 0, 3))}"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(sweep_command, "DEFAULT_RUNS", tmp_path / "runs")
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    return path


def _sweep_at(lock: Path, timestamp: datetime) -> int:
    argv = ["sweep", "--lock", str(lock), "--seed-set", SET_NAME]
    return sweep_command.run(
        cli.build_parser().parse_args(argv),
        fixture_installed=lambda: True,
        load_fixture=lambda: (FakeEnv(success_rate=1.0), FakePolicy(), 5),
        load_monitors=lambda env, policy: (),
        argv=argv,
        now=lambda: timestamp,
    )


def test_repeated_and_out_of_order_sweep_times_preserve_results(
    sweep_lock: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    instant = datetime(2024, 3, 1, tzinfo=UTC)
    assert _sweep_at(sweep_lock, instant) == 0
    first = Path(capsys.readouterr().out.strip())
    original = read_run(first)
    assert original.record.started_at == "2024-03-01T00:00:00Z"
    assert original.record.seed_set.description == "café & tea"
    assert _sweep_at(sweep_lock, instant.replace(microsecond=999999)) == 2
    assert capsys.readouterr().out == ""
    assert read_run(first) == original

    # A naive injected clock follows the harness's UTC convention.
    assert _sweep_at(sweep_lock, datetime(2024, 2, 29, 23, 59, 59)) == 0
    earlier = Path(capsys.readouterr().out.strip())
    assert read_run(earlier).record.started_at == "2024-02-29T23:59:59Z"
    assert compare_runs(original.result, read_run(earlier).result) == ()
    assert (first / "result.json").read_bytes() == (earlier / "result.json").read_bytes()

    reports = []
    for _ in range(2):
        assert cli.main(["reproduce", str(earlier), "--fake", "--json"]) == 0
        reports.append(capsys.readouterr().out)
    assert reports[0] == reports[1]
    report = json.loads(reports[0])
    assert report["seed_set_name"] == SET_NAME
    assert report["seeds"] == [19, 0, 3]
    assert report["matched"] is True and report["gate"] is None
    assert report["differences"] == report["divergences"] == []


def test_non_utc_clock_records_the_same_instant_in_utc(
    sweep_lock: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """# BUG_FOUND: sweep labels local clock fields with Z without converting to UTC."""
    local = datetime(2024, 3, 1, 0, 15, tzinfo=timezone(timedelta(hours=5, minutes=45)))
    if _sweep_at(sweep_lock, local) != 0:
        pytest.fail("could not persist the offset-clock sweep")
    path = Path(capsys.readouterr().out.strip())
    assert read_run(path).record.started_at == "2024-02-29T18:30:00Z"
    assert path.name == f"{SET_NAME}-20240229T183000Z"


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    return shutil.copytree(WEEK2, tmp_path / "run")


def test_absent_optional_host_fields_do_not_change_reproduction(
    run_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = run_dir / "run.json"
    record = json.loads(path.read_bytes())
    del record["host"]["torch"], record["host"]["threading_env"]
    path.write_text(json.dumps(record), encoding="utf-8")
    host = read_run(run_dir).record.host
    assert host.torch is None and host.threading_env == {}
    assert cli.main(["reproduce", str(run_dir), "--fake", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["matched"] is True


@pytest.mark.parametrize(
    ("filename", "text", "message"),
    [
        ("result.json", '{"schema_version":1,"manifest":{}}', "malformed result"),
        ("run.json", '{"run_schema_version":1}', "malformed run record"),
        ("trajectories/1000.json", '{"seed":1000,"actions":["00"]}', "float64"),
        ("trajectories/1000.json", '{"seed":1000,"actions":[]}', "expected 5 actions"),
        ("result.json", '{"schema_version":', "not valid JSON"),
        ("run.json", "null", "not a JSON object"),
    ],
)
def test_reproduce_refuses_incomplete_runs_without_a_report(
    run_dir: Path, capsys: pytest.CaptureFixture[str], filename: str, text: str, message: str
) -> None:
    (run_dir / filename).write_text(text, encoding="utf-8")
    with pytest.raises(RunDirError, match=message):
        read_run(run_dir)
    assert cli.main(["reproduce", str(run_dir), "--fake", "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err


@pytest.mark.parametrize("threshold", ["nan", "inf", "-inf", "1e309", "1e-400"])
def test_gate_refuses_unrepresentable_thresholds(
    threshold: str, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["gate", str(WEEK2 / "result.json"), f"--threshold={threshold}", "--min-episodes=1"]
    assert cli.main(argv) == 3
    captured = capsys.readouterr()
    assert "impossible gate" in captured.err
    assert captured.out == ""


def test_gate_cannot_count_a_duplicate_seed_toward_minimum_n(run_dir: Path) -> None:
    """# BUG_FOUND: duplicating one successful episode can turn a failed gate into a pass."""
    path = run_dir / "result.json"
    argv = ["gate", str(path), "--threshold=0.1", "--min-episodes=2"]
    if cli.main(argv) != 1:
        pytest.fail("the unmodified one-episode run should fail this gate")
    document = json.loads(path.read_bytes())
    document["manifest"]["seeds"] *= 2
    document["episodes"] *= 2
    path.write_text(json.dumps(document), encoding="utf-8")
    assert cli.main(argv) == 3


def test_gate_rejects_numeric_success_instead_of_a_boolean(run_dir: Path) -> None:
    """# BUG_FOUND: the result reader counts a JSON integer as a boolean success."""
    path = run_dir / "result.json"
    document = json.loads(path.read_bytes())
    document["episodes"][0]["success"] = 1
    path.write_text(json.dumps(document), encoding="utf-8")
    assert cli.main(["gate", str(path), "--threshold=0.01", "--min-episodes=1"]) == 3


def test_reproduce_refuses_more_steps_than_the_declared_limit(run_dir: Path) -> None:
    """# BUG_FOUND: a five-step trajectory with a one-step budget reaches the re-run."""
    path = run_dir / "result.json"
    document = json.loads(path.read_bytes())
    document["manifest"]["max_steps"] = 1
    path.write_text(json.dumps(document), encoding="utf-8")
    assert cli.main(["reproduce", str(run_dir), "--fake"]) == 2


def test_gate_integer_overflow_is_invalid_input(run_dir: Path) -> None:
    """# BUG_FOUND: a valid JSON integer larger than float64 crashes gate loading."""
    gate = {
        "schema_version": 1,
        "passed": False,
        "successes": 1,
        "n": 1,
        "min_n": 1,
        "threshold": 0.5,
        "lower_bound": 10**309,
    }
    (run_dir / "gate.json").write_text(json.dumps(gate), encoding="utf-8")
    assert cli.main(["reproduce", str(run_dir), "--fake"]) == 2


@pytest.mark.parametrize("filename", ["run.json", "gate.json"])
def test_reproduce_rejects_invalid_utf8_as_unreadable(run_dir: Path, filename: str) -> None:
    """# BUG_FOUND: decoding invalid bytes bypasses the CLI's invalid-document exit."""
    (run_dir / filename).write_bytes(b'{"name":"\xff"}')
    assert cli.main(["reproduce", str(run_dir), "--fake"]) == 2


def test_invalid_utf8_in_lock_raises_lock_error(tmp_path: Path) -> None:
    """# BUG_FOUND: an unreadable lock escapes as a UnicodeDecodeError."""
    path = tmp_path / "tests.lock"
    path.write_bytes(b'version = 1\n[seed_sets."\xff"]\n')
    with pytest.raises(LockError):
        load_lock(path)
