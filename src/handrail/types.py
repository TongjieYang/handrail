"""Core data types for Handrail's control plane."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


class TaskState(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    AWAITING_INPUT = "awaiting_input"  # needs a human approval or a reconciliation
    STOPPED = "stopped"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class Observation:
    """A screen capture with an identity and a version.

    Actions must carry the ref of the observation they were chosen from; the
    runtime refuses an action whose ref is not the current one.
    """

    id: str
    version: int
    width: int
    height: int
    digest: str
    captured_at: float
    label: str = ""
    seq: int | None = None

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"


@dataclass(frozen=True)
class Action:
    """One Freefall-style command line plus what the gate needs to judge it."""

    line: str
    observation_ref: str | None = None
    target_name: str | None = None
    target_kind: str | None = None
    note: str = ""

    def canonical(self) -> str:
        payload = {
            "line": self.line,
            "observation_ref": self.observation_ref or "",
            "target_name": self.target_name or "",
            "target_kind": self.target_kind or "",
        }
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def digest(self) -> str:
        return hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reasons: tuple[str, ...]
    fast_path: bool = False
    risk: float | None = None


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str


@dataclass
class Step:
    id: str
    title: str
    requirements: list[Requirement] = field(default_factory=list)
    status: str = StepStatus.PENDING.value


@dataclass
class Plan:
    goal: str
    steps: list[Step]


@dataclass(frozen=True)
class Citation:
    """A requirement -> observation citation produced by the assessor."""

    requirement_id: str
    observation_id: str
    note: str = ""


@dataclass(frozen=True)
class Frame:
    data: bytes
    width: int
    height: int
    label: str = ""
    seq: int | None = None


@dataclass(frozen=True)
class ActionResult:
    ok: bool
    output: str = ""
    uncertain: bool = False  # outcome unknown: reconcile, never replay


@dataclass
class ApprovalRequest:
    id: str
    action_digest: str
    action_line: str
    observation_ref: str | None
    reasons: tuple[str, ...]
    state: str = "pending"  # pending | granted | denied | expired | used
    granted_by: str | None = None


@dataclass
class TaskResult:
    state: TaskState
    reason: str = ""
    problems: list[str] = field(default_factory=list)
    pending_approval: ApprovalRequest | None = None
