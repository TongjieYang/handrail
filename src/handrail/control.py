"""Task runtime: the orchestrator that owns task state (NOCA's five controls).

The model proposes; this runtime decides what takes effect:

* observe -> a fresh Observation (id + version) is recorded in the journal;
* the action source proposes one action, bound to that observation;
* a stale binding is refused (observation-bound actions);
* the safety gate returns allow / confirm / deny;
* confirm needs an exact-call approval consumed once;
* the intent is journaled before dispatch (so an uncertain outcome can be
  reconciled instead of replayed);
* completion requires evidence for every requirement, with no unresolved
  outcomes (evidence-gated completion).
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, replace
from typing import Callable, Protocol, Sequence

from .approvals import ApprovalError, ApprovalStore
from .evidence import check_completion
from .gate import SafetyGate
from .journal import Journal
from .types import (
    ActionResult,
    Action,
    ApprovalRequest,
    Citation,
    Frame,
    Observation,
    Plan,
    Requirement,
    Step,
    StepStatus,
    TaskResult,
    TaskState,
    Verdict,
)


class ActionSource(Protocol):
    """Proposes the next action for a step given the current observation.

    Return ``None`` when the step has no more actions to propose.
    """

    def next_action(
        self, step: Step, observation: Observation, frame: Frame, history: Sequence[str]
    ) -> Action | None: ...


Approver = Callable[[ApprovalRequest], bool]
Assessor = Callable[[Plan, list[Observation]], list[Citation]]


@dataclass
class RuntimeConfig:
    max_observations: int = 30
    max_actions: int = 40
    max_confirm_requests: int = 10
    # After a human grants a CONFIRM approval, observe once more: if the screen
    # digest changed since the approved observation, refuse and fail closed.
    recheck_after_approval: bool = True


class BudgetExceeded(RuntimeError):
    pass


class TaskRuntime:
    def __init__(
        self,
        plan: Plan,
        executor,
        journal: Journal,
        *,
        source: ActionSource,
        gate: SafetyGate | None = None,
        approvals: ApprovalStore | None = None,
        config: RuntimeConfig | None = None,
        approver: Approver | None = None,
        assessor: Assessor | None = None,
    ):
        self.plan = plan
        self.executor = executor
        self.journal = journal
        self.source = source
        self.gate = gate or SafetyGate()
        self.approvals = approvals or ApprovalStore(journal)
        self.config = config or RuntimeConfig()
        self.approver = approver
        self.assessor = assessor
        self.observations: dict[str, Observation] = {}
        self.frames: dict[str, Frame] = {}
        self.history: list[str] = []
        self._obs_seq = 0
        self._actions = 0
        self._confirms = 0

    # -- observations ---------------------------------------------------

    def _observe(self) -> tuple[Observation, Frame]:
        if len(self.observations) >= self.config.max_observations:
            raise BudgetExceeded("max_observations")
        frame = self.executor.observe()
        self._obs_seq += 1
        obs = Observation(
            id=f"obs-{self._obs_seq:04d}",
            version=self._obs_seq,
            width=frame.width,
            height=frame.height,
            digest=hashlib.sha256(frame.data).hexdigest(),
            captured_at=round(time.time(), 3),
            label=frame.label,
            seq=frame.seq,
        )
        self.observations[obs.id] = obs
        self.frames[obs.id] = frame
        self.journal.append(
            "observation",
            id=obs.id,
            version=obs.version,
            ref=obs.ref,
            digest=obs.digest,
            width=obs.width,
            height=obs.height,
            label=obs.label,
            seq=obs.seq,
        )
        return obs, frame

    # -- run ------------------------------------------------------------

    def run(self) -> TaskResult:
        self._validate_plan()
        self.journal.append("task.created", goal=self.plan.goal, steps=[step.id for step in self.plan.steps])
        try:
            for step in self.plan.steps:
                result = self._run_step(step)
                if result is not None:
                    return result
            citations = list(self.assessor(self.plan, list(self.observations.values()))) if self.assessor else []
            ok, problems = check_completion(self.plan, citations, self.observations, self.journal)
            self.journal.append(
                "assessment",
                ok=ok,
                citations=[
                    {"requirement_id": c.requirement_id, "observation_id": c.observation_id, "note": c.note}
                    for c in citations
                ],
                problems=problems,
            )
            if ok:
                self.journal.append("task.succeeded")
                return TaskResult(TaskState.SUCCEEDED)
            self.journal.append("task.failed", reason="evidence_gate", problems=problems)
            return TaskResult(TaskState.FAILED, reason="evidence_gate", problems=problems)
        except BudgetExceeded as exc:
            self.journal.append("task.failed", reason=f"budget:{exc}")
            return TaskResult(TaskState.FAILED, reason=f"budget:{exc}")

    def _validate_plan(self) -> None:
        seen_req: set[str] = set()
        for step in self.plan.steps:
            for req in step.requirements:
                if req.id in seen_req:
                    raise ValueError(f"duplicate requirement id: {req.id}")
                seen_req.add(req.id)

    def _run_step(self, step: Step) -> TaskResult | None:
        step.status = StepStatus.RUNNING.value
        while True:
            obs, frame = self._observe()
            action = self.source.next_action(step, obs, frame, list(self.history))
            if action is None:
                break
            result = self._execute(step, action, obs)
            if result is not None:
                return result
        step.status = StepStatus.SUCCEEDED.value
        self.journal.append("step.succeeded", step=step.id)
        return None

    def _fail(self, step: Step, state_reason: str, *, status: StepStatus = StepStatus.BLOCKED) -> TaskResult:
        step.status = status.value
        self.journal.append("task.failed", reason=state_reason)
        return TaskResult(TaskState.FAILED, reason=state_reason)

    def _execute(self, step: Step, action: Action, obs: Observation) -> TaskResult | None:
        if self._actions >= self.config.max_actions:
            raise BudgetExceeded("max_actions")

        # 1. Observation-bound actions: the action must reference the current observation.
        if action.observation_ref is None:
            action = replace(action, observation_ref=obs.ref)
        if action.observation_ref != obs.ref:
            self.journal.append(
                "action.refused",
                reason="stale-observation",
                action=action.line,
                bound=action.observation_ref,
                current=obs.ref,
            )
            obs, _frame = self._observe()  # re-observe once; never run a stale action
            if action.observation_ref != obs.ref:
                self.journal.append("step.blocked", step=step.id, reason="stale-observation")
                return self._fail(step, "stale_observation")

        # 2. Command-level gate.
        decision = self.gate.check(action)
        self.journal.append(
            "gate.decision",
            action=action.line,
            verdict=decision.verdict.value,
            reasons=list(decision.reasons),
            fast_path=decision.fast_path,
            risk=decision.risk,
        )
        if decision.verdict == Verdict.DENY:
            self.journal.append(
                "action.refused", reason="gate-deny", action=action.line, reasons=list(decision.reasons)
            )
            self.journal.append("step.blocked", step=step.id, reason="gate-deny")
            return self._fail(step, "gate_denied")
        if decision.verdict == Verdict.CONFIRM:
            if self._confirms >= self.config.max_confirm_requests:
                raise BudgetExceeded("max_confirm_requests")
            self._confirms += 1
            req = self.approvals.request(action, obs.ref, decision.reasons)
            if self.approver is None:
                return TaskResult(TaskState.AWAITING_INPUT, reason="approval_required", pending_approval=req)
            if not self.approver(req):
                self.approvals.decide(req.id, False)
                self.journal.append("step.blocked", step=step.id, reason="approval-denied")
                return self._fail(step, "approval_denied")
            self.approvals.decide(req.id, True, by="user")
            try:
                self.approvals.consume(req.id, action.digest(), obs.ref)
            except ApprovalError as exc:
                self.journal.append(
                    "action.refused", reason="approval-invalid", action=action.line, detail=str(exc)[:200]
                )
                self.journal.append("step.blocked", step=step.id, reason="approval-invalid")
                return self._fail(step, "approval_invalid")
            if self.config.recheck_after_approval:
                # Exact-call approvals are bound to the observation a person reviewed.
                # If the screen has changed while the person was deciding, the approval
                # no longer covers what is on screen: refuse and fail closed.
                recheck, _frame = self._observe()
                if recheck.digest != obs.digest:
                    self.journal.append(
                        "action.refused",
                        reason="observation-changed-after-approval",
                        action=action.line,
                        approved=obs.ref,
                        current=recheck.ref,
                    )
                    self.journal.append("step.blocked", step=step.id, reason="observation-changed-after-approval")
                    return self._fail(step, "observation_changed_after_approval")

        # 3. Reconciliation instead of replay: journal the intent before dispatch.
        intent = self.journal.append(
            "action.intent",
            step=step.id,
            action=action.line,
            digest=action.digest(),
            observation_ref=obs.ref,
            target_name=action.target_name,
            target_kind=action.target_kind,
        )

        # 4. Dispatch.
        try:
            results = self.executor.act([action.line])
            result = results[0] if results else ActionResult(ok=False, output="empty result", uncertain=True)
        except Exception as exc:  # noqa: BLE001 -- an exception means the outcome is unknown
            result = ActionResult(ok=False, output=f"{type(exc).__name__}: {exc}", uncertain=True)
        self.journal.append(
            "action.result",
            intent_seq=intent["seq"],
            ok=result.ok,
            uncertain=result.uncertain,
            output=(result.output or "")[:1000],
        )
        self._actions += 1
        self.history.append(f"{action.line} -> ok={result.ok} uncertain={result.uncertain}")
        if result.uncertain:
            self.journal.append("reconcile.required", intent_seq=intent["seq"])
            return TaskResult(TaskState.AWAITING_INPUT, reason="reconcile_required")
        if not result.ok:
            self.journal.append("step.failed", step=step.id, reason="executor-error")
            return self._fail(step, "executor_error", status=StepStatus.FAILED)
        return None
