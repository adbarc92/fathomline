"""The run directory: one persisted sweep, readable with no re-run.

    <run-dir>/
      result.json              result schema v1, what `report` and `gate` read
      run.json                 run schema v1: the seed set, the host, timings
      trajectories/<seed>.json every action of one episode

`result.json` is the measurement: the same seed set on the same host is expected
to write the same bytes (shown on the fake by the tests, and on the smoke set by
the CI container job, on one host each). `run.json` is what varies run to run,
or host to host, and says what the measurement is a measurement *on*. Actions
are stored as the exact float64 bytes the action hash is computed over, so a
trajectory always recomputes its episode's `action_hash`, NaN included, and a
mismatch found by a re-run can be traced to the step where it began. `read_run`
checks all of that before it returns anything.

A directory is written under a temporary name, read back with `read_run`, and
only then renamed into place, so a run directory that exists is a whole run that
reads. An existing one is never overwritten: a persisted result is not edited
after the fact. (Files are not fsynced: a power loss right after the rename can
still truncate one, which `read_run` would then refuse.)
"""

from __future__ import annotations

import array
import dataclasses
import functools
import hashlib
import itertools
import json
import math
import os
import shutil
import struct
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fathomline.core.loop import Sweep
from fathomline.core.schema import SchemaError, from_document, to_document
from fathomline.core.types import Action, EpisodeResult, RunResult
from fathomline.persist.host import Host
from fathomline.persist.lock import SeedSet

RESULT_FILENAME = "result.json"
RUN_FILENAME = "run.json"
TRAJECTORIES_DIRNAME = "trajectories"

#: Version of `run.json`, independent of the result schema it sits beside.
RUN_SCHEMA_VERSION = 1

_HOST_FIELDS = dataclasses.fields(Host)

#: The length prefix `action_hash` puts before each action's float64s.
_LENGTH = struct.Struct("<I")


class RunDirError(ValueError):
    """The run directory cannot be written, or does not hold a whole, consistent run."""


@dataclass(frozen=True, slots=True)
class RunRecord:
    """`run.json`: everything about a run that is not the measurement itself."""

    seed_set: SeedSet
    #: When the sweep started, ISO 8601 UTC.
    started_at: str
    #: Wall-clock seconds per episode, in run order.
    episode_durations: tuple[float, ...]
    host: Host
    #: The command line, as `fathomline <argv>`.
    argv: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PersistedRun:
    result: RunResult
    record: RunRecord
    #: Per episode, in run order; each hashes to that episode's `action_hash`.
    trajectories: tuple[tuple[Action, ...], ...]


def _refuse_symlink(path: Path) -> None:
    if path.is_symlink():
        raise RunDirError(f"{path}: symlinks are forbidden inside a run directory")


def _pack_uniform_actions_hex(actions: tuple[Action, ...]) -> str:
    arr = array.array("d", itertools.chain.from_iterable(actions))
    if sys.byteorder != "little":  # pragma: no cover - big-endian host only
        arr.byteswap()
    return arr.tobytes().hex()


