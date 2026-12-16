"""`Env` and `Policy` over LeRobot 0.6.1: SmolVLA on LIBERO `libero_object` task 0 (D1).

D3: fathomline owns the step loop. This module builds the same objects
`lerobot-eval` builds (`make_env`, `make_policy`, both processor pairs, the
`rename_map`) and exposes one step at a time; `lerobot_eval.rollout` is never
called. One setting differs from a default `lerobot-eval` run: the policy replans
every `pins.N_ACTION_STEPS` actions, not once per 50-action chunk. The split
follows what each half owns: the environment's processors run in `LeRobotEnv`,
the policy's in `LeRobotPolicy`, so an observation crossing the seam is the
LeRobot-format batch any LeRobot policy reads, and an action is the plain float
tuple the core hashes.

Linux only, and only in the container: it needs `--extra lerobot` and the
snapshots `warm.py` places at build time. It is omitted from the unit job's
coverage gate (D11) and exercised by the CI `container` job instead.
"""

from __future__ import annotations

import dataclasses
import enum
import hashlib
import importlib.metadata
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import torch
from lerobot.configs.policies import PreTrainedConfig
from lerobot.envs import make_env, make_env_config, make_env_pre_post_processors
from lerobot.envs import preprocess_observation as _preprocess_observation
from lerobot.envs.utils import NEW_ROLLOUT_OPTION
from lerobot.policies import make_policy, make_pre_post_processors
from lerobot.utils.constants import ACTION
from lerobot.utils.random_utils import set_seed

from fathomline.adapters.lerobot import pins
from fathomline.core.types import Action, ArtifactRef, Observation, Transition

if TYPE_CHECKING:
    from fathomline.monitors.framework import MonitorSuite

__all__ = [
    "THIRD_PERSON_CAMERA",
    "LeRobotEnv",
    "LeRobotPolicy",
    "frame_statistics",
    "load_fixture",
    "load_monitors",
]


class LeRobotEnv:
    """One LIBERO task behind a one-wide `SyncVectorEnv`, as `lerobot-eval` builds it.

    The episode's initial state is a function of the seed alone, `seed % n`, over
    the task's `n` fixed benchmark init states. LeRobot instead advances a
    counter on every reset, which would make an episode's outcome depend on how
    many episodes ran before it in the same process. With the default seed set
    (1000, 1001, ...) and `libero_object`'s 50 init states, the two agree.
    """

    def __init__(
        self,
        vec_env: Any,
        preprocessor: Any,
        postprocessor: Any,
        *,
        task_description: str,
        ref: ArtifactRef,
    ) -> None:
        self._vec_env = vec_env
        self._preprocessor = preprocessor
        self._postprocessor = postprocessor
        self._task_description = task_description
        self._ref = ref

    @property
    def ref(self) -> ArtifactRef:
        return self._ref

    @property
    def max_steps(self) -> int:
        """LeRobot's per-suite episode limit (280 for `libero_object`)."""
        return int(self._vec_env.call("_max_episode_steps")[0])

    def reset(self, seed: int) -> Observation:
        sub_env = self._vec_env.envs[0]
        init_states = sub_env._init_states
        if init_states is not None:
            sub_env.init_state_id = seed % len(init_states)
        raw, _info = self._vec_env.reset(seed=[seed], options={NEW_ROLLOUT_OPTION: True})
        return self._observe(raw)

    def step(self, action: Action) -> Transition:
        batch = {ACTION: torch.tensor([action], dtype=torch.float32)}
        sent = self._postprocessor(batch)[ACTION].to("cpu").numpy()
        raw, reward, terminated, truncated, info = self._vec_env.step(sent)
        return Transition(
            observation=self._observe(raw),
            reward=float(reward[0]),
            done=bool(terminated[0] or truncated[0]),
            success=_is_success(info),
        )

    def close(self) -> None:
        self._vec_env.close()

    def loaded_pipeline(self) -> dict[str, str]:
        """A digest of the camera wiring as loaded: which simulator camera feeds which image key."""
        sub_env = self._vec_env.envs[0]
        cameras = {"names": sub_env.camera_name, "mapping": sub_env.camera_name_mapping}
        return {"env.cameras": _digest(cameras)}

    def _observe(self, raw: Any) -> Observation:
        observation = _preprocess_observation(raw)
        observation["task"] = [self._task_description]
        processed: dict[str, object] = self._preprocessor(observation)
        return processed


