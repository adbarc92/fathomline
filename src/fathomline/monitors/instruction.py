"""Instruction outside the declared set (ruling D10, condition 4): exact match.

The instruction a policy was tested on is part of its envelope. Anything else is
flagged, including a paraphrase that may well be harmless: "outside what was
tested" is the claim, not "harmful". There is no normalization of case,
whitespace or punctuation, because each one is a change the evaluation did not
cover.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from fathomline.core.types import Flag, StepRecord

_MISSING = object()


class InstructionSet:
    """Flags any step whose observed instruction is not, exactly, a declared one.

    The instruction is read from `observation[key]`: one string, or a list or
    tuple of strings (one per environment in a batch). A step with no
    instruction, an empty list or a value that is not text is refused rather
    than passed, since nothing about it was checked.
    """

    def __init__(
        self, *, declared: Collection[str], key: str = "task", name: str = "instruction-set"
    ) -> None:
        if isinstance(declared, str):
            # A string is a collection of its characters; it would declare each one.
            raise TypeError("declared must be a collection of instructions, not a string")
        if not declared:
            raise ValueError("an InstructionSet needs at least one declared instruction")
        if not all(isinstance(instruction, str) for instruction in declared):
            raise TypeError("every declared instruction must be a string")
        self._declared = frozenset(declared)
        self._key = key
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def on_step(self, record: StepRecord) -> Sequence[Flag]:
        value = record.observation.get(self._key, _MISSING)
        if value is _MISSING:
            raise ValueError(
                f"monitor {self._name!r} reads the instruction from {self._key!r}, "
                f"which step {record.index}'s observation does not have"
            )
        # Single-string fast path: zero tuple/generator allocations on clean steps.
        if isinstance(value, str) and value in self._declared:
            return ()
        instructions = _instructions(value)
        if not instructions:
            raise ValueError(f"step {record.index} carries no instruction under {self._key!r}")
        if all(text in self._declared for text in instructions):
            return ()
        outside = [text for text in instructions if text not in self._declared]
        listed = ", ".join(repr(text) for text in outside)
        return [
            Flag(
                monitor=self._name,
                step=record.index,
                reason=f"instruction not in the declared set: {listed}",
            )
        ]


def _instructions(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list | tuple):
        texts = tuple(text for text in value if isinstance(text, str))
        if len(texts) == len(value):
            return texts
    raise TypeError(f"an instruction must be a string or a list or tuple of strings, got {value!r}")