def write_run(
    run_dir: Path,
    sweep: Sweep,
    *,
    seed_set: SeedSet,
    host: Host,
    started_at: str,
    argv: Sequence[str],
) -> Path:
    """Persist `sweep` as a new run directory and return its path."""
    if not run_dir.name or run_dir.name in (".", ".."):
        raise RunDirError(f"run_dir must have a valid directory name, got {run_dir!r}")
    seeds = sweep.result.manifest.seeds
    if not seeds or len(set(seeds)) != len(seeds):
        raise RunDirError(f"manifest seeds must be non-empty and unique, got {seeds}")
    if seeds != seed_set.seeds:
        raise RunDirError(
            f"the sweep ran seeds {seeds}, not seed set {seed_set.name!r} {seed_set.seeds}"
        )
    if run_dir.is_symlink() or run_dir.exists():
        raise RunDirError(f"{run_dir} already exists; a persisted run is never overwritten")

    record = RunRecord(
        seed_set=seed_set,
        started_at=started_at,
        episode_durations=sweep.durations,
        host=host,
        argv=tuple(argv),
    )
    staging = run_dir.with_name(f".{run_dir.name}.partial")
    _refuse_symlink(staging)
    if staging.exists():
        shutil.rmtree(staging)
    (staging / TRAJECTORIES_DIRNAME).mkdir(parents=True)
    _write_json(staging / RESULT_FILENAME, to_document(sweep.result))
    _write_json(staging / RUN_FILENAME, _record_document(record))
    use_fast_encode = _encode is _DEFAULT_ENCODE
    traj_dir = staging / TRAJECTORIES_DIRNAME

    def write_one(pair: tuple[EpisodeResult, tuple[Action, ...]]) -> None:
        episode, actions = pair
        traj_path = traj_dir / f"{episode.seed}.json"
        if (
            use_fast_encode
            and actions
            and (dim := len(actions[0])) > 0
            and all(len(action) == dim for action in actions)
        ):
            hex_all = _pack_uniform_actions_hex(actions)
            step_hex = dim * 16
            joined = '", "'.join(
                hex_all[off : off + step_hex] for off in range(0, len(hex_all), step_hex)
            )
            traj_path.write_text(
                f'{{"seed": {episode.seed}, "actions": ["{joined}"]}}\n',
                encoding="utf-8",
                newline="\n",
            )
        else:
            _write_json(
                traj_path,
                {"seed": episode.seed, "actions": [_encode(action) for action in actions]},
                indent=None,
            )

    def verify_one(episode: EpisodeResult) -> None:
        _read_trajectory(
            traj_dir / f"{episode.seed}.json", episode, decode=False, check_symlink=False
        )

    pairs = list(zip(sweep.result.episodes, sweep.trajectories, strict=True))
    if len(pairs) > 1:
        with ThreadPoolExecutor(max_workers=min(8, len(pairs))) as pool:
            list(pool.map(write_one, pairs))
            # A directory that exists must read back; validate without retaining float tuples.
            staged_result, _ = _validate_run_metadata(staging)
            list(pool.map(verify_one, staged_result.episodes))
    else:
        for pair in pairs:
            write_one(pair)
        staged_result, _ = _validate_run_metadata(staging)
        for episode in staged_result.episodes:
            verify_one(episode)
    os.replace(staging, run_dir)
    return run_dir


def read_run(run_dir: Path, *, decode_trajectories: bool = True) -> PersistedRun:
    """Read a run directory back, refusing one that is incomplete or inconsistent."""
    _refuse_symlink(run_dir)
    result, record = _validate_run_metadata(run_dir)
    traj_dir = run_dir / TRAJECTORIES_DIRNAME
    _check_trajectories_dir(traj_dir, result)

    def read_one(episode: EpisodeResult) -> tuple[Action, ...]:
        return _read_trajectory(
            traj_dir / f"{episode.seed}.json",
            episode,
            decode=decode_trajectories,
            check_symlink=False,
        )

    if len(result.episodes) > 1:
        with ThreadPoolExecutor(max_workers=min(8, len(result.episodes))) as pool:
            trajectories = tuple(pool.map(read_one, result.episodes))
    else:
        trajectories = tuple(read_one(episode) for episode in result.episodes)
    return PersistedRun(result=result, record=record, trajectories=trajectories)


def _check_trajectories_dir(traj_dir: Path, result: RunResult) -> None:
    _refuse_symlink(traj_dir)
    if not traj_dir.is_dir():
        return  # individual _read_trajectory calls report the exact missing file
    expected = {f"{episode.seed}.json" for episode in result.episodes}
    unexpected: list[str] = []
    # Opening the directory, advancing the iterator and `is_symlink` can each raise OSError.
    try:
        with os.scandir(traj_dir) as entries:
            for entry in entries:
                if entry.is_symlink():
                    raise RunDirError(
                        f"{Path(entry.path)}: symlinks are forbidden inside a run directory"
                    )
                if entry.name not in expected:
                    unexpected.append(entry.name)
    except OSError as exc:
        raise RunDirError(f"cannot list {traj_dir}: {exc}") from exc
    if unexpected:
        raise RunDirError(f"{traj_dir}: unexpected trajectory file(s): {sorted(unexpected)}")