def _is_success(info: Mapping[str, Any]) -> bool:
    """Read success the way `lerobot_eval.rollout` does, for a one-wide vector env."""
    final_info = info.get("final_info")
    if isinstance(final_info, Mapping):
        return bool(final_info.get("is_success", [False])[0])
    if "is_success" in info:
        return bool(info["is_success"][0])
    return False


class LeRobotPolicy:
    """A pretrained LeRobot policy with its own pre- and post-processors.

    `reset(seed)` reseeds Python, NumPy and torch, so the flow-matching noise an
    episode samples depends on its seed and not on what ran before it.
    """

    def __init__(
        self, policy: Any, preprocessor: Any, postprocessor: Any, *, ref: ArtifactRef
    ) -> None:
        self._policy = policy
        self._preprocessor = preprocessor
        self._postprocessor = postprocessor
        self._ref = ref

    @property
    def ref(self) -> ArtifactRef:
        return self._ref

    def reset(self, seed: int) -> None:
        set_seed(seed)
        self._policy.reset()

    def act(self, observation: Observation) -> Action:
        # A shallow copy: the observation is also the one monitors are handed.
        batch = self._preprocessor(dict(observation))
        with torch.inference_mode():
            action = self._policy.select_action(batch)
        values = self._postprocessor(action).to("cpu").numpy()
        if values.ndim != 2 or values.shape[0] != 1:
            raise ValueError(f"expected one action of shape (1, dim), got {values.shape}")
        return tuple(float(value) for value in values[0])

    def loaded_pipeline(self) -> dict[str, str]:
        """Digests of what the loaded processors use, read from memory, not from disk.

        The (un)normalizers are digested over their configuration, the tensors they apply
        and the stats those come from (`_stats_state`); the rename map over its pairs.
        A step that is missing digests as an empty list, so it differs from the pin too.
        """
        return {
            "policy.normalizer": _digest(
                [_stats_state(s) for s in _steps(self._preprocessor, "NormalizerProcessorStep")]
            ),
            "policy.unnormalizer": _digest(
                [_stats_state(s) for s in _steps(self._postprocessor, "UnnormalizerProcessorStep")]
            ),
            "policy.rename_map": _digest(
                [
                    s.rename_map
                    for s in _steps(self._preprocessor, "RenameObservationsProcessorStep")
                ]
            ),
        }


#: The third-person camera's key in the observation the env hands out.
THIRD_PERSON_CAMERA = "observation.images.image"


def frame_statistics(
    observation: Observation, *, camera: str = THIRD_PERSON_CAMERA
) -> dict[str, float]:
    """Brightness and noise of one camera's frame, in 0-255 gray levels (D10 condition 3).

    The envelope spike's two statistics, read from the tensor the policy is handed: the
    channel-mean gray level, and the mean absolute difference between horizontal neighbours,
    which sensor noise raises and dim light lowers. Defaults to the third-person camera.
    """
    image: Any = observation[camera]
    gray = image[0].float().mean(dim=0) * 255.0
    noise = (gray[:, 1:] - gray[:, :-1]).abs().mean()
    prefix = camera.rsplit(".", 1)[-1]
    return {f"{prefix}.brightness": float(gray.mean()), f"{prefix}.noise": float(noise)}


def load_monitors(env: Any, policy: Any) -> MonitorSuite:
    """The declared D10 monitor suite wired to this loaded fixture."""
    from fathomline.monitors import fixture_monitors

    def loaded_pipeline() -> dict[str, str]:
        return {**env.loaded_pipeline(), **policy.loaded_pipeline()}

    return fixture_monitors(
        loaded_pipeline=loaded_pipeline,
        frame_statistics=frame_statistics,
    )


def _steps(processor: Any, kind: str) -> list[Any]:
    return [step for step in processor.steps if type(step).__name__ == kind]


def _stats_state(step: Any) -> dict[str, Any]:
    """Everything an (un)normalizer reads when called: its configuration (eps, features, mode
    per feature type, which observation keys it normalizes), the tensors it applies, and the
    stats those tensors are rebuilt from when the step is moved."""
    return {"config": step.get_config(), "tensors": step._tensor_stats, "stats": step.stats}


def _digest(value: Any) -> str:
    """SHA-256 over a canonical encoding: mappings by sorted key, tensors by dtype, shape, bytes."""
    digest = hashlib.sha256()
    _feed(digest, value)
    return digest.hexdigest()


