"""Result schema v1: the JSON-shaped document a run is persisted as.

The version is checked on the way in. A reader that guesses at a document it
does not recognise would report numbers nobody measured in that shape.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from fathomline.core.types import ArtifactRef, EpisodeResult, Flag, RunManifest, RunResult

SCHEMA_VERSION = 1

_ACTION_HASH_RE = re.compile(r"^[0-9a-f]{64}\Z")


class SchemaError(ValueError):
    """The document is not a result this version can read."""


def to_document(result: RunResult) -> dict[str, Any]:
    # Built field by field rather than with `dataclasses.asdict`, which deep-copies
    # every value; the shape is the same, tuples included.
    manifest = result.manifest
    return {
        "schema_version": SCHEMA_VERSION,
        "manifest": {
            "fathomline_version": manifest.fathomline_version,
            "policy": {"name": manifest.policy.name, "revision": manifest.policy.revision},
            "env": {"name": manifest.env.name, "revision": manifest.env.revision},
            "seeds": tuple(manifest.seeds),
            "max_steps": manifest.max_steps,
            "python_version": manifest.python_version,
            "platform": manifest.platform,
        },
        "episodes": tuple(
            {
                "seed": episode.seed,
                "steps": episode.steps,
                "success": episode.success,
                "sum_reward": episode.sum_reward,
                "max_reward": episode.max_reward,
                "action_hash": episode.action_hash,
                "flags": tuple(
                    {"monitor": flag.monitor, "step": flag.step, "reason": flag.reason}
                    for flag in episode.flags
                ),
            }
            for episode in result.episodes
        ),
    }


def from_document(document: Mapping[str, Any]) -> RunResult:
    version = document.get("schema_version")
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        raise SchemaError(f"unsupported schema_version {version!r}; expected {SCHEMA_VERSION}")

    manifest = document["manifest"]
    if not isinstance(manifest, Mapping):
        raise SchemaError(f"malformed manifest: expected object, got {type(manifest).__name__}")
    raw_seeds = manifest["seeds"]
    if not isinstance(raw_seeds, list | tuple):
        raise SchemaError(f"manifest seeds must be a sequence, got {type(raw_seeds).__name__}")
    seeds = tuple(_int(seed, "manifest seed") for seed in raw_seeds)

    raw_episodes = document["episodes"]
    if not isinstance(raw_episodes, list | tuple):
        raise SchemaError(f"episodes must be a sequence, got {type(raw_episodes).__name__}")

    return RunResult(
        manifest=RunManifest(
            fathomline_version=_str(manifest["fathomline_version"], "fathomline_version"),
            policy=_artifact_ref(manifest["policy"], "policy"),
            env=_artifact_ref(manifest["env"], "env"),
            seeds=seeds,
            max_steps=_int(manifest["max_steps"], "max_steps"),
            python_version=_str(manifest["python_version"], "python_version"),
            platform=_str(manifest["platform"], "platform"),
        ),
        episodes=tuple(_episode(episode) for episode in raw_episodes),
    )


def _artifact_ref(value: object, label: str) -> ArtifactRef:
    if not isinstance(value, Mapping):
        raise SchemaError(f"malformed {label}: expected object, got {type(value).__name__}")
    ref = ArtifactRef(**value)
    return ArtifactRef(
        name=_str(ref.name, f"{label}.name"),
        revision=_str(ref.revision, f"{label}.revision"),
    )


def _episode(value: object) -> EpisodeResult:
    if not isinstance(value, Mapping):
        raise SchemaError(f"malformed episode: expected object, got {type(value).__name__}")
    raw_flags = value["flags"]
    if not isinstance(raw_flags, list | tuple):
        raise SchemaError(f"episode flags must be a sequence, got {type(raw_flags).__name__}")
    return EpisodeResult(
        seed=_int(value["seed"], "episode seed"),
        steps=_non_neg_int(value["steps"], "episode steps"),
        success=_success(value["success"]),
        sum_reward=_number(value["sum_reward"], "sum_reward"),
        max_reward=_number(value["max_reward"], "max_reward"),
        action_hash=_action_hash(value["action_hash"]),
        flags=tuple(_flag(flag) for flag in raw_flags),
    )


def _flag(value: object) -> Flag:
    if not isinstance(value, Mapping):
        raise SchemaError(f"malformed flag: expected object, got {type(value).__name__}")
    flag = Flag(**value)
    return Flag(
        monitor=_str(flag.monitor, "flag.monitor"),
        step=_non_neg_int(flag.step, "flag.step"),
        reason=_str(flag.reason, "flag.reason"),
    )


def _success(value: object) -> bool:
    # `bool` is a subclass of `int` in Python; a JSON `1` is not a success.
    if not isinstance(value, bool):
        raise SchemaError(f"episode success must be a boolean, got {value!r}")
    return value


def _int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SchemaError(f"{label} must be an integer, got {value!r}")
    return value


def _non_neg_int(value: object, label: str) -> int:
    number = _int(value, label)
    if number < 0:
        raise SchemaError(f"{label} must be non-negative, got {number}")
    return number


def _number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SchemaError(f"{label} must be a number, got {value!r}")
    try:
        return float(value)
    except OverflowError as exc:
        raise SchemaError(f"{label} is too large for a float") from exc


def _str(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise SchemaError(f"{label} must be a string, got {value!r}")
    return value


def _action_hash(value: object) -> str:
    if not isinstance(value, str) or _ACTION_HASH_RE.fullmatch(value) is None:
        raise SchemaError(f"action_hash must be 64 lowercase hex characters, got {value!r}")
    return value