def _validate_run_metadata(run_dir: Path) -> tuple[RunResult, RunRecord]:
    result = _read_result(run_dir / RESULT_FILENAME)
    record = _read_record(run_dir / RUN_FILENAME)
    if not result.manifest.seeds:
        raise RunDirError(f"{run_dir}: {RESULT_FILENAME} declares no seeds")
    if len(set(result.manifest.seeds)) != len(result.manifest.seeds):
        counts = Counter(result.manifest.seeds)
        repeated = sorted(seed for seed, count in counts.items() if count > 1)
        raise RunDirError(f"{run_dir}: {RESULT_FILENAME} declares repeated seeds {repeated}")
    if result.manifest.max_steps < 1:
        raise RunDirError(
            f"{run_dir}: {RESULT_FILENAME} has max_steps={result.manifest.max_steps}, "
            "must be at least 1"
        )
    overlong = [e.seed for e in result.episodes if e.steps > result.manifest.max_steps]
    if overlong:
        raise RunDirError(
            f"{run_dir}: {RESULT_FILENAME} has episodes for seeds {overlong} "
            f"longer than max_steps={result.manifest.max_steps}"
        )
    ran = tuple(episode.seed for episode in result.episodes)
    if ran != result.manifest.seeds:
        raise RunDirError(
            f"{run_dir}: {RESULT_FILENAME} has episodes for seeds {ran} "
            f"but its manifest declares {result.manifest.seeds}"
        )
    if record.seed_set.seeds != result.manifest.seeds:
        raise RunDirError(
            f"{run_dir}: {RUN_FILENAME} declares seeds {record.seed_set.seeds} "
            f"but {RESULT_FILENAME} ran {result.manifest.seeds}"
        )
    if len(record.episode_durations) != len(result.episodes):
        raise RunDirError(
            f"{run_dir}: {len(record.episode_durations)} episode durations "
            f"for {len(result.episodes)} episodes"
        )
    return result, record


@functools.cache
def _floats(length: int) -> struct.Struct:
    return struct.Struct(f"<{length}d")


@functools.cache
def _framed_floats(length: int) -> struct.Struct:
    return struct.Struct(f"<4x{length}d")


def _encode(action: Action) -> str:
    """The action's float64s, little-endian, as hex: the bytes `action_hash` consumes."""
    return _floats(len(action)).pack(*action).hex()


_DEFAULT_ENCODE = _encode


