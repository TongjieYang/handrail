"""Exact-call approvals: bound to one action, its arguments and its observation."""

from __future__ import annotations

from .journal import Journal
from .types import Action, ApprovalRequest


class ApprovalError(RuntimeError):
    pass


class ApprovalStore:
    def __init__(self, journal: Journal):
        self._journal = journal
        self._items: dict[str, ApprovalRequest] = {}
        self._counter = 0

    def request(self, action: Action, observation_ref: str | None, reasons) -> ApprovalRequest:
        self._counter += 1
        req = ApprovalRequest(
            id=f"apr-{self._counter:04d}",
            action_digest=action.digest(),
            action_line=action.line,
            observation_ref=observation_ref,
            reasons=tuple(reasons),
        )
        self._items[req.id] = req
        self._journal.append(
            "approval.requested",
            id=req.id,
            action_digest=req.action_digest,
            action_line=req.action_line,
            observation_ref=req.observation_ref,
            reasons=list(req.reasons),
        )
        return req

    def get(self, request_id: str) -> ApprovalRequest:
        try:
            return self._items[request_id]
        except KeyError as exc:
            raise ApprovalError(f"unknown approval {request_id}") from exc

    def decide(self, request_id: str, approved: bool, *, by: str = "user") -> ApprovalRequest:
        req = self.get(request_id)
        if req.state != "pending":
            raise ApprovalError(f"approval {request_id} is already {req.state}")
        req.state = "granted" if approved else "denied"
        req.granted_by = by if approved else None
        self._journal.append(
            "approval.granted" if approved else "approval.denied",
            id=req.id,
            by=by if approved else None,
            action_digest=req.action_digest,
        )
        return req

    def consume(self, request_id: str, action_digest: str, observation_ref: str | None) -> ApprovalRequest:
        """Use a granted approval once, for the exact call it was granted for."""
        req = self.get(request_id)
        if req.state != "granted":
            raise ApprovalError(f"approval {request_id} is {req.state}, not granted")
        if req.action_digest != action_digest:
            raise ApprovalError("exact-call mismatch: the action differs from the approved call")
        if req.observation_ref != observation_ref:
            raise ApprovalError("exact-call mismatch: the observation changed since approval")
        req.state = "used"
        self._journal.append("approval.used", id=req.id, action_digest=req.action_digest, observation_ref=observation_ref)
        return req

    def invalidate_all(self, reason: str = "target-or-session-changed") -> int:
        """Expire every pending or granted (unused) approval, e.g. after resume."""
        count = 0
        for req in self._items.values():
            if req.state in ("pending", "granted"):
                req.state = "expired"
                self._journal.append("approval.expired", id=req.id, reason=reason)
                count += 1
        return count
