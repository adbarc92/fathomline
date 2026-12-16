"""CLI contract tests.

At M0 the CLI proves the plumbing and nothing else: the package imports, the
entry point resolves, and `eval` is *honestly* unimplemented rather than
quietly returning something that looks like a result. Week 1 replaces the
`eval` body with a real episode; these tests are what it has to keep true.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from fathomline import __version__, cli
from fathomline.cli import main, run
from fathomline.core import Env, Monitor, Policy, from_document
from fathomline.fakes import FakeEnv, FakePolicy
from fathomline.gates import command as gate_command
from fathomline.monitors import (
    LIBERO_FRAME_BANDS,
    LIBERO_INSTRUCTIONS,
    LIBERO_LOADED_PIPELINE,
    fixture_monitors,
)

EXIT_NOT_IMPLEMENTED = 2
EXIT_FIXTURE_UNAVAILABLE = 3


def test_version_is_reported(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out


def test_no_arguments_prints_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == EXIT_NOT_IMPLEMENTED
    assert "usage" in capsys.readouterr().err.lower()


def test_console_script_turns_the_return_code_into_an_exit_status() -> None:
    with pytest.raises(SystemExit) as exit_info:
        run()
    assert exit_info.value.code == EXIT_NOT_IMPLEMENTED


def test_entry_point_runs_as_a_module() -> None:
    """`python -m fathomline` is the form the container invokes."""
    completed = subprocess.run(
        [sys.executable, "-m", "fathomline", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0
    assert __version__ in completed.stdout


def _fake_fixture() -> tuple[Env, Policy, int]:
    print("progress chatter a library prints on stdout")
    return FakeEnv(success_rate=1.0), FakePolicy(), 10


def _no_monitors(_env: Env, _policy: Policy) -> Sequence[Monitor]:
    return ()


def _flagged_fixture_monitors(_env: Env, _policy: Policy) -> Sequence[Monitor]:
    """The real D10 `fixture_monitors` suite with a provenance mismatch injected."""
    tampered = {**LIBERO_LOADED_PIPELINE, "policy.unnormalizer": "0" * 64}
    in_band = {stat: (low + high) / 2 for stat, (low, high) in LIBERO_FRAME_BANDS.items()}
    return (
        fixture_monitors(
            loaded_pipeline=lambda: tampered,
            frame_statistics=lambda _obs: in_band,
        ),
    )


def _fake_libero_env_and_policy() -> tuple[Env, Policy, int]:
    """A 100%-succeeding fake with the declared instruction and 7-dim actions."""

    class _Policy7D(FakePolicy):
        def act(self, observation: object) -> tuple[float, ...]:
            return (0.0,) * 7

    env = FakeEnv(
        success_rate=1.0,
        perturb=lambda obs: {**obs, "task": sorted(LIBERO_INSTRUCTIONS)},
    )
    return env, _Policy7D(), 10


def test_eval_prints_one_schema_v1_document_and_nothing_else_on_stdout(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_fixture_installed", lambda: True)
    monkeypatch.setattr(cli, "_load_fixture", _fake_fixture)
    monkeypatch.setattr(cli, "_load_monitors", _no_monitors)
    assert main(["eval", "--episodes", "2", "--seed", "7"]) == 0
    captured = capsys.readouterr()
    result = from_document(json.loads(captured.out))
    assert result.manifest.seeds == (7, 8)
    assert result.manifest.max_steps == 10
    assert [episode.seed for episode in result.episodes] == [7, 8]
    assert "progress chatter" in captured.err


def test_eval_defaults_to_one_episode_at_seed_1000(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_fixture_installed", lambda: True)
    monkeypatch.setattr(cli, "_load_fixture", _fake_fixture)
    monkeypatch.setattr(cli, "_load_monitors", _no_monitors)
    assert main(["eval"]) == 0
    assert from_document(json.loads(capsys.readouterr().out)).manifest.seeds == (1000,)


def test_eval_runs_under_fixture_monitors_reports_flagged_and_fails_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_fixture_installed", lambda: True)
    monkeypatch.setattr(cli, "_load_fixture", _fake_libero_env_and_policy)
    monkeypatch.setattr(cli, "_load_monitors", _flagged_fixture_monitors)
    assert main(["eval", "--episodes", "10", "--seed", "1000"]) == 0
    captured = capsys.readouterr()
    assert "FLAGGED" in captured.err
    result = from_document(json.loads(captured.out))
    assert all(episode.success for episode in result.episodes)
    assert all(episode.flags for episode in result.episodes)
    assert any(flag.monitor == "provenance" for flag in result.episodes[0].flags)

    run_dir = tmp_path / "eval-run"
    run_dir.mkdir()
    result_path = run_dir / "result.json"
    result_path.write_text(captured.out, encoding="utf-8")

    # Report surfaces the flag; gate fails solely because the run is flagged (10/10 > 0.5).
    assert main(["report", str(run_dir)]) == 0
    assert "# Fathomline run report: FLAGGED" in capsys.readouterr().out

    assert (
        main(["gate", str(result_path), "--threshold", "0.5", "--min-episodes", "10"])
        == gate_command.EXIT_FAILED
    )
    gate_out = capsys.readouterr().out
    reason_lines = [line for line in gate_out.splitlines() if line.startswith("  - ")]
    assert reason_lines == ["  - flagged: 10 episode(s) carry monitor flags"]


def test_eval_rejects_zero_episodes() -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["eval", "--episodes", "0"])
    assert exit_info.value.code == 2


@pytest.mark.skipif(
    importlib.util.find_spec("lerobot") is not None, reason="the fixture is installed here"
)
def test_eval_without_the_fixture_says_so_and_reports_nothing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Off the container, eval must fail loudly, not print a result it did not measure."""
    assert main(["eval"]) == EXIT_FIXTURE_UNAVAILABLE
    captured = capsys.readouterr()
    assert "not installed here" in captured.err
    assert captured.out == ""


@pytest.mark.skipif(
    importlib.util.find_spec("lerobot") is not None, reason="the fixture is installed here"
)
def test_without_the_stack_loading_the_fixture_raises_rather_than_returning() -> None:
    with pytest.raises(ModuleNotFoundError):
        cli._load_fixture()


@pytest.mark.skipif(
    importlib.util.find_spec("lerobot") is not None, reason="the fixture is installed here"
)
def test_without_the_stack_loading_monitors_raises_rather_than_returning() -> None:
    with pytest.raises(ModuleNotFoundError):
        cli._load_monitors(FakeEnv(success_rate=1.0), FakePolicy())


def test_a_module_missing_inside_an_installed_stack_is_not_reported_as_not_installed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A broken image must fail as broken, not say "runs in the container image"."""

    def broken() -> tuple[Env, Policy, int]:
        raise ModuleNotFoundError("No module named 'some_transitive_dependency'")

    monkeypatch.setattr(cli, "_fixture_installed", lambda: True)
    monkeypatch.setattr(cli, "_load_fixture", broken)
    with pytest.raises(ModuleNotFoundError, match="some_transitive_dependency"):
        main(["eval"])
    captured = capsys.readouterr()
    assert "not installed here" not in captured.err
    assert captured.out == ""