def _decode(raw: bytes) -> Action:
    if len(raw) % 8:
        raise ValueError(f"{len(raw)} bytes is not a whole number of float64s")
    return _floats(len(raw) // 8).unpack(raw)


def _write_json(path: Path, document: object, *, indent: int | None = 2) -> None:
    # `newline`: the same bytes on every OS, not CRLF on Windows.
    path.write_text(json.dumps(document, indent=indent) + "\n", encoding="utf-8", newline="\n")


def _record_document(record: RunRecord) -> dict[str, Any]:
    return {
        "run_schema_version": RUN_SCHEMA_VERSION,
        "seed_set": {
            "name": record.seed_set.name,
            "description": record.seed_set.description,
            "seeds": list(record.seed_set.seeds),
            "digest": record.seed_set.digest,
        },
        "started_at": record.started_at,
        "episode_durations": list(record.episode_durations),
        # Shallow, unlike `dataclasses.asdict`: Host holds no dataclasses, and the
        # document is serialized at once, so there is nothing to deep-copy.
        "host": {field.name: getattr(record.host, field.name) for field in _HOST_FIELDS},
        "argv": list(record.argv),
    }


def _read_object(path: Path, *, check_symlink: bool = True) -> Mapping[str, Any]:
    if check_symlink:
        _refuse_symlink(path)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RunDirError(f"cannot read {path}: {exc.strerror}") from exc
    except UnicodeDecodeError as exc:
        raise RunDirError(f"{path}: not valid UTF-8: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RunDirError(f"{path}: not valid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise RunDirError(f"{path}: not a JSON object")
    return document


def _read_result(path: Path) -> RunResult:
    try:
        return from_document(_read_object(path))
    except SchemaError as exc:
        raise RunDirError(f"{path}: {exc}") from exc
    except (KeyError, TypeError) as exc:
        raise RunDirError(f"{path}: malformed result: {exc!r}") from exc


def _read_record(path: Path) -> RunRecord:
    document = _read_object(path)
    version = document.get("run_schema_version")
    if isinstance(version, bool) or version != RUN_SCHEMA_VERSION:
        raise RunDirError(
            f"{path}: unsupported run_schema_version {version!r}; expected {RUN_SCHEMA_VERSION}"
        )
    try:
        declared = document["seed_set"]
        raw_seeds = declared["seeds"]
        if not isinstance(raw_seeds, list) or any(
            isinstance(seed, bool) or not isinstance(seed, int) for seed in raw_seeds
        ):
            raise TypeError(f"seed_set.seeds must be a list of integers, got {raw_seeds!r}")
        if not isinstance(declared["name"], str) or not isinstance(declared["description"], str):
            raise TypeError("seed_set name and description must be strings")
        seed_set = SeedSet(
            name=declared["name"],
            seeds=tuple(raw_seeds),
            description=declared["description"],
        )
        raw_durations = document["episode_durations"]
        if not isinstance(raw_durations, list) or any(
            isinstance(d, bool) or not isinstance(d, int | float) or not math.isfinite(d)
            for d in raw_durations
        ):
            raise TypeError("episode_durations must be a list of finite numbers")
        started_at = document["started_at"]
        if not isinstance(started_at, str):
            raise TypeError("started_at must be a string")
        raw_argv = document["argv"]
        if not isinstance(raw_argv, list) or not all(isinstance(a, str) for a in raw_argv):
            raise TypeError("argv must be a list of strings")
        host_raw = document["host"]
        threading_env = host_raw.get("threading_env", {}) if isinstance(host_raw, Mapping) else None
        if (
            not isinstance(host_raw, Mapping)
            or not all(
                isinstance(host_raw[k], str)
                for k in ("platform", "machine", "cpu_model", "python_version")
            )
            or not isinstance(host_raw["cpu_flags"], list)
            or not all(isinstance(f, str) for f in host_raw["cpu_flags"])
            or not isinstance(threading_env, Mapping)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in threading_env.items())
        ):
            raise TypeError("malformed host block")
        record = RunRecord(
            seed_set=seed_set,
            started_at=started_at,
            episode_durations=tuple(float(d) for d in raw_durations),
            host=Host(**{**host_raw, "cpu_flags": tuple(host_raw["cpu_flags"])}),
            argv=tuple(raw_argv),
        )
        digest = declared["digest"]
    except (KeyError, TypeError, OverflowError) as exc:  # Overflow: a duration past float64
        raise RunDirError(f"{path}: malformed run record: {exc!r}") from exc
    if digest != seed_set.digest:
        raise RunDirError(
            f"{path}: seed set {seed_set.name!r} hashes to {seed_set.digest}, "
            f"but the record says {digest!r}"
        )
    return record


def _read_trajectory(
    path: Path, episode: EpisodeResult, *, decode: bool = True, check_symlink: bool = True
) -> tuple[Action, ...]:
    document = _read_object(path, check_symlink=check_symlink)
    # The stored bytes are the ones `action_hash` packs, so they are hashed as read
    # (each after its length prefix) rather than unpacked and packed again.
    recomputed: str | None = None
    try:
        raw_actions = document["actions"]
        actions: tuple[Action, ...] | None = None
        if (
            isinstance(raw_actions, list)
            and raw_actions
            and isinstance(raw_actions[0], str)
            and (hex_len := len(raw_actions[0])) > 0
            and hex_len % 16 == 0
            and all(isinstance(text, str) and len(text) == hex_len for text in raw_actions)
        ):
            byte_len = hex_len // 2
            dim = byte_len // 8
            prefix_hex = _LENGTH.pack(dim).hex()
            framed = bytes.fromhex(prefix_hex + prefix_hex.join(raw_actions))
            if len(framed) == len(raw_actions) * (4 + byte_len):
                recomputed = hashlib.sha256(framed).hexdigest()
                actions = tuple(_framed_floats(dim).iter_unpack(framed)) if decode else ()
                action_count = len(raw_actions)
        if actions is None:
            digest = hashlib.sha256()
            decoded: list[Action] = []
            for text in raw_actions:
                raw = bytes.fromhex(text)
                action = _decode(raw)
                digest.update(_LENGTH.pack(len(action)))
                digest.update(raw)
                if decode:
                    decoded.append(action)
            actions = tuple(decoded)
            action_count = len(raw_actions)
            recomputed = digest.hexdigest()
    except (KeyError, TypeError, ValueError) as exc:
        raise RunDirError(f"{path}: malformed trajectory: {exc!r}") from exc
    doc_seed = document.get("seed")
    if isinstance(doc_seed, bool) or doc_seed != episode.seed or action_count != episode.steps:
        raise RunDirError(
            f"{path}: expected {episode.steps} actions of seed {episode.seed}, "
            f"got {action_count} of seed {doc_seed!r}"
        )

    if recomputed != episode.action_hash:
        raise RunDirError(
            f"{path}: the actions hash to {recomputed}, "
            f"but episode {episode.seed} records {episode.action_hash}"
        )
    return actions