def _feed(digest: Any, value: Any) -> None:
    """Feed one value. A type with no canonical encoding here is refused, not repr'd: a repr can
    elide (large arrays) or embed a memory address (plain objects), and either would make the
    digest lossy or different on every load."""

    def text(item: str) -> None:
        data = item.encode()
        digest.update(f"{len(data)}:".encode() + data)

    if isinstance(value, Mapping):
        digest.update(b"{")
        for key in sorted(value, key=str):
            text(str(key))
            _feed(digest, value[key])
        digest.update(b"}")
    elif isinstance(value, list | tuple):
        digest.update(b"[")
        for item in value:
            _feed(digest, item)
        digest.update(b"]")
    elif isinstance(value, set | frozenset):
        _feed(digest, sorted(value, key=str))
    elif isinstance(value, torch.Tensor):
        tensor = value.detach().to("cpu").contiguous()
        text(f"tensor {tensor.dtype} {tuple(tensor.shape)}")
        digest.update(tensor.numpy().tobytes())
    elif type(value).__module__ == "numpy":
        # An array or scalar in the stats as loaded: encoded as the tensor it converts to.
        _feed(digest, torch.as_tensor(value))
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        text(type(value).__name__)
        _feed(
            digest, {field.name: getattr(value, field.name) for field in dataclasses.fields(value)}
        )
    elif value is None or isinstance(value, str | int | float | bool | enum.Enum):
        text(repr(value))
    else:
        raise TypeError(f"no canonical digest for a {type(value).__name__}")


def _installed(distribution: str) -> str:
    return importlib.metadata.version(distribution)


def load_fixture() -> tuple[LeRobotEnv, LeRobotPolicy, int]:
    """Build the D1 fixture from the pinned, digest-checked snapshots in the image.

    Returns the env, the policy and the episode step limit. Runs offline: every
    path it reads is local, and the image sets `HF_HUB_OFFLINE=1`, so anything
    unpinned that tries the network fails instead of drifting.
    """
    lerobot_version = _installed("lerobot")
    if lerobot_version != pins.LEROBOT_VERSION:
        raise RuntimeError(
            f"lerobot {lerobot_version} is installed; the fixture pins {pins.LEROBOT_VERSION}"
        )

    dirs = pins.artifact_dirs()
    for pin, directory in dirs.items():
        pins.verify(pin, directory)
    policy_dir, vlm_dir = dirs[pins.POLICY], dirs[pins.VLM]

    env_cfg = make_env_config("libero", task=pins.SUITE, task_ids=[pins.TASK_ID])
    policy_cfg = PreTrainedConfig.from_pretrained(
        policy_dir,
        cli_overrides=[
            "--device=cpu",
            "--use_amp=false",
            # The pinned local snapshot instead of the repo id the checkpoint names.
            f"--vlm_model_name={vlm_dir}",
            f"--n_action_steps={pins.N_ACTION_STEPS}",
        ],
    )
    policy_cfg.pretrained_path = policy_dir

    vec_env = make_env(env_cfg, n_envs=1, use_async_envs=False)[pins.SUITE][pins.TASK_ID]
    env_preprocessor, env_postprocessor = make_env_pre_post_processors(
        env_cfg=env_cfg, policy_cfg=policy_cfg
    )
    policy = make_policy(cfg=policy_cfg, env_cfg=env_cfg, rename_map=pins.RENAME_MAP)
    policy.eval()
    preprocessor, postprocessor = make_pre_post_processors(
        policy_cfg=policy_cfg,
        pretrained_path=str(policy_dir),
        preprocessor_overrides={
            # The checkpoint ships `device: cuda`.
            "device_processor": {"device": "cpu"},
            "rename_observations_processor": {"rename_map": pins.RENAME_MAP},
            "tokenizer_processor": {"tokenizer_name": str(vlm_dir)},
        },
        postprocessor_overrides={"device_processor": {"device": "cpu"}},
    )

    env = LeRobotEnv(
        vec_env,
        env_preprocessor,
        env_postprocessor,
        task_description=str(vec_env.call("task_description")[0]),
        ref=ArtifactRef(
            name=f"libero/{pins.SUITE}/{pins.TASK_ID}",
            revision=(
                f"lerobot=={lerobot_version} hf-libero=={_installed('hf-libero')} "
                f"{pins.LIBERO_ASSETS.repo_id}@{pins.LIBERO_ASSETS.revision}"
            ),
        ),
    )
    agent = LeRobotPolicy(
        policy,
        preprocessor,
        postprocessor,
        ref=ArtifactRef(
            name=pins.POLICY.repo_id,
            revision=(
                f"{pins.POLICY.revision} {pins.VLM.repo_id}@{pins.VLM.revision} "
                f"n_action_steps={pins.N_ACTION_STEPS}"
            ),
        ),
    )
    return env, agent, env.max_steps
