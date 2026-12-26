"""Observation shift (ruling D10, condition 3): frame statistics held to declared bands.

A coarse detector by design. It catches what moves cheap image statistics, such
as lighting and sensor noise, for a fraction of a percent of a step. It misses
anything that leaves them alone. It does not catch a camera swap at the first
frame, where both views look alike; a swapped episode may be flagged later, as
the wrist view's fine detail drops, but that is incidental and not to be
relied on.

Which statistics, computed how, is the adapter's to say: it owns the image
tensors. This module only holds each value to its band.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence

from fathomline.core.types import Flag, Observation, StepRecord

_MISSING = object()


class FrameBand:
    """Flags any step whose frame statistics leave their declared bands.

    `extract` turns the observation the policy was shown into named statistics.
    Each declared statistic must be in its closed band `[low, high]`; NaN and
    infinity are outside. A declared statistic the extractor did not return is
    refused rather than passed.
    """

    def __init__(
        self,
        *,
        bands: Mapping[str, tuple[float, float]],
        extract: Callable[[Observation], Mapping[str, float]],
        name: str = "observation-shift",
    ) -> None:
        if not bands:
            raise ValueError("a FrameBand needs at least one band")
        for stat, (low, high) in bands.items():
            if (
                isinstance(low, bool)
                or isinstance(high, bool)
                or not (math.isfinite(low) and math.isfinite(high) and low < high)
            ):
                raise ValueError(
                    f"band for {stat} must be finite with low < high, got {(low, high)}"
                )
        self._items = tuple(bands.items())
        self._extract = extract
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def on_step(self, record: StepRecord) -> Sequence[Flag]:
        stats = self._extract(record.observation)
        # Allocated on the first value outside its band only: almost every step is clean.
        outside: list[str] | None = None
        for stat, (low, high) in self._items:
            raw = stats.get(stat, _MISSING)
            raw_type = type(raw)
            if (
                raw_type is float
                or raw_type is int
                or (isinstance(raw, int | float) and not isinstance(raw, bool))
            ):
                if not low <= raw <= high:  # type: ignore[operator]
                    if outside is None:
                        outside = []
                    # Exact values: rounded, a value just outside would read as on the edge.
                    outside.append(f"{stat} = {raw!r} not in [{low!r}, {high!r}]")
            elif raw is _MISSING:
                raise ValueError(
                    f"monitor {self._name!r} holds {stat} to a band, but the extractor "
                    f"returned no {stat} for step {record.index}"
                )
            else:
                raise TypeError(f"monitor {self._name!r} requires numeric {stat}, got {raw!r}")
        if outside is None:
            return ()
        return [
            Flag(
                monitor=self._name,
                step=record.index,
                reason="frame statistics outside the declared band: " + "; ".join(outside),
            )
        ]
