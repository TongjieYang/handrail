# Architecture

## Modules

```
src/handrail/
├── types.py            Observation, Action, Decision, Plan, Step, Citation, ...
├── gate.py             SafetyGate: hard deny / always-confirm / fast path / risky floor / decider
├── journal.py          hash-chained JSONL journal; verify(); unresolved()
├── approvals.py        ApprovalStore: request → decide → consume (once) → invalidate_all
├── evidence.py         check_completion(): requirement → eligible observation citations
├── control.py          TaskRuntime: the only owner of task state
├── executors/
│   ├── base.py         Executor protocol: observe() → Frame, act(lines) → [ActionResult]
│   ├── mock.py         deterministic MockExecutor
│   └── freefall_mcp.py MCP stdio client + FreefallMCPExecutor
├── planners/
│   ├── scripted.py     ScriptedSource (deterministic tests / demo)
│   └── deepseek.py     DeepSeekPlanner (experimental chat-completions planner)
└── cli.py              handrail demo | probe | verify
```

## The loop

For every step in the plan:

```
observe  →  Observation(id=obs-0001, version=1) recorded in the journal
   │        frame kept for the planner
   ▼
source.next_action(step, observation, frame, history)
   │        action without observation_ref is bound to this observation
   │        action with a different ref is refused (stale-observation) and
   │        re-observed once; still stale → step blocked, task failed
   ▼
gate.check(action) → allow | confirm | deny
   │   deny    → action.refused + task failed (nothing dispatched)
   │   confirm → ApprovalStore.request → approver
   │              no approver → AWAITING_INPUT (approval_required)
   │              approver says no → task failed (approval_denied)
   │              approver says yes → decide(granted) + consume(exact digest+obs ref)
   │              recheck (RuntimeConfig.recheck_after_approval):
   │                observe again; screen digest changed →
   │                action.refused(observation-changed-after-approval) → task failed
   ▼
journal.append("action.intent", …)          <- before dispatch (reconcile, never replay)
   ▼
executor.act([line]) → ActionResult
   │   uncertain → journal action.result{uncertain:true} → AWAITING_INPUT(reconcile_required)
   │   not ok    → step failed → task failed (executor_error)
   ▼
loop: observe again; source returns None → step succeeded
```

When every step succeeded:

```
assessor(plan, observations) → [Citation(requirement_id, observation_id)]
check_completion(plan, citations, observations, journal)
   - every step succeeded
   - every requirement cites an observation recorded in this run
   - no unresolved intents (no result, or uncertain not reconciled)
→ journal assessment → task.succeeded | task.failed(evidence_gate)
```

## Journal event kinds

| kind | payload (key fields) | when |
|---|---|---|
| `task.created` | goal, steps | start |
| `observation` | id, version, ref, digest, width, height, label, seq | each observe |
| `gate.decision` | action, verdict, reasons, fast_path, risk | after gate |
| `approval.requested` | id, action_digest, action_line, observation_ref, reasons | confirm |
| `approval.granted` / `approval.denied` / `approval.used` / `approval.expired` | id, … | approval lifecycle |
| `action.intent` | step, action, digest, observation_ref, target_name, target_kind | **before dispatch** |
| `action.result` | intent_seq, ok, uncertain, output | after dispatch |
| `reconcile.required` / `reconcile.resolved` | intent_seq, outcome_known | uncertain outcomes |
| `action.refused` | reason (stale-observation / gate-deny / approval-invalid / observation-changed-after-approval), … | refused actions |
| `step.succeeded` / `step.failed` / `step.blocked` | step, reason | step lifecycle |
| `assessment` | ok, citations, problems | before completion |
| `task.succeeded` / `task.failed` | reason, problems | end |

Every entry is `{seq, ts, kind, payload, prev, hash}`; `hash = sha256(canonical_json(entry without hash))`; `verify(path)` recomputes the chain.

## Reconciliation

An uncertain outcome (executor raised, timed out, or returned `uncertain=True`) ends the
run with `TaskState.AWAITING_INPUT` and `reason="reconcile_required"`. Handrail never
replays that action. An operator observes the target again and appends
`reconcile.resolved{intent_seq, outcome_known: true}`; until then `Journal.unresolved()`
blocks evidence-gated completion.

## Design notes

- `Observation.id` is per capture (`obs-0001`), `version` equals the capture counter and
  is part of `ref` (`obs-0001@1`). Only the most recent observation's ref is current.
- `Action.digest()` covers line, observation_ref, target_name and target_kind — an approval
  for one call cannot authorize another.
- Budgets (`RuntimeConfig`): `max_observations`, `max_actions`, `max_confirm_requests`.
  Exceeding any budget fails the task with `budget:<name>`.
- `RuntimeConfig.recheck_after_approval` (default `True`): after a CONFIRM approval is
  granted, the runtime observes once more; if the new screen digest differs from the
  approved observation it records `action.refused(observation-changed-after-approval)`
  and fails closed.
- Benchmarks (not part of the unit suite): `benchmarks/controls_comparison.py`
  (naive loop vs Handrail) and `benchmarks/gate_parity.py` (Freefall gate parity).
  Results are recorded in `docs/evaluation.md`.
