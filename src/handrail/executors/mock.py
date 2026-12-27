"""Deterministic in-memory executor for tests and `handrail demo`."""

from __future__ import annotations

from typing import Sequence

from ..types import ActionResult, Frame


class MockExecutor:
    name = "mock"

    def __init__(
        self,
        frames: Sequence[Frame] | None = None,
        *,
        uncertain_on: Sequence[str] = (),
        fail_on: Sequence[str] = (),
    ):
        self._frames = list(frames) if frames else [Frame(b"\xff\xd8mock-frame", 1280, 800, "mock")]
        self._index = 0
        self.uncertain_on = set(uncertain_on)
        self.fail_on = set(fail_on)
        self.dispatched: list[str] = []

    def observe(self) -> Frame:
        frame = self._frames[min(self._index, len(self._frames) - 1)]
        self._index += 1
        return frame

    def act(self, lines: Sequence[str]) -> list[ActionResult]:
        out: list[ActionResult] = []
        for line in lines:
            self.dispatched.append(line)
            if line in self.uncertain_on:
                out.append(ActionResult(ok=False, uncertain=True, output="outcome unknown"))
            elif line in self.fail_on:
                out.append(ActionResult(ok=False, output="failed"))
            else:
                out.append(ActionResult(ok=True, output="ok"))
        return out

    def close(self) -> None:
        pass
