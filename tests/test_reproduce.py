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
    out = capsys.readouterr().out
    assert "reproduce MISMATCH" in out
    assert "flags" in out


def test_reproduce_matches_when_identical_monitor_flags_reoccur(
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
    assert "reproduce MATCH" in capsys.readouterr().out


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


def test_reproduce_off_the_determinism_pin_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _make_persisted_run(tmp_path, monkeypatch, seeds=(7,))
    capsys.readouterr()

    torch = types.SimpleNamespace(
        __version__="2.11.0+cpu",
        get_num_threads=lambda: 1,
        get_num_interop_threads=lambda: 1,
        backends=types.SimpleNamespace(
            cpu=types.SimpleNamespace(get_cpu_capability=lambda: "AVX2")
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
    assert "num_threads is 1" in captured.err
    assert captured.out == ""
