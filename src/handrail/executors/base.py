"""Executor protocol: something that can observe a screen and act on it."""

from __future__ import annotations

from typing import Protocol, Sequence, runtime_checkable

from ..types import ActionResult, Frame


@runtime_checkable
class Executor(Protocol):
    name: str

    def observe(self) -> Frame: ...

    def act(self, lines: Sequence[str]) -> list[ActionResult]: ...

    def close(self) -> None: ...
