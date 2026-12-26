"""Lane H: `fathomline reproduce <run-dir-or-result-id>`.

Re-runs a persisted run directory's declared seed set through the harness and
compares per-episode outcomes, action-trajectory hashes (with first-divergence
location on mismatch), monitor flags, and optional gate verdict.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from collections.abc import Sequence
from pathlib import Path

import pytest

from fathomline import cli
from fathomline.cli import main
from fathomline.core import Action, Env, Flag, Monitor, Observation, Policy, StepRecord
from fathomline.fakes import FakeEnv, FakePolicy
from fathomline.persist import seed_digest
from fathomline.reproduce import command as reproduce_command

WEEK2_RUN = Path(__file__).parent / "fixtures" / "persist" / "week2-run"


def _fake_fixture() -> tuple[Env, Policy, int]:
    return FakeEnv(success_rate=1.0), FakePolicy(), 10


def _no_monitors(_env: Env, _policy: Policy) -> Sequence[Monitor]:
    return ()


def _write_lock(path: Path, seeds: tuple[int, ...], name: str = "pair") -> Path:
    path.write_text(
        f"version = 1\n[seed_sets.{name}]\n"
        f'description = "test"\nseeds = {list(seeds)}\ndigest = "{seed_digest(seeds)}"\n',
        encoding="utf-8",
    )
    return path


def _make_persisted_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    seeds: tuple[int, ...] = (7, 8),
    name: str = "run",
    load_fixture: object = _fake_fixture,
    load_monitors: object = _no_monitors,
) -> Path:
    lock = _write_lock(tmp_path / f"{name}.lock", seeds)
    run_dir = tmp_path / name
    monkeypatch.setattr(cli, "_fixture_installed", lambda: True)
    monkeypatch.setattr(cli, "_load_fixture", load_fixture)
    monkeypatch.setattr(cli, "_load_monitors", load_monitors)
    monkeypatch.delitem(sys.modules, "torch", raising=False)
    assert (
        main(["sweep", "--seed-set", "pair", "--lock", str(lock), "--run-dir", str(run_dir)]) == 0
    )
    return run_dir


class _AlwaysFlagMonitor:
    name = "test-flag"

    def on_step(self, record: StepRecord) -> Sequence[Flag]:
        if record.index == 0:
            return [Flag(monitor=self.name, step=0, reason="injected flag")]
        return ()


class _DriftingPolicy(FakePolicy):
    """Shifts one action by a known delta to trigger an action-hash mismatch."""

    def __init__(self, *, delta: float = 0.05) -> None:
        super().__init__()
        self._delta = delta

    def act(self, observation: Observation) -> Action:
        base = super().act(observation)
        return (base[0] + self._delta,)


class _LongerActionPolicy(FakePolicy):
    """Emits a 2-dim action instead of 1-dim to trigger a trajectory length mismatch."""

    def act(self, observation: Observation) -> Action:
        base = super().act(observation)
        return (base[0], 0.0)


# --- Exact match --------------------------------------------------------------------------------


def test_reproduce_matches_a_persisted_run_bit_for_bit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch)
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MATCH
    captured = capsys.readouterr()
    assert "reproduce MATCH: pair (2 episodes matched bit-for-bit)" in captured.out


def test_reproduce_resolves_a_result_id_under_results_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    _make_persisted_run(results_dir, monkeypatch, name="g0.1-baseline")
    capsys.readouterr()

    assert (
        main(["reproduce", "g0.1-baseline", "--results-dir", str(results_dir)])
        == reproduce_command.EXIT_MATCH
    )
    assert "reproduce MATCH" in capsys.readouterr().out


def test_reproduce_with_fake_flag_reproduces_the_committed_week2_fixture(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["reproduce", str(WEEK2_RUN), "--fake"]) == reproduce_command.EXIT_MATCH
    out = capsys.readouterr().out
    assert "reproduce MATCH: smoke (1 episodes matched bit-for-bit)" in out


def test_reproduce_json_output_is_structured_on_match(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["reproduce", str(WEEK2_RUN), "--fake", "--json"]) == reproduce_command.EXIT_MATCH
    payload = json.loads(capsys.readouterr().out)
    assert payload["matched"] is True
    assert payload["flagged"] is False
    assert payload["published_flagged_episodes"] == 0
    assert payload["rerun_flagged_episodes"] == 0
    assert payload["seed_set_name"] == "smoke"
    assert payload["seeds"] == [1000]
    assert payload["differences"] == []
    assert payload["divergences"] == []
    assert payload["gate"] is None


# --- Mismatches ---------------------------------------------------------------------------------


def test_reproduce_exits_nonzero_and_locates_divergence_on_action_hash_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    capsys.readouterr()

    monkeypatch.setattr(
        cli, "_load_fixture", lambda: (FakeEnv(success_rate=1.0), _DriftingPolicy(delta=0.25), 10)
    )
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MISMATCH
    out = capsys.readouterr().out
    assert "reproduce MISMATCH" in out
    assert "action_hash" in out
    assert "seed 7: trajectory first diverges at step 0 (max_abs_diff=0.25)" in out


def test_reproduce_reports_length_mismatch_divergence_when_action_shapes_differ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    capsys.readouterr()

    monkeypatch.setattr(
        cli, "_load_fixture", lambda: (FakeEnv(success_rate=1.0), _LongerActionPolicy(), 10)
    )
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MISMATCH
    out = capsys.readouterr().out
    assert "trajectory first diverges at step 0 (length mismatch)" in out


def test_reproduce_exits_nonzero_on_outcome_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7, 8))
    capsys.readouterr()

    # Same policy and actions, different success outcome!
    monkeypatch.setattr(cli, "_load_fixture", lambda: (FakeEnv(success_rate=0.0), FakePolicy(), 10))
    assert main(["reproduce", str(run_dir), "--json"]) == reproduce_command.EXIT_MISMATCH
    payload = json.loads(capsys.readouterr().out)
    assert payload["matched"] is False
    assert any("success" in diff for diff in payload["differences"])
    assert payload["divergences"] == []


def test_reproduce_exits_nonzero_on_monitor_flag_mismatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    capsys.readouterr()

    # Re-run raises a monitor flag that was absent in the published run.
    monkeypatch.setattr(cli, "_load_monitors", lambda _e, _p: (_AlwaysFlagMonitor(),))
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MISMATCH
    captured = capsys.readouterr()
    assert "reproduce MISMATCH" in captured.out
    assert "FLAGGED" in captured.out
    assert "FLAGGED" in captured.err
    assert "flags" in captured.out


def test_reproduce_matches_when_identical_monitor_flags_reoccur_and_surfaces_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(
        tmp_path,
        monkeypatch,
        seeds=(7,),
        load_monitors=lambda _e, _p: (_AlwaysFlagMonitor(),),
    )
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MATCH
    captured = capsys.readouterr()
    assert "reproduce MATCH" in captured.out
    assert "FLAGGED" in captured.out
    assert "FLAGGED" in captured.err

    assert main(["reproduce", str(run_dir), "--json"]) == reproduce_command.EXIT_MATCH
    json_captured = capsys.readouterr()
    assert "FLAGGED" in json_captured.err
    payload = json.loads(json_captured.out)
    assert payload["matched"] is True
    assert payload["flagged"] is True
    assert payload["published_flagged_episodes"] == 1
    assert payload["rerun_flagged_episodes"] == 1


def test_reproduce_fake_cannot_falsely_match_a_different_manifest_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    # Rewrite the persisted manifest to claim a real LeRobot policy.
    result_path = run_dir / "result.json"
    doc = json.loads(result_path.read_text(encoding="utf-8"))
    doc["manifest"]["policy"] = {"name": "lerobot/smolvla_libero", "revision": "31d453f"}
    result_path.write_text(json.dumps(doc), encoding="utf-8")
    capsys.readouterr()

    assert main(["reproduce", str(run_dir), "--fake"]) == reproduce_command.EXIT_MISMATCH
    assert "policy:" in capsys.readouterr().out


# --- Gate verdict comparison --------------------------------------------------------------------


def test_reproduce_verifies_matching_gate_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7, 8))
    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": False,
                "successes": 2,
                "n": 2,
                "min_n": 30,
                "threshold": 0.5,
                "lower_bound": 0.1581,
            }
        ),
        encoding="utf-8",
    )
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MATCH
    out = capsys.readouterr().out
    assert "reproduce MATCH" in out
    assert "gate: MATCH (published=FAIL, rerun=FAIL)" in out


def test_reproduce_flags_mismatched_gate_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7, 8))
    # Tampered gate.json claiming PASS with wrong successes/n.
    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": True,
                "successes": 1,
                "n": 5,
                "min_n": 30,
                "threshold": 0.5,
                "lower_bound": 0.1581,
            }
        ),
        encoding="utf-8",
    )
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MISMATCH
    out = capsys.readouterr().out
    assert "reproduce MISMATCH" in out
    assert "gate: MISMATCH (published=PASS, rerun=FAIL)" in out
    assert "gate passed:" in out
    assert "gate successes:" in out
    assert "gate n:" in out


def test_reproduce_flags_tampered_gate_lower_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7, 8))
    # passed/successes/n match, but lower_bound is tampered (real is ~0.1581).
    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": False,
                "successes": 2,
                "n": 2,
                "min_n": 30,
                "threshold": 0.5,
                "lower_bound": 0.45,
            }
        ),
        encoding="utf-8",
    )
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MISMATCH
    out = capsys.readouterr().out
    assert "reproduce MISMATCH" in out
    assert "gate: MISMATCH" in out
    assert "gate lower_bound: 0.4500 != 0.1581" in out


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity"])
def test_reproduce_refuses_non_finite_gate_lower_bound(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str,
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    (run_dir / "gate.json").write_text(
        '{"schema_version": 1, "passed": false, "successes": 1, "n": 1, '
        f'"min_n": 1, "threshold": 0.5, "lower_bound": {token}}}',
        encoding="utf-8",
    )
    capsys.readouterr()

    def must_not_load() -> tuple[Env, Policy, int]:
        raise AssertionError("fixture loaded for an invalid gate verdict")

    monkeypatch.setattr(cli, "_load_fixture", must_not_load)
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_NOT_RUN
    assert "lower_bound must be finite" in capsys.readouterr().err


def test_reproduce_refuses_malformed_or_impossible_gate_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    (run_dir / "gate.json").write_text('{"schema_version": 99}', encoding="utf-8")
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_NOT_RUN
    assert "unsupported schema_version" in capsys.readouterr().err

    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": False,
                "successes": 1,
                "n": 1,
                "min_n": 1,
                "threshold": 1.5,
                "lower_bound": 0.0,
            }
        ),
        encoding="utf-8",
    )
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_NOT_RUN
    assert "invalid gate verdict" in capsys.readouterr().err


def test_reproduce_judges_the_rerun_at_the_recorded_confidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """3/3 against 0.2 fails at 0.99 (bound 0.1710) and passes at the default 0.95 (0.2924)."""
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7, 8, 9))
    gate_doc = {
        "schema_version": 1,
        "passed": False,
        "successes": 3,
        "n": 3,
        "min_n": 3,
        "threshold": 0.2,
        "lower_bound": 0.1710,
        "confidence": 0.99,
    }
    (run_dir / "gate.json").write_text(json.dumps(gate_doc), encoding="utf-8")
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MATCH
    assert "gate: MATCH (published=FAIL, rerun=FAIL)" in capsys.readouterr().out

    # Without the field the default applies, and the same numbers no longer reproduce.
    del gate_doc["confidence"]
    (run_dir / "gate.json").write_text(json.dumps(gate_doc), encoding="utf-8")
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_MISMATCH
    assert "gate: MISMATCH (published=FAIL, rerun=PASS)" in capsys.readouterr().out


@pytest.mark.parametrize("token", ["true", "1", "0.0", "1.0", '"0.99"', "null", "NaN", "Infinity"])
def test_reproduce_refuses_an_invalid_gate_confidence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    token: str,
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    (run_dir / "gate.json").write_text(
        '{"schema_version": 1, "passed": false, "successes": 1, "n": 1, '
        f'"min_n": 1, "threshold": 0.5, "lower_bound": 0.025, "confidence": {token}}}',
        encoding="utf-8",
    )
    capsys.readouterr()

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_NOT_RUN
    assert "confidence must be a float in (0.0, 1.0)" in capsys.readouterr().err


# --- Invalid input, fixture unavailable, and D9b pin refusal ------------------------------------


def test_reproduce_refuses_missing_or_corrupt_run_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "does-not-exist"
    assert (
        main(["reproduce", str(missing), "--results-dir", str(tmp_path)])
        == reproduce_command.EXIT_NOT_RUN
    )
    assert "not found" in capsys.readouterr().err

    corrupt = tmp_path / "corrupt"
    corrupt.mkdir()
    assert main(["reproduce", str(corrupt)]) == reproduce_command.EXIT_NOT_RUN
    assert "cannot read" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("kind", "expected_err"),
    [
        ("empty_seeds", "declares no seeds"),
        ("duplicate_seeds", "repeated seeds"),
        ("non_positive_max_steps", "max_steps"),
    ],
)
def test_reproduce_refuses_tampered_manifests_before_loading_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    kind: str,
    expected_err: str,
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    result_path = run_dir / "result.json"
    run_path = run_dir / "run.json"
    result_doc = json.loads(result_path.read_text(encoding="utf-8"))
    run_doc = json.loads(run_path.read_text(encoding="utf-8"))

    if kind == "empty_seeds":
        result_doc["manifest"]["seeds"] = []
        result_doc["episodes"] = []
        run_doc["seed_set"]["seeds"] = []
        run_doc["seed_set"]["digest"] = seed_digest(())
        run_doc["episode_durations"] = []
    elif kind == "duplicate_seeds":
        result_doc["manifest"]["seeds"] = [7, 7]
        result_doc["episodes"] = [result_doc["episodes"][0], result_doc["episodes"][0]]
        run_doc["seed_set"]["seeds"] = [7, 7]
        run_doc["seed_set"]["digest"] = seed_digest((7, 7))
        run_doc["episode_durations"] = [0.1, 0.1]
    else:
        result_doc["manifest"]["max_steps"] = 0

    result_path.write_text(json.dumps(result_doc), encoding="utf-8")
    run_path.write_text(json.dumps(run_doc), encoding="utf-8")
    capsys.readouterr()

    def must_not_load() -> tuple[Env, Policy, int]:
        raise AssertionError("fixture loaded for a tampered manifest")

    monkeypatch.setattr(cli, "_load_fixture", must_not_load)
    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_NOT_RUN
    assert expected_err in capsys.readouterr().err


@pytest.mark.skipif(
    importlib.util.find_spec("lerobot") is not None, reason="the fixture is installed here"
)
def test_reproduce_without_the_fixture_says_so_and_exits_3(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["reproduce", str(WEEK2_RUN)]) == reproduce_command.EXIT_FIXTURE_UNAVAILABLE
    captured = capsys.readouterr()
    assert "not installed here" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize(
    ("num_threads", "cpu_capability", "named"),
    [(1, "AVX2", "num_threads is 1"), (2, "AVX512", "cpu_capability is 'AVX512'")],
)
def test_reproduce_off_the_determinism_pin_runs_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    num_threads: int,
    cpu_capability: str,
    named: str,
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    capsys.readouterr()

    torch = types.SimpleNamespace(
        __version__="2.11.0+cpu",
        get_num_threads=lambda: num_threads,
        get_num_interop_threads=lambda: num_threads,
        backends=types.SimpleNamespace(
            cpu=types.SimpleNamespace(get_cpu_capability=lambda: cpu_capability)
        ),
    )

    def load_off_pin() -> tuple[Env, Policy, int]:
        monkeypatch.setitem(sys.modules, "torch", torch)
        return _fake_fixture()

    def must_not_run(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("reproduce ran off the determinism pin")

    monkeypatch.setattr(cli, "_load_fixture", load_off_pin)
    monkeypatch.setattr(reproduce_command, "run_sweep", must_not_run)

    assert main(["reproduce", str(run_dir)]) == reproduce_command.EXIT_NOT_RUN
    captured = capsys.readouterr()
    assert "determinism pin" in captured.err
    assert named in captured.err
    assert captured.out == ""
