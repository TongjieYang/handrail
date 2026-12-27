"""Deterministic action source for tests and demos."""

from __future__ import annotations

from typing import Mapping, Sequence

from ..types import Action, Frame, Observation, Step


class ScriptedSource:
    def __init__(self, actions: Mapping[str, Sequence[Action]]):
        self._queues: dict[str, list[Action]] = {key: list(value) for key, value in actions.items()}

    def next_action(self, step: Step, observation: Observation, frame: Frame, history: Sequence[str]) -> Action | None:
        queue = self._queues.get(step.id)
        if not queue:
            return None
        return queue.pop(0)
