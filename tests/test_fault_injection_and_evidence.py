"""Adversarial fault-injection, security boundary, and assurance-evidence/v1 tests.

Verifies fail-closed defenses across schema parsing, path traversal, symlinks,
bool-as-int coercion, NaN/Inf bypasses, monitor contracts, and the offline
`assurance-evidence/v1` bundle contract shared with Vedette (ADR 0035 Engine D).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from fathomline.adapters.lerobot import pins
from fathomline.cli import main
from fathomline.core.loop import action_hash, run_episode, run_sweep
from fathomline.core.schema import SchemaError, from_document
from fathomline.core.types import (
    ArtifactRef,
    EpisodeResult,
    Flag,
    Observation,
    RunManifest,
    RunResult,
    StepRecord,
    Transition,
)
from fathomline.evidence import (
    BUNDLE_SCHEMA_VERSION,
    EVIDENCE_CONTRACT,
    MANIFEST_FILENAME,
    EvidenceError,
    build_evidence_bundle,
    canonical_json,
    compute_event_chain,
    sign_manifest_digest,
    verify_evidence_bundle,
    verify_evidence_manifest,
)
from fathomline.fakes import FakeEnv, FakePolicy
from fathomline.gates import command as gate_command
from fathomline.gates.clopper_pearson import clopper_pearson_lower
from fathomline.gates.gate import GateConfig
from fathomline.monitors import ActionBound, FrameBand, MonitorSuite, Provenance
from fathomline.persist.host import Host
from fathomline.persist.lock import LockError, SeedSet, load_lock
from fathomline.persist.rundir import RunDirError, read_run, write_run
from fathomline.report.load import GateVerdict as ReportGateVerdict
from fathomline.report.load import ReportError, load_gate, load_run
from fathomline.report.markdown import render_markdown
from fathomline.reproduce import command as reproduce_command


def _host(*, machine: str = "x86_64") -> Host:
    return Host(
        platform="Linux-6.8-x86_64",
        machine=machine,
        cpu_model="test-cpu",
        cpu_flags=("avx", "avx2"),
        logical_cpus=4,
        usable_cpus=4,
        python_version="3.12.10",
        threading_env={"OMP_NUM_THREADS": "2"},
        torch=None,
    )


def _persist_clean_run(
    tmp_path: Path,
    *,
    name: str = "run-clean",
    seeds: tuple[int, ...] = (1000, 1001, 1002),
    success_rate: float = 1.0,
    monitors: tuple[Any, ...] = (),
    host: Host | None = None,
) -> Path:
    sweep = run_sweep(
        FakeEnv(success_rate=success_rate),
        FakePolicy(),
        seeds=seeds,
        max_steps=10,
        monitors=monitors,
    )
    return write_run(
        tmp_path / name,
        sweep,
        seed_set=SeedSet(name="unit", seeds=seeds, description="unit test seeds"),
        host=_host() if host is None else host,
        started_at="2026-12-25T00:00:00Z",
        argv=("sweep", "--seed-set", "unit"),
    )


class _AlwaysFlagMonitor:
    name = "fault-flag"

    def on_step(self, record: StepRecord) -> tuple[Flag, ...]:
        if record.index < 2:
            return (Flag(monitor=self.name, step=record.index, reason="injected"),)
        return ()


VEDETTE_EVENTS: tuple[Mapping[str, Any], ...] = (
    {"kind": "header", "run_id": "vedette-m1-sim-001", "ts": "2026-12-25T15:00:00Z"},
    {"kind": "detection", "detection_id": "det-0001", "ts": "2026-12-25T15:00:01Z"},
)
# Not canonical JSON: the chain is over each parsed record, not over the line as written.
VEDETTE_RUN_LOG = "".join(json.dumps(event) + "\n" for event in VEDETTE_EVENTS).encode()


def _valid_manifest() -> dict[str, Any]:
    body: dict[str, Any] = {
        "contract": EVIDENCE_CONTRACT,
        "bundle_schema_version": BUNDLE_SCHEMA_VERSION,
        "run_id": "vedette-m1-sim-001",
        "created_at": "2026-12-25T15:01:00Z",
        "producer": {
            "system": "vedette",
            "version": "1.1.0",
            "git_sha": "e7b96d4",
            "scenario": "sim/worlds/m1_survey.sdf",
        },
        "host": {
            "platform": "Linux-6.8-x86_64",
            "machine": "x86_64",
            "python_version": "3.12.10",
        },
        "artifacts": [
            {"role": "grade-log", "path": "grade.jsonl", "sha256": "1" * 64, "size_bytes": 512},
            {"role": "run-log", "path": "run.jsonl", "sha256": "2" * 64, "size_bytes": 2048},
        ],
        "event_chain": compute_event_chain(VEDETTE_EVENTS),
        "envelope_monitors": {"flagged_count": 0, "monitors": {}},
        "verdict": {
            "passed": True,
            "admissible": True,
            "reasons": [],
            "metrics": {"median_err_m": 2.4, "nested": [1, True, None, {"ok": "yes"}]},
            "criteria": {"AC-RL-1": "pass", "AC-GEO-10a": "pass", "AC-ENV-2": "pass"},
        },
    }
    return {**body, "bundle_sha256": sign_manifest_digest(body)}


def _read_manifest(bundle_dir: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(
        (bundle_dir / MANIFEST_FILENAME).read_text(encoding="utf-8")
    )
    return document


def _write_signed_manifest(bundle_dir: Path, document: dict[str, Any]) -> None:
    """Write `document` with a valid digest, as an attacker who can re-sign would."""
    document["bundle_sha256"] = sign_manifest_digest(document)
    (bundle_dir / MANIFEST_FILENAME).write_text(canonical_json(document) + "\n", encoding="utf-8")


def _write_vedette_bundle(bundle_dir: Path, files: Mapping[str, bytes]) -> Path:
    bundle_dir.mkdir()
    for name, raw in files.items():
        (bundle_dir / name).write_bytes(raw)
    document = _valid_manifest()
    document["artifacts"] = [
        {
            "role": "log",
            "path": name,
            "sha256": hashlib.sha256(files[name]).hexdigest(),
            "size_bytes": len(files[name]),
        }
        for name in sorted(files)
    ]
    _write_signed_manifest(bundle_dir, document)
    return bundle_dir


# ---------------------------------------------------------------------------
# 1. Security & Boundary Hardening (Traversal, Symlinks, Bool-as-Int, NaN)
# ---------------------------------------------------------------------------


def test_reproduce_blocks_path_traversal_drive_relative_empty_and_missing_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    secret_run = _persist_clean_run(tmp_path, name="secret-run", seeds=(7,))
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    assert (results_dir / ".." / "secret-run").resolve() == secret_run.resolve()

    for bad_target in ("../secret-run", "", "missing-result-id", "C:drive-rel"):
        code = main(["reproduce", bad_target, "--results-dir", str(results_dir), "--fake"])
        assert code == reproduce_command.EXIT_NOT_RUN
        assert "not found" in capsys.readouterr().err.lower()


def test_schema_rejects_bool_version_overflow_and_mistyped_fields(tmp_path: Path) -> None:
    run_dir = _persist_clean_run(tmp_path, seeds=(7,))
    base_doc = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))

    bad = json.loads(json.dumps(base_doc))
    bad["schema_version"] = True
    with pytest.raises(SchemaError, match="schema_version"):
        from_document(bad)

    bad_seed = json.loads(json.dumps(base_doc))
    bad_seed["manifest"]["seeds"] = ["../run"]
    bad_seed["episodes"][0]["seed"] = "../run"
    with pytest.raises(SchemaError, match="seed"):
        from_document(bad_seed)

    # P1-1: huge JSON int overflowing float64 raises SchemaError, never raw OverflowError
    overflow_doc = json.loads(json.dumps(base_doc))
    overflow_doc["episodes"][0]["sum_reward"] = 10**309
    with pytest.raises(SchemaError, match="too large"):
        from_document(overflow_doc)

    mutators: tuple[Callable[[dict[str, Any]], None], ...] = (
        lambda d: d.__setitem__("manifest", []),
        lambda d: d["manifest"].__setitem__("seeds", "not-a-list"),
        lambda d: d.__setitem__("episodes", {}),
        lambda d: d["manifest"].__setitem__("policy", "not-a-map"),
        lambda d: d.__setitem__("episodes", ["not-a-map"]),
        lambda d: d["episodes"][0].__setitem__("flags", "not-a-list"),
        lambda d: d["episodes"][0].__setitem__("flags", ["not-a-map"]),
        lambda d: d["episodes"][0].__setitem__("steps", -1),
        lambda d: d["manifest"].__setitem__("seeds", [True]),
        lambda d: d["manifest"].__setitem__("max_steps", True),
        lambda d: d["episodes"][0].__setitem__("seed", True),
        lambda d: d["episodes"][0].__setitem__("steps", True),
        lambda d: d["episodes"][0].__setitem__("sum_reward", "bad"),
        lambda d: d["episodes"][0].__setitem__("max_reward", True),
        lambda d: d["episodes"][0].__setitem__("action_hash", 12345),
        lambda d: d["episodes"][0].__setitem__("action_hash", "not-hex"),
        lambda d: d["manifest"].__setitem__("platform", 42),
        lambda d: d["manifest"]["policy"].__setitem__("name", 99),
        lambda d: d["episodes"][0].__setitem__("flags", [{"monitor": 1, "step": 0, "reason": "x"}]),
        lambda d: d["episodes"][0].__setitem__(
            "flags", [{"monitor": "m", "step": True, "reason": "x"}]
        ),
        lambda d: d["episodes"][0].__setitem__(
            "flags", [{"monitor": "m", "step": 0, "reason": None}]
        ),
    )
    for mutate in mutators:
        cand: dict[str, Any] = json.loads(json.dumps(base_doc))
        mutate(cand)
        with pytest.raises(SchemaError):
            from_document(cand)


def test_rundir_rejects_bool_record_fields_stray_missing_dir_and_empty_name(
    tmp_path: Path,
) -> None:
    run_dir = _persist_clean_run(tmp_path, seeds=(1,))

    stray = run_dir / "trajectories" / "999.json"
    stray.write_text('{"seed": 999, "actions": []}\n', encoding="utf-8")
    with pytest.raises(RunDirError, match="unexpected"):
        read_run(run_dir)
    stray.unlink()

    traj_path = run_dir / "trajectories" / "1.json"
    traj_doc = json.loads(traj_path.read_text(encoding="utf-8"))
    traj_doc["seed"] = True
    traj_path.write_text(json.dumps(traj_doc), encoding="utf-8")
    with pytest.raises(RunDirError, match="seed"):
        read_run(run_dir)
    traj_doc["seed"] = 1
    traj_path.write_text(json.dumps(traj_doc), encoding="utf-8")

    traj_path.unlink()
    (run_dir / "trajectories").rmdir()
    with pytest.raises(RunDirError, match="cannot read"):
        read_run(run_dir)

    # P1-5: run.json record field validation (seeds, name, durations, started_at, argv, host)
    run_dir2 = _persist_clean_run(tmp_path, name="run-ver", seeds=(1,))
    run_path = run_dir2 / "run.json"
    orig_run_doc = json.loads(run_path.read_text(encoding="utf-8"))
    bad_records: tuple[Callable[[dict[str, Any]], None], ...] = (
        lambda d: d.__setitem__("run_schema_version", True),
        lambda d: d["seed_set"].__setitem__("seeds", [True]),
        lambda d: d["seed_set"].__setitem__("name", 123),
        lambda d: d.__setitem__("episode_durations", [True]),
        lambda d: d.__setitem__("started_at", 123),
        lambda d: d.__setitem__("argv", [123]),
        lambda d: d.__setitem__("host", {"platform": 123}),
    )
    for mutate in bad_records:
        cand: dict[str, Any] = json.loads(json.dumps(orig_run_doc))
        mutate(cand)
        run_path.write_text(json.dumps(cand), encoding="utf-8")
        with pytest.raises(RunDirError):
            read_run(run_dir2)

    sweep = run_sweep(FakeEnv(success_rate=1.0), FakePolicy(), seeds=(1,), max_steps=5)
    with pytest.raises(RunDirError, match="name"):
        write_run(
            Path("."),
            sweep,
            seed_set=SeedSet(name="s", seeds=(1,), description="d"),
            host=_host(),
            started_at="2026-12-25T00:00:00Z",
            argv=("sweep",),
        )


def test_rundir_report_gate_and_pins_refuse_symlinks_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _persist_clean_run(tmp_path, seeds=(1,))
    real_is_symlink = Path.is_symlink

    # rundir + report/load + gates/command refuse symlinks
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: self.name == "result.json" or real_is_symlink(self),
    )
    with pytest.raises(RunDirError, match="symlink"):
        read_run(run_dir)
    with pytest.raises(ReportError, match="symlink"):
        load_run(run_dir)
    assert (
        main(["gate", str(run_dir / "result.json"), "--threshold", "0.5", "--min-episodes", "1"])
        == gate_command.EXIT_CANNOT_JUDGE
    )
    assert "symlink" in capsys.readouterr().err
    monkeypatch.setattr(Path, "is_symlink", real_is_symlink)

    # Symlinked trajectory entry caught by os.scandir in _check_trajectories_dir
    class _FakeEntry:
        name = "1.json"
        path = str(run_dir / "trajectories" / "1.json")

        def is_symlink(self) -> bool:
            return True

    class _FakeScan:
        def __enter__(self) -> list[_FakeEntry]:
            return [_FakeEntry()]

        def __exit__(self, *_args: object) -> None:
            return None

    real_scandir = os.scandir
    monkeypatch.setattr(os, "scandir", lambda _p: _FakeScan())
    with pytest.raises(RunDirError, match="symlink"):
        read_run(run_dir)
    monkeypatch.setattr(os, "scandir", real_scandir)

    # P1-4: pins.tree_digest refuses symlink root, symlink subdir, and symlink file fail-closed
    snap = tmp_path / "snap"
    (snap / "sub").mkdir(parents=True)
    (snap / "weights.bin").write_bytes(b"real")
    (snap / "sub" / "nested.bin").write_bytes(b"nested")

    for target_name in ("snap", "sub", "weights.bin"):
        monkeypatch.setattr(
            Path,
            "is_symlink",
            lambda self, t=target_name: self.name == t or real_is_symlink(self),
        )
        with pytest.raises(pins.DigestMismatch, match="symlink"):
            pins.tree_digest(snap)
    monkeypatch.setattr(Path, "is_symlink", real_is_symlink)


def test_lock_gate_and_loop_reject_bool_and_multi_step_hash_parity(tmp_path: Path) -> None:
    lock_path = tmp_path / "bad.lock"
    lock_path.write_text(
        'version = true\n[seed_sets.s]\ndescription = "d"\nseeds = [1]\ndigest = "0"\n',
        encoding="utf-8",
    )
    with pytest.raises(LockError, match="version"):
        load_lock(lock_path)

    with pytest.raises(ValueError, match="min_episodes"):
        GateConfig(threshold=0.5, min_episodes=True)
    with pytest.raises(ValueError, match="threshold"):
        GateConfig(threshold=True, min_episodes=1)
    with pytest.raises(ValueError, match="confidence"):
        GateConfig(threshold=0.5, min_episodes=1, confidence=True)
    with pytest.raises(ValueError, match="seed"):
        run_episode(FakeEnv(success_rate=1.0), FakePolicy(), seed=True, max_steps=1)
    with pytest.raises(ValueError, match="max_steps"):
        run_episode(FakeEnv(success_rate=1.0), FakePolicy(), seed=1, max_steps=True)
    with pytest.raises(ValueError, match="seed"):
        run_sweep(FakeEnv(success_rate=1.0), FakePolicy(), seeds=(True,), max_steps=1)
    with pytest.raises(ValueError, match="successes"):
        clopper_pearson_lower(True, 10)
    with pytest.raises(ValueError, match="episodes"):
        clopper_pearson_lower(1, True)

    # Multi-step episode matches standalone action_hash recomputation
    recorded: list[tuple[float, ...]] = []
    ep = run_episode(
        FakeEnv(success_rate=1.0, horizon=64),
        FakePolicy(),
        seed=5,
        max_steps=64,
        actions=recorded,
    )
    assert ep.steps == 64
    assert ep.action_hash == action_hash(recorded)


def test_nan_reward_propagates_to_max_reward() -> None:
    class _NanRewardEnv:
        ref = ArtifactRef(name="nan-env", revision="0")

        def __init__(self) -> None:
            self._step = 0

        def reset(self, seed: int) -> Observation:
            self._step = 0
            return {"position": 0.0}

        def step(self, action: tuple[float, ...]) -> Transition:
            self._step += 1
            reward = math.nan if self._step == 1 else 1.0
            return Transition(
                observation={"position": 0.0},
                reward=reward,
                done=self._step >= 2,
                success=self._step >= 2,
            )

    ep = run_episode(_NanRewardEnv(), FakePolicy(), seed=1, max_steps=5)
    assert math.isnan(ep.sum_reward)
    assert math.isnan(ep.max_reward)


def test_report_load_and_markdown_close_nan_and_bool_gate_bypasses(tmp_path: Path) -> None:
    (tmp_path / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": True,
                "passed": False,
                "successes": 1,
                "n": 1,
                "min_n": 1,
                "threshold": 0.5,
                "lower_bound": 0.1,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ReportError, match="schema_version"):
        load_gate(tmp_path)

    for field in ("lower_bound", "threshold"):
        raw: dict[str, Any] = {
            "schema_version": 1,
            "passed": True,
            "successes": 1,
            "n": 1,
            "min_n": 1,
            "threshold": 0.5,
            "lower_bound": 0.5,
        }
        raw[field] = math.nan
        (tmp_path / "gate.json").write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(ReportError, match=f"{field} must be finite"):
            load_gate(tmp_path)

    run_result = RunResult(
        manifest=RunManifest(
            fathomline_version="0.0.1",
            policy=ArtifactRef(name="p", revision="0"),
            env=ArtifactRef(name="e", revision="0"),
            seeds=(1,),
            max_steps=5,
            python_version="3.12",
            platform="Linux",
        ),
        episodes=(
            EpisodeResult(
                seed=1,
                steps=1,
                success=True,
                sum_reward=1.0,
                max_reward=1.0,
                action_hash="a" * 64,
                flags=(),
            ),
        ),
    )
    nan_gate = ReportGateVerdict(
        passed=True,
        successes=1,
        n=1,
        min_n=1,
        threshold=0.5,
        lower_bound=math.nan,
    )
    assert "**Contradiction:**" in render_markdown(run_result, gate=nan_gate)


def test_gate_cli_rejects_mismatched_manifest_seeds_zero_max_steps_and_overlong(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _persist_clean_run(tmp_path, seeds=(10, 11))
    doc = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))

    mismatch = json.loads(json.dumps(doc))
    mismatch["manifest"]["seeds"] = [10, 99]
    p1 = tmp_path / "mismatch.json"
    p1.write_text(json.dumps(mismatch), encoding="utf-8")
    assert (
        main(["gate", str(p1), "--threshold", "0.5", "--min-episodes", "1"])
        == gate_command.EXIT_CANNOT_JUDGE
    )
    assert "seeds" in capsys.readouterr().err

    zero_max = json.loads(json.dumps(doc))
    zero_max["manifest"]["max_steps"] = 0
    p2 = tmp_path / "zero_max.json"
    p2.write_text(json.dumps(zero_max), encoding="utf-8")
    assert (
        main(["gate", str(p2), "--threshold", "0.5", "--min-episodes", "1"])
        == gate_command.EXIT_CANNOT_JUDGE
    )
    assert "max_steps" in capsys.readouterr().err

    overlong = json.loads(json.dumps(doc))
    overlong["episodes"][0]["steps"] = 999
    p3 = tmp_path / "overlong.json"
    p3.write_text(json.dumps(overlong), encoding="utf-8")
    assert (
        main(["gate", str(p3), "--threshold", "0.5", "--min-episodes", "1"])
        == gate_command.EXIT_CANNOT_JUDGE
    )
    assert "max_steps" in capsys.readouterr().err


def test_monitors_harden_bool_empty_name_subclass_and_non_string_provenance() -> None:
    with pytest.raises(ValueError, match="limit"):
        ActionBound(limit=True, dims=[0])
    with pytest.raises(ValueError, match="dimension"):
        ActionBound(limit=1.0, dims=[True])
    with pytest.raises(ValueError, match="band"):
        FrameBand(bands={"b": (False, True)}, extract=lambda _: {"b": 0.5})

    # P2-2: float subclasses (like numpy.float64) accepted while bool is rejected
    class _SubFloat(float):
        pass

    fb_sub = FrameBand(bands={"b": (0.0, 2.0)}, extract=lambda _: {"b": _SubFloat(1.0)})
    assert fb_sub.on_step(StepRecord(index=0, observation={}, action=(0.0,), reward=0.0)) == ()

    fb = FrameBand(bands={"b": (0.0, 2.0)}, extract=lambda _: {"b": True})
    with pytest.raises(TypeError, match="numeric"):
        fb.on_step(StepRecord(index=0, observation={}, action=(0.0,), reward=0.0))

    class _EmptyName:
        name = ""

        def on_step(self, record: StepRecord) -> tuple[Flag, ...]:
            return ()

    with pytest.raises(ValueError, match="non-empty"):
        MonitorSuite([_EmptyName()])

    prov = Provenance(
        declared={"k1": "abc123", "k2": "def456"},
        probe=lambda: {"k1": None, "k2": 12345},  # type: ignore[dict-item]
    )
    (flag,) = prov.on_step(StepRecord(index=0, observation={}, action=(0.0,), reward=0.0))
    assert "k1" in flag.reason
    assert "k2" in flag.reason


@pytest.mark.parametrize("response", [None, 0, 5])
def test_a_monitor_response_that_is_not_iterable_stops_the_episode(response: object) -> None:
    """A monitor that forgot to return is a broken monitor, not a clean step."""

    class _BadReturn:
        name = "bad-return"

        def on_step(self, record: StepRecord) -> Any:
            return response

    record = StepRecord(index=0, observation={}, action=(0.0,), reward=0.0)
    with pytest.raises(TypeError, match="not iterable"):
        MonitorSuite([_BadReturn()]).on_step(record)
    with pytest.raises(TypeError, match="not iterable"):
        run_episode(
            FakeEnv(success_rate=1.0), FakePolicy(), seed=1, max_steps=3, monitors=[_BadReturn()]
        )


# ---------------------------------------------------------------------------
# 2. Offline Assurance Evidence Bundle (`assurance-evidence/v1`) + Vedette Bridge
# ---------------------------------------------------------------------------


def test_build_and_verify_clean_failing_existing_gate_ungated_and_flagged_bundles(
    tmp_path: Path,
) -> None:
    run_dir = _persist_clean_run(
        tmp_path, name="clean", seeds=(1000, 1001, 1002), success_rate=1.0, host=_host(machine="")
    )

    # P1-2: ungated run fails closed (never claims passed=True without D6 gate)
    ungated = build_evidence_bundle(run_dir, tmp_path / "bundle-ungated")
    r_ungated = verify_evidence_bundle(ungated)
    assert r_ungated.valid is True, r_ungated.errors
    assert r_ungated.passed is False

    # Deliberate FAIL gate (D14a style)
    fail_bundle = build_evidence_bundle(
        run_dir,
        tmp_path / "bundle-fail",
        run_id="fathomline-d14a-001",
        gate_config=GateConfig(threshold=0.9, min_episodes=3),
        git_sha="edf4571",
        created_at="2026-12-25T15:00:00Z",
    )
    res_fail = verify_evidence_bundle(fail_bundle)
    assert res_fail.valid is True, res_fail.errors
    assert res_fail.producer_system == "fathomline"
    assert res_fail.run_id == "fathomline-d14a-001"
    assert res_fail.admissible is True
    assert res_fail.passed is False

    # Passing gate; a .partial path this invocation did not create is left alone
    foreign_partial = tmp_path / ".bundle-pass.partial"
    foreign_partial.mkdir()
    (foreign_partial / "leftover.txt").write_text("old", encoding="utf-8")
    pass_bundle = build_evidence_bundle(
        run_dir,
        tmp_path / "bundle-pass",
        run_id="fathomline-pass-001",
        gate_config=GateConfig(threshold=0.2, min_episodes=3),
    )
    res_pass = verify_evidence_bundle(pass_bundle)
    assert res_pass.valid is True, res_pass.errors
    assert res_pass.passed is True
    assert (foreign_partial / "leftover.txt").read_text(encoding="utf-8") == "old"
    assert list(tmp_path.glob(".bundle-pass.partial-*")) == []

    # Existing valid passing and failing gate.json on disk (no confidence: the default applies)
    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": True,
                "successes": 3,
                "n": 3,
                "min_n": 3,
                "threshold": 0.2,
                "lower_bound": 0.2924,
            }
        ),
        encoding="utf-8",
    )
    from_existing = build_evidence_bundle(run_dir, tmp_path / "bundle-existing-gate")
    r_ex = verify_evidence_bundle(from_existing)
    assert r_ex.valid is True and r_ex.passed is True
    default_confidence = GateConfig(threshold=0.2, min_episodes=3).confidence
    existing_doc = json.loads((from_existing / "gate.json").read_text(encoding="utf-8"))
    assert existing_doc["confidence"] == default_confidence
    assert _read_manifest(from_existing)["verdict"]["metrics"]["confidence"] == default_confidence

    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": False,
                "successes": 3,
                "n": 3,
                "min_n": 10,
                "threshold": 0.9,
                "lower_bound": 0.2924,
            }
        ),
        encoding="utf-8",
    )
    from_existing_fail = build_evidence_bundle(run_dir, tmp_path / "bundle-existing-fail")
    r_ef = verify_evidence_bundle(from_existing_fail)
    assert r_ef.valid is True and r_ef.passed is False

    # P1-3: contradictory existing gate.json refused by build_evidence_bundle
    (run_dir / "gate.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "passed": True,
                "successes": 3,
                "n": 3,
                "min_n": 3,
                "threshold": 0.9,
                "lower_bound": 0.99,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(EvidenceError, match="disagrees"):
        build_evidence_bundle(run_dir, tmp_path / "bundle-contradictory-gate")

    # Flagged run without gate_config
    flagged_run = _persist_clean_run(
        tmp_path, name="flagged", seeds=(1, 2), monitors=(_AlwaysFlagMonitor(),)
    )
    flagged_bundle = build_evidence_bundle(flagged_run, tmp_path / "bundle-flagged")
    r_flag = verify_evidence_bundle(flagged_bundle)
    assert r_flag.valid is True and r_flag.passed is False


def test_build_evidence_bundle_input_validation_and_staging_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="src-run", seeds=(1,))
    existing = tmp_path / "exists"
    existing.mkdir()

    with pytest.raises(EvidenceError, match="directory name"):
        build_evidence_bundle(run_dir, Path("."))
    with pytest.raises(EvidenceError, match="already exists"):
        build_evidence_bundle(run_dir, existing)
    with pytest.raises(EvidenceError, match="invalid run_id"):
        build_evidence_bundle(run_dir, tmp_path / "b1", run_id="../bad")
    with pytest.raises(EvidenceError, match="created_at"):
        build_evidence_bundle(run_dir, tmp_path / "b2", created_at="2026-13-45T00:00:00Z")
    with pytest.raises(EvidenceError, match="created_at"):
        build_evidence_bundle(run_dir, tmp_path / "b2b", created_at="not-a-timestamp")
    with pytest.raises(EvidenceError, match="git_sha"):
        build_evidence_bundle(run_dir, tmp_path / "b3", git_sha="   ")
    with pytest.raises(EvidenceError):
        build_evidence_bundle(tmp_path / "missing-run", tmp_path / "b4")

    (run_dir / "gate.json").write_text("{bad", encoding="utf-8")
    with pytest.raises(EvidenceError, match="not valid JSON"):
        build_evidence_bundle(run_dir, tmp_path / "b5")
    (run_dir / "gate.json").unlink()

    # Self-verification failure cleans up staging and raises EvidenceError (empty seed_set.name)
    empty_name_run = _persist_clean_run(tmp_path, name="empty-scen", seeds=(1,))
    rn = json.loads((empty_name_run / "run.json").read_text(encoding="utf-8"))
    rn["seed_set"]["name"] = "   "
    (empty_name_run / "run.json").write_text(json.dumps(rn), encoding="utf-8")
    with pytest.raises(EvidenceError, match="self-verification"):
        build_evidence_bundle(empty_name_run, tmp_path / "b-self-fail")
    assert list(tmp_path.glob(".b-self-fail.partial*")) == []

    # P1-6: OSError during atomic replace cleans up staging and raises EvidenceError
    def _boom(_src: object, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(EvidenceError, match="cannot write evidence bundle"):
        build_evidence_bundle(run_dir, tmp_path / "b-oserr")
    assert list(tmp_path.glob(".b-oserr.partial*")) == []
    monkeypatch.undo()

    # A staging directory that cannot be created raises EvidenceError
    not_a_dir = tmp_path / "plain-file"
    not_a_dir.write_text("x", encoding="utf-8")
    with pytest.raises(EvidenceError, match="cannot create staging"):
        build_evidence_bundle(run_dir, not_a_dir / "b6")

    # A bundle inside its own source run is refused before anything is written there
    before = sorted(run_dir.rglob("*"))
    with pytest.raises(EvidenceError, match="overlap"):
        build_evidence_bundle(run_dir, run_dir / "nested")
    assert sorted(run_dir.rglob("*")) == before


def test_build_never_deletes_a_source_run_under_a_partial_named_sibling(tmp_path: Path) -> None:
    """Staging at a fixed `.bundle.partial` used to delete this source before copying it."""
    source_parent = tmp_path / ".bundle.partial"
    source_parent.mkdir()
    run_dir = _persist_clean_run(source_parent, name="run", seeds=(1, 2))
    before = {path: path.read_bytes() for path in run_dir.rglob("*") if path.is_file()}

    bundle_dir = build_evidence_bundle(run_dir, tmp_path / "bundle")

    assert verify_evidence_bundle(bundle_dir).valid is True
    assert {path: path.read_bytes() for path in run_dir.rglob("*") if path.is_file()} == before
    assert list(tmp_path.glob(".bundle.partial-*")) == []


def test_gate_confidence_round_trips_and_is_required_in_a_bundle(tmp_path: Path) -> None:
    run_dir = _persist_clean_run(tmp_path, name="conf-run")
    config = GateConfig(threshold=0.1, min_episodes=3, confidence=0.99)
    bundle_dir = build_evidence_bundle(run_dir, tmp_path / "conf-bundle", gate_config=config)
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is True, res.errors
    assert res.passed is True
    gate_doc = json.loads((bundle_dir / "gate.json").read_text(encoding="utf-8"))
    assert gate_doc["confidence"] == 0.99
    # Closed form for 3/3 successes; at the default confidence the bound would be 0.2924.
    assert gate_doc["lower_bound"] == pytest.approx((0.01 / 2) ** (1 / 3), abs=1e-6)

    # The bundle's gate.json, found in a run directory, rebuilds at the same confidence
    (run_dir / "gate.json").write_text(json.dumps(gate_doc), encoding="utf-8")
    rebuilt = build_evidence_bundle(run_dir, tmp_path / "conf-rebuilt")
    assert verify_evidence_bundle(rebuilt).passed is True
    assert _read_manifest(rebuilt)["verdict"]["metrics"]["confidence"] == 0.99

    for index, bad in enumerate((True, 1, 0.0, 1.0, 1.5, "0.99", None)):
        (run_dir / "gate.json").write_text(
            json.dumps({**gate_doc, "confidence": bad}), encoding="utf-8"
        )
        with pytest.raises(EvidenceError, match="confidence must be a float"):
            build_evidence_bundle(run_dir, tmp_path / f"conf-bad-{index}")

    # A bundle whose gate.json does not say which confidence it used is not verifiable
    del gate_doc["confidence"]
    raw = json.dumps(gate_doc).encode()
    (bundle_dir / "gate.json").write_bytes(raw)
    document = _read_manifest(bundle_dir)
    (entry,) = [art for art in document["artifacts"] if art["path"] == "gate.json"]
    entry.update({"sha256": hashlib.sha256(raw).hexdigest(), "size_bytes": len(raw)})
    _write_signed_manifest(bundle_dir, document)
    missing = verify_evidence_bundle(bundle_dir)
    assert missing.valid is False
    assert any("confidence must be a float" in e for e in missing.errors)


@pytest.mark.parametrize(
    ("metric", "forged"),
    [
        ("threshold", 0.9),
        ("lower_bound", 0.95),
        ("min_episodes", 300),
        ("min_episodes", True),
        ("confidence", 0.999),
        ("confidence", None),
    ],
)
def test_re_signed_gate_metrics_must_match_gate_json(
    tmp_path: Path, metric: str, forged: object
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="metrics-run")
    bundle_dir = build_evidence_bundle(
        run_dir,
        tmp_path / "metrics-bundle",
        gate_config=GateConfig(threshold=0.2, min_episodes=1),
    )
    assert verify_evidence_bundle(bundle_dir).valid is True

    document = _read_manifest(bundle_dir)
    document["verdict"]["metrics"][metric] = forged
    _write_signed_manifest(bundle_dir, document)
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is False
    assert len(res.errors) == 1
    assert f"verdict.metrics['{metric}']" in res.errors[0]


def test_a_d6_pass_without_gate_json_is_refused_even_on_a_failed_verdict(tmp_path: Path) -> None:
    run_dir = _persist_clean_run(tmp_path, name="d6-run")
    bundle_dir = build_evidence_bundle(run_dir, tmp_path / "d6-bundle")
    assert verify_evidence_bundle(bundle_dir).valid is True

    document = _read_manifest(bundle_dir)
    assert document["verdict"]["passed"] is False
    document["verdict"]["criteria"]["D6-statistical-gate"] = "pass"
    _write_signed_manifest(bundle_dir, document)
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is False
    assert any("cannot be 'pass' without gate.json" in e for e in res.errors)


def test_a_passing_gate_whose_recorded_bound_misses_its_threshold_is_refused(
    tmp_path: Path,
) -> None:
    """The true bound (0.2924018) passes; the recorded one, within tolerance of it, does not."""
    run_dir = _persist_clean_run(tmp_path, name="bound-run")
    bundle_dir = build_evidence_bundle(
        run_dir,
        tmp_path / "bound-bundle",
        gate_config=GateConfig(threshold=0.2, min_episodes=3, confidence=0.95),
    )
    forged = {"threshold": 0.292401, "lower_bound": 0.2924}
    gate_doc = json.loads((bundle_dir / "gate.json").read_text(encoding="utf-8"))
    assert gate_doc["passed"] is True
    raw = json.dumps({**gate_doc, **forged}).encode()
    (bundle_dir / "gate.json").write_bytes(raw)
    document = _read_manifest(bundle_dir)
    (entry,) = [art for art in document["artifacts"] if art["path"] == "gate.json"]
    entry.update({"sha256": hashlib.sha256(raw).hexdigest(), "size_bytes": len(raw)})
    document["verdict"]["metrics"].update(forged)
    _write_signed_manifest(bundle_dir, document)

    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is False
    assert any("contradicts its recorded lower_bound" in e for e in res.errors)
    # The recomputation checks alone accept it.
    assert not any("recomputed" in e for e in res.errors)

    # The builder refuses the same gate.json found in a run directory
    (run_dir / "gate.json").write_bytes(raw)
    with pytest.raises(EvidenceError, match="contradicts its recorded lower_bound"):
        build_evidence_bundle(run_dir, tmp_path / "bound-rebuilt")


def test_a_flagged_run_that_clears_its_threshold_still_bundles_as_a_failed_gate(
    tmp_path: Path,
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="flag-run", monitors=(_AlwaysFlagMonitor(),))
    bundle_dir = build_evidence_bundle(
        run_dir,
        tmp_path / "flag-bundle",
        gate_config=GateConfig(threshold=0.2, min_episodes=3),
    )
    gate_doc = json.loads((bundle_dir / "gate.json").read_text(encoding="utf-8"))
    assert gate_doc["lower_bound"] > gate_doc["threshold"]
    assert gate_doc["passed"] is False
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is True, res.errors
    assert res.passed is False


def test_a_bundle_directory_that_cannot_be_listed_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="walk-run")
    bundle_dir = build_evidence_bundle(run_dir, tmp_path / "walk-bundle")
    assert verify_evidence_bundle(bundle_dir).valid is True
    real_walk = os.walk

    def _denied_walk(
        top: Path, *, onerror: Callable[[OSError], object]
    ) -> Iterator[tuple[str, list[str], list[str]]]:
        onerror(PermissionError("denied"))
        return real_walk(top, onerror=onerror)

    monkeypatch.setattr(os, "walk", _denied_walk)
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is False
    assert res.errors == ("cannot enumerate bundle directory: denied",)


@pytest.mark.parametrize(
    "forged",
    [
        {"episodes": True, "successes": True, "flagged_episodes": False},
        {"episodes": True},
        {"successes": True},
        {"flagged_episodes": False},
    ],
)
def test_boolean_manifest_counts_do_not_stand_in_for_one_and_zero(
    tmp_path: Path, forged: dict[str, bool]
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="bool-run", seeds=(1,))
    bundle_dir = build_evidence_bundle(run_dir, tmp_path / "bool-bundle")
    document = _read_manifest(bundle_dir)
    metrics = document["verdict"]["metrics"]
    assert metrics == {"episodes": 1, "successes": 1, "flagged_episodes": 0}
    metrics.update(forged)
    _write_signed_manifest(bundle_dir, document)
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is False
    assert res.errors == ("verdict.metrics counts disagree with result.json",)


@pytest.mark.parametrize(
    ("section", "key", "forged"),
    [
        ("producer", "scenario", "another-seed-set"),
        ("host", "cpu_model", "another-cpu"),
        ("host", "cpu_flags", ["avx512f"]),
        ("host", "undeclared", "extra"),
    ],
)
def test_re_signed_provenance_must_match_run_json(
    tmp_path: Path, section: str, key: str, forged: object
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="prov-run")
    bundle_dir = build_evidence_bundle(run_dir, tmp_path / "prov-bundle")
    assert verify_evidence_bundle(bundle_dir).valid is True

    document = _read_manifest(bundle_dir)
    document[section][key] = forged
    _write_signed_manifest(bundle_dir, document)
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is False
    assert len(res.errors) == 1
    assert res.errors[0].startswith(section)
    assert "disagrees with run.json" in res.errors[0]


def test_manifest_verifier_accepts_ints_beyond_float64_range() -> None:
    document = _valid_manifest()
    document["host"]["huge"] = 10**309
    document["verdict"]["metrics"]["huge"] = [-(10**309)]
    document["bundle_sha256"] = sign_manifest_digest(document)
    res = verify_evidence_manifest(document)
    assert res.valid is True, res.errors


@pytest.mark.parametrize("field", ["contract", "host", "metrics", "undeclared"])
def test_an_excessively_nested_manifest_is_refused_not_a_crash(field: str) -> None:
    nested: list[Any] = []
    for _ in range(2000):
        nested = [nested]
    document = _valid_manifest()
    if field == "host":
        document["host"]["deep"] = nested
    elif field == "metrics":
        document["verdict"]["metrics"]["deep"] = nested
    else:
        document[field] = nested
    res = verify_evidence_manifest(document)
    assert res.valid is False
    assert len(res.errors) == 1
    assert "nested too deeply" in res.errors[0]


# The interpreter's C stack limit decides whether 2000 levels parse; 100_000 do not on 3.12.
@pytest.mark.parametrize("depth", [2000, 100_000])
@pytest.mark.parametrize(("opening", "closing"), [("[", "]"), ('{"k":', "}")])
def test_a_bundle_with_an_excessively_nested_manifest_is_refused_not_a_crash(
    tmp_path: Path, depth: int, opening: str, closing: str
) -> None:
    bundle_dir = tmp_path / "nested-bundle"
    bundle_dir.mkdir()
    nested = opening * depth + "0" + closing * depth
    document = _valid_manifest()
    document["host"]["deep"] = "@nested@"
    inside_host = canonical_json(document).replace('"@nested@"', nested)

    for text in (nested, inside_host):
        (bundle_dir / MANIFEST_FILENAME).write_text(text, encoding="utf-8")
        res = verify_evidence_bundle(bundle_dir)
        assert res.valid is False
        assert res.errors[0].startswith("manifest")


def test_evidence_manifest_verifier_rejects_every_malformed_and_p0_attack_case() -> None:
    base = _valid_manifest()
    assert verify_evidence_manifest(base).valid is True

    # P0-1: non-finite float or tuple in host MUST fail closed (never bypass bundle_sha256!)
    for bad_host_val in (math.nan, math.inf, ("avx2",)):
        forged_host = json.loads(json.dumps(base))
        forged_host["host"]["extra"] = bad_host_val
        forged_host["bundle_sha256"] = "0" * 64
        res = verify_evidence_manifest(forged_host)
        assert not res.valid
        assert any("host must be a finite JSON object" in e for e in res.errors)
        assert any("bundle_sha256 cannot be verified" in e for e in res.errors)

    # P0-3: unhashable producer.system returns VerificationResult(valid=False), never TypeError
    unhashable = json.loads(json.dumps(base))
    unhashable["producer"]["system"] = ["fathomline"]
    res_unhash = verify_evidence_manifest(unhashable)
    assert not res_unhash.valid
    assert any("producer.system" in e for e in res_unhash.errors)

    cases: list[tuple[Callable[[dict[str, Any]], None], str]] = [
        (lambda d: d.pop("contract") and None, "manifest keys"),
        (lambda d: d.__setitem__("contract", "other/v1"), "unsupported contract"),
        (lambda d: d.__setitem__("bundle_schema_version", "2.0.0"), "bundle_schema_version"),
        (lambda d: d.__setitem__("run_id", "../bad"), "invalid run_id"),
        (lambda d: d.__setitem__("created_at", "2026-02-31T00:00:00Z"), "invalid created_at"),
        (lambda d: d.__setitem__("created_at", "2026-12-25T24:00:00Z"), "invalid created_at"),
        (lambda d: d.__setitem__("producer", "bad"), "producer must"),
        (lambda d: d["producer"].__setitem__("system", "other"), "producer.system"),
        (lambda d: d["producer"].__setitem__("version", ""), "producer.version"),
        (lambda d: d["producer"].__setitem__("git_sha", ""), "producer.git_sha"),
        (lambda d: d["producer"].__setitem__("scenario", "  "), "producer.scenario"),
        (lambda d: d.__setitem__("host", {"platform": ""}), "host must"),
        (lambda d: d.__setitem__("artifacts", "bad"), "non-empty list"),
        (lambda d: d.__setitem__("artifacts", []), "non-empty list"),
        (lambda d: d.__setitem__("artifacts", [{"bad": 1}]), "exact keys"),
        (lambda d: d["artifacts"][0].__setitem__("role", ""), ".role"),
        (lambda d: d["artifacts"][0].__setitem__("path", 123), ".path is unsafe"),
        (lambda d: d["artifacts"][0].__setitem__("path", "a\x00b.json"), ".path is unsafe"),
        (lambda d: d["artifacts"][0].__setitem__("path", "../escape"), ".path is unsafe"),
        (lambda d: d["artifacts"][0].__setitem__("path", "manifest.json"), ".path is unsafe"),
        (lambda d: d["artifacts"][0].__setitem__("path", "/abs/path"), ".path is unsafe"),
        (lambda d: d["artifacts"][0].__setitem__("sha256", "xyz"), ".sha256"),
        (lambda d: d["artifacts"][0].__setitem__("size_bytes", -1), ".size_bytes"),
        (lambda d: d["artifacts"].reverse(), "unique and sorted"),
        (lambda d: d.__setitem__("event_chain", "bad"), "event_chain must"),
        (lambda d: d["event_chain"].__setitem__("algorithm", "md5"), "event_chain.algorithm"),
        (lambda d: d["event_chain"].__setitem__("count", -1), "event_chain.count"),
        (lambda d: d["event_chain"].__setitem__("root_sha256", "bad"), "event_chain.root_sha256"),
        (
            lambda d: d["event_chain"].update({"count": 0, "root_sha256": "f" * 64}),
            "all zeros when count == 0",
        ),
        (lambda d: d.__setitem__("envelope_monitors", "bad"), "envelope_monitors must"),
        (lambda d: d["envelope_monitors"].__setitem__("flagged_count", -1), "flagged_count"),
        (
            lambda d: d["envelope_monitors"].__setitem__("monitors", []),
            "monitors must be an object",
        ),
        (
            lambda d: d["envelope_monitors"].__setitem__(
                "monitors", {"": {"count": 1, "first_ref": "a"}}
            ),
            "monitor name",
        ),
        (
            lambda d: d["envelope_monitors"].__setitem__("monitors", {"m": {"bad": 1}}),
            "must have keys",
        ),
        (
            lambda d: d["envelope_monitors"].__setitem__(
                "monitors", {"m": {"count": 0, "first_ref": "a"}}
            ),
            "count must be >= 1",
        ),
        (
            lambda d: d["envelope_monitors"].__setitem__(
                "monitors", {"m": {"count": 1, "first_ref": ""}}
            ),
            "first_ref",
        ),
        (
            lambda d: d["envelope_monitors"].__setitem__(
                "monitors", {"m": {"count": 1, "first_ref": "a"}}
            ),
            "must be empty when flagged_count == 0",
        ),
        (
            lambda d: d["envelope_monitors"].__setitem__("flagged_count", 1),
            "must be non-empty when flagged_count > 0",
        ),
        (lambda d: d.__setitem__("verdict", "bad"), "verdict must"),
        (lambda d: d["verdict"].__setitem__("passed", "yes"), "verdict.passed"),
        (lambda d: d["verdict"].__setitem__("admissible", 1), "verdict.admissible"),
        (lambda d: d["verdict"].__setitem__("reasons", [""]), "verdict.reasons"),
        (lambda d: d["verdict"].__setitem__("metrics", {"x": object()}), "verdict.metrics"),
        (lambda d: d["verdict"].__setitem__("criteria", {"AC-1": "maybe"}), "verdict.criteria"),
        (lambda d: d["verdict"].__setitem__("admissible", False), "admissible is false"),
        (lambda d: d["verdict"].__setitem__("reasons", ["failed"]), "non-empty verdict.reasons"),
        (lambda d: d["verdict"].__setitem__("criteria", {"AC-1": "fail"}), "criterion failed"),
        (lambda d: d.__setitem__("bundle_sha256", "not-hex"), "bundle_sha256 must be"),
    ]
    for mutate, expected in cases:
        cand: dict[str, Any] = json.loads(json.dumps(base))
        mutate(cand)
        res = verify_evidence_manifest(cand)
        assert not res.valid, f"expected failure for {expected}"
        assert any(expected in err for err in res.errors), (expected, res.errors)


def test_evidence_bundle_fault_injection_and_p0_p1_forgeries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not verify_evidence_bundle(tmp_path / "absent").valid

    empty = tmp_path / "empty"
    empty.mkdir()
    assert any("missing manifest.json" in e for e in verify_evidence_bundle(empty).errors)

    bad_json = tmp_path / "bad-json"
    bad_json.mkdir()
    (bad_json / MANIFEST_FILENAME).write_text('{"x": NaN}', encoding="utf-8")
    assert not verify_evidence_bundle(bad_json).valid
    (bad_json / MANIFEST_FILENAME).write_text("[1, 2]", encoding="utf-8")
    assert any("JSON object" in e for e in verify_evidence_bundle(bad_json).errors)

    run_dir = _persist_clean_run(tmp_path, name="tamper-src", seeds=(10, 11))
    bundle_dir = build_evidence_bundle(
        run_dir,
        tmp_path / "bundle",
        run_id="tamper-001",
        gate_config=GateConfig(threshold=0.1, min_episodes=2),
        created_at="2026-12-25T15:00:00Z",
    )
    assert verify_evidence_bundle(bundle_dir).valid is True

    # P1-6: unreadable artifact returns VerificationResult(valid=False) cleanly
    real_read_bytes = Path.read_bytes

    def _fail_report(self: Path) -> bytes:
        if self.name == "REPORT.md":
            raise OSError("permission denied")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", _fail_report)
    assert any("unreadable" in e for e in verify_evidence_bundle(bundle_dir).errors)
    monkeypatch.setattr(Path, "read_bytes", real_read_bytes)

    # Symlink file & dir inside bundle rejected
    real_is_symlink = Path.is_symlink
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: self.name in ("trajectories", "result.json") or real_is_symlink(self),
    )
    r_sym = verify_evidence_bundle(bundle_dir)
    assert not r_sym.valid and any("symlink" in e for e in r_sym.errors)
    monkeypatch.setattr(Path, "is_symlink", real_is_symlink)

    extra = bundle_dir / "smuggled.txt"
    extra.write_text("hidden", encoding="utf-8")
    assert any("unindexed" in e for e in verify_evidence_bundle(bundle_dir).errors)
    extra.unlink()

    report_path = bundle_dir / "REPORT.md"
    orig_report = report_path.read_bytes()
    report_path.unlink()
    assert any("artifact missing" in e for e in verify_evidence_bundle(bundle_dir).errors)
    report_path.write_bytes(orig_report)

    result_path = bundle_dir / "result.json"
    orig_result = result_path.read_bytes()
    result_path.write_bytes(orig_result + b" ")
    r_mod = verify_evidence_bundle(bundle_dir)
    assert not r_mod.valid
    assert any("size_bytes" in e for e in r_mod.errors)
    assert any("sha256" in e for e in r_mod.errors)
    result_path.write_bytes(orig_result)

    manifest_path = bundle_dir / MANIFEST_FILENAME
    orig_manifest: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    tampered = json.loads(json.dumps(orig_manifest))
    tampered["verdict"]["passed"] = False
    manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
    assert any("bundle_sha256" in e for e in verify_evidence_bundle(bundle_dir).errors)

    def _resign_with_file(
        rel: str, raw: bytes, extra_mutate: Callable[[dict[str, Any]], None] | None = None
    ) -> None:
        (bundle_dir / rel).write_bytes(raw)
        doc = json.loads(json.dumps(orig_manifest))
        for art in doc["artifacts"]:
            if art["path"] == rel:
                art["size_bytes"] = len(raw)
                art["sha256"] = hashlib.sha256(raw).hexdigest()
        if extra_mutate is not None:
            extra_mutate(doc)
        doc["bundle_sha256"] = sign_manifest_digest(doc)
        manifest_path.write_text(canonical_json(doc) + "\n", encoding="utf-8")

    # 1. Re-signed corrupt result.json caught by read_run
    _resign_with_file("result.json", b'{"schema_version": 99}\n')
    assert any(
        "fathomline run verification failed" in e for e in verify_evidence_bundle(bundle_dir).errors
    )
    (bundle_dir / "result.json").write_bytes(orig_result)

    # 2. Re-signed wrong event_chain + envelope_monitors + metrics + D10 criterion
    def _corrupt_chain_and_metrics(d: dict[str, Any]) -> None:
        d["event_chain"]["root_sha256"] = "f" * 64
        d["envelope_monitors"].update(
            {"flagged_count": 1, "monitors": {"fake": {"count": 1, "first_ref": "10:0"}}}
        )
        d["verdict"]["metrics"]["successes"] = 999
        d["verdict"]["criteria"]["D10-monitor-envelope"] = "fail"
        d["verdict"]["passed"] = False

    _resign_with_file("result.json", orig_result, _corrupt_chain_and_metrics)
    r_recomp = verify_evidence_bundle(bundle_dir)
    assert any("event_chain mismatch" in e for e in r_recomp.errors)
    assert any("envelope_monitors disagrees" in e for e in r_recomp.errors)
    assert any("verdict.metrics counts disagree" in e for e in r_recomp.errors)
    assert any("D10-monitor-envelope" in e for e in r_recomp.errors)

    # 3. Re-signed malformed gate.json caught by load_gate
    orig_gate = (bundle_dir / "gate.json").read_bytes()
    _resign_with_file("gate.json", b'{"schema_version": 99}\n')
    assert any(
        "gate.json verification failed" in e for e in verify_evidence_bundle(bundle_dir).errors
    )

    # 4. P0-2: forged gate.json with impossible GateConfig (threshold=-1.0)
    bad_cfg_gate = json.dumps(
        {
            "schema_version": 1,
            "passed": True,
            "successes": 2,
            "n": 2,
            "min_n": -5,
            "threshold": -1.0,
            "lower_bound": 0.99,
            "confidence": 0.95,
        }
    ).encode("utf-8")
    _resign_with_file("gate.json", bad_cfg_gate)
    assert any("invalid gate configuration" in e for e in verify_evidence_bundle(bundle_dir).errors)

    # 5. P0-2: forged gate.json with wrong counts, passed=True on failing threshold, inflated bound
    bad_gate = json.dumps(
        {
            "schema_version": 1,
            "passed": True,
            "successes": 50,
            "n": 50,
            "min_n": 100,
            "threshold": 0.95,
            "lower_bound": 0.99,
            "confidence": 0.95,
        }
    ).encode("utf-8")
    _resign_with_file("gate.json", bad_gate)
    r_gate = verify_evidence_bundle(bundle_dir)
    assert any("gate.json counts" in e for e in r_gate.errors)
    assert any("recomputed D6 verdict" in e for e in r_gate.errors)
    assert any("lower_bound" in e for e in r_gate.errors)
    assert any("D6-statistical-gate" in e for e in r_gate.errors)

    # 6. P0-2: failing gate.json paired with re-signed manifest claiming verdict.passed=True
    real_fail_gate = json.dumps(
        {
            "schema_version": 1,
            "passed": False,
            "successes": 2,
            "n": 2,
            "min_n": 2,
            "threshold": 0.9,
            "lower_bound": 0.1581,
            "confidence": 0.95,
        }
    ).encode("utf-8")
    _resign_with_file("gate.json", real_fail_gate)
    r_forged_pass = verify_evidence_bundle(bundle_dir)
    assert not r_forged_pass.valid
    assert any("when gate.json failed" in e for e in r_forged_pass.errors)

    # 7. P1-2: gate-stripping attack (delete gate.json, remove from manifest, re-sign passed=True)
    (bundle_dir / "gate.json").unlink()
    stripped = json.loads(json.dumps(orig_manifest))
    stripped["artifacts"] = [a for a in stripped["artifacts"] if a["path"] != "gate.json"]
    stripped["verdict"]["passed"] = True
    stripped["verdict"]["reasons"] = []
    stripped["verdict"]["criteria"] = {"D10-monitor-envelope": "pass"}
    stripped["bundle_sha256"] = sign_manifest_digest(stripped)
    manifest_path.write_text(canonical_json(stripped) + "\n", encoding="utf-8")
    r_strip = verify_evidence_bundle(bundle_dir)
    assert not r_strip.valid
    assert any("without a verified gate.json" in e for e in r_strip.errors)
    (bundle_dir / "gate.json").write_bytes(orig_gate)


@pytest.mark.parametrize("bad_reward", [math.nan, math.inf, -math.inf])
def test_evidence_bundle_captures_non_finite_rewards_forensically_fail_closed(
    tmp_path: Path, bad_reward: float
) -> None:
    class _NonFiniteEnv:
        ref = ArtifactRef(name="non-finite-env", revision="0")

        def reset(self, seed: int) -> Observation:
            return {"position": 0.0}

        def step(self, action: tuple[float, ...]) -> Transition:
            return Transition(
                observation={"position": 0.0}, reward=bad_reward, done=True, success=True
            )

    sweep = run_sweep(_NonFiniteEnv(), FakePolicy(), seeds=(42,), max_steps=3)
    run_dir = write_run(
        tmp_path / "nf-run",
        sweep,
        seed_set=SeedSet(name="nf", seeds=(42,), description="non-finite reward"),
        host=_host(),
        started_at="2026-12-25T00:00:00Z",
        argv=("sweep",),
    )
    bundle_dir = build_evidence_bundle(
        run_dir,
        tmp_path / "nf-bundle",
        run_id="nf-forensic-1",
        gate_config=GateConfig(threshold=0.01, min_episodes=1),
        created_at="2026-12-25T15:00:00Z",
    )
    assert not (bundle_dir / "gate.json").exists()
    res = verify_evidence_bundle(bundle_dir)
    assert res.valid is True, res.errors
    assert res.admissible is False
    assert res.passed is False

    # Re-signing manifest to claim admissible=True on non-finite rewards still fails closed
    manifest_path = bundle_dir / MANIFEST_FILENAME
    doc: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["verdict"]["admissible"] = True
    doc["bundle_sha256"] = sign_manifest_digest(doc)
    manifest_path.write_text(canonical_json(doc) + "\n", encoding="utf-8")
    assert any("non-finite" in e for e in verify_evidence_bundle(bundle_dir).errors)


def test_cross_repo_vedette_assurance_evidence_v1_manifest_and_dir_interop(tmp_path: Path) -> None:
    """Fathomline verifies in-memory and materialized Vedette `assurance-evidence/v1` bundles."""
    manifest = _valid_manifest()
    ok = verify_evidence_manifest(manifest)
    assert ok.valid is True, ok.errors
    assert ok.producer_system == "vedette"
    assert ok.passed is True

    # Materialized Vedette directory verified end-to-end by Fathomline
    grade_bytes = b'{"kind":"grade_summary"}\n'
    vdir = _write_vedette_bundle(
        tmp_path / "vedette-bundle", {"run.jsonl": VEDETTE_RUN_LOG, "grade.jsonl": grade_bytes}
    )
    disk_res = verify_evidence_bundle(vdir)
    assert disk_res.valid is True, disk_res.errors
    assert disk_res.producer_system == "vedette"
    assert disk_res.passed is True

    tampered = {**manifest, "verdict": {**manifest["verdict"], "metrics": {"median_err_m": 0.1}}}
    bad = verify_evidence_manifest(tampered)
    assert bad.valid is False
    assert any("bundle_sha256" in e for e in bad.errors)


@pytest.mark.parametrize(
    ("run_log", "message"),
    [
        (b'{"kind":"header"}\n', "event_chain mismatch"),
        (b"".join(reversed(VEDETTE_RUN_LOG.splitlines(keepends=True))), "event_chain mismatch"),
        (b"", "event_chain mismatch"),
        (VEDETTE_RUN_LOG[:-5], "run.jsonl verification failed"),
        (VEDETTE_RUN_LOG + b"\n", "run.jsonl verification failed"),
        (VEDETTE_RUN_LOG + b"[1]\n", "line 3 is not a JSON object"),
        (VEDETTE_RUN_LOG + b'{"x": NaN}\n', "non-standard JSON constant"),
        (VEDETTE_RUN_LOG + b"\xff\n", "run.jsonl verification failed"),
        (None, "no run.jsonl artifact"),
    ],
)
def test_a_vedette_bundle_whose_run_log_does_not_back_its_event_chain_is_refused(
    tmp_path: Path, run_log: bytes | None, message: str
) -> None:
    """Every artifact digest and the manifest signature are valid; only the chain is not."""
    files = {"grade.jsonl": b'{"kind":"grade_summary"}\n'}
    if run_log is not None:
        files["run.jsonl"] = run_log
    res = verify_evidence_bundle(_write_vedette_bundle(tmp_path / "vedette-bundle", files))
    assert res.valid is False
    assert res.producer_system == "vedette"
    assert len(res.errors) == 1
    assert message in res.errors[0]


def test_cli_bundle_and_verify_bundle_roundtrip_and_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_dir = _persist_clean_run(tmp_path, name="cli-run", seeds=(1, 2, 3))
    out_dir = tmp_path / "cli-bundle"

    assert main(["bundle", str(run_dir), str(out_dir), "--threshold", "0.5"]) == 1
    assert "provided together" in capsys.readouterr().err

    assert (
        main(["bundle", str(run_dir), str(out_dir), "--threshold", "1.5", "--min-episodes", "3"])
        == 1
    )
    assert "invalid gate" in capsys.readouterr().err

    assert main(["bundle", str(tmp_path / "missing"), str(out_dir)]) == 1
    assert "fathomline bundle:" in capsys.readouterr().err

    assert (
        main(
            [
                "bundle",
                str(run_dir),
                str(out_dir),
                "--threshold",
                "0.2",
                "--min-episodes",
                "3",
                "--run-id",
                "cli-run-001",
            ]
        )
        == 0
    )
    assert "bundle written:" in capsys.readouterr().out

    out_nogate = tmp_path / "cli-bundle-nogate"
    assert main(["bundle", str(run_dir), str(out_nogate)]) == 0
    capsys.readouterr()

    assert main(["verify-bundle", str(out_dir)]) == 0
    assert "bundle VALID: cli-run-001" in capsys.readouterr().out

    assert main(["verify-bundle", str(out_dir), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["valid"] is True
    assert payload["passed"] is True
    assert payload["run_id"] == "cli-run-001"

    assert main(["verify-bundle", str(tmp_path / "missing-bundle")]) == 1
    assert "bundle INVALID:" in capsys.readouterr().err
