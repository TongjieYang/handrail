import tempfile
import unittest
from pathlib import Path

from handrail.approvals import ApprovalError, ApprovalStore
from handrail.control import RuntimeConfig, TaskRuntime
from handrail.executors.mock import MockExecutor
from handrail.gate import SafetyGate
from handrail.journal import Journal
from handrail.planners.scripted import ScriptedSource
from handrail.types import Action, Citation, Frame, Plan, Requirement, Step, TaskState


def cite_all(plan, observations):
    return [Citation(req.id, observations[-1].id) for step in plan.steps for req in step.requirements]


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = Journal(Path(self.tmp.name) / "j.jsonl")

    def _one_step(self, action, requirement="r1"):
        return Plan(goal="t", steps=[Step("s1", "do it", [Requirement(requirement, "done")])])

    def test_confirm_approval_flow_then_success(self):
        plan = self._one_step(Action("click 820 610", target_name="Send"))
        executor = MockExecutor()
        seen = []
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 820 610", target_name="Send")]}),
            gate=SafetyGate(),
            approver=lambda req: (seen.append(req) or True),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.SUCCEEDED)
        self.assertEqual(executor.dispatched, ["click 820 610"])
        kinds = self.journal.kinds()
        for kind in ("approval.requested", "approval.granted", "approval.used", "action.intent", "action.result"):
            self.assertIn(kind, kinds)
        self.assertLess(kinds.index("approval.used"), kinds.index("action.intent"))
        self.assertTrue(seen and seen[0].reasons[0].startswith("floor:"))
        intent = next(e for e in self.journal.entries if e["kind"] == "action.intent")
        self.assertEqual(intent["payload"]["observation_ref"], "obs-0001@1")

    def test_confirm_without_approver_waits_and_does_not_dispatch(self):
        plan = self._one_step(Action("click 820 610", target_name="Send"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 820 610", target_name="Send")]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.AWAITING_INPUT)
        self.assertEqual(result.reason, "approval_required")
        self.assertIsNotNone(result.pending_approval)
        self.assertEqual(executor.dispatched, [])

    def test_approval_denied_fails_closed(self):
        plan = self._one_step(Action("click 820 610", target_name="Send"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 820 610", target_name="Send")]}),
            approver=lambda req: False,
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "approval_denied")
        self.assertEqual(executor.dispatched, [])

    def test_gate_deny_blocks_dispatch(self):
        plan = self._one_step(Action('type "sudo ls"'))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action('type "sudo ls"')]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "gate_denied")
        self.assertEqual(executor.dispatched, [])

    def test_fast_path_runs_without_approver(self):
        plan = self._one_step(Action('type "hello"', target_name="Notes", target_kind="text_field"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action('type "hello"', target_name="Notes", target_kind="text_field")]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.SUCCEEDED)
        self.assertEqual(executor.dispatched, ['type "hello"'])

    def test_stale_observation_is_refused_and_never_dispatched(self):
        plan = self._one_step(Action("click 10 10", observation_ref="obs-0000@0"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 10 10", observation_ref="obs-0000@0")]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "stale_observation")
        self.assertEqual(executor.dispatched, [])
        refusals = [e for e in self.journal.entries if e["kind"] == "action.refused"]
        self.assertEqual(refusals[0]["payload"]["reason"], "stale-observation")
        self.assertEqual(len(runtime.observations), 2)

    def test_uncertain_outcome_asks_for_reconcile_and_does_not_replay(self):
        plan = self._one_step(Action("click 10 10"))
        executor = MockExecutor(uncertain_on={"click 10 10"})
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 10 10")]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.AWAITING_INPUT)
        self.assertEqual(result.reason, "reconcile_required")
        self.assertEqual(executor.dispatched, ["click 10 10"])
        self.assertEqual(len(self.journal.unresolved()), 1)
        self.assertIn("reconcile.required", self.journal.kinds())

    def test_executor_error_fails_step(self):
        plan = self._one_step(Action("click 10 10"))
        executor = MockExecutor(fail_on={"click 10 10"})
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 10 10")]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "executor_error")
        self.assertEqual(plan.steps[0].status, "failed")

    def test_budget_max_actions_stops(self):
        plan = self._one_step(None)
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 1 1"), Action("click 2 2")]}),
            config=RuntimeConfig(max_actions=1),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "budget:max_actions")
        self.assertEqual(len(executor.dispatched), 1)

    def test_evidence_gate_blocks_success_without_citations(self):
        plan = self._one_step(Action("click 10 10"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 10 10")]}),
            assessor=lambda p, observations: [],
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "evidence_gate")
        self.assertTrue(any("no eligible citation" in problem for problem in result.problems))

    def test_evidence_gate_rejects_unknown_observation(self):
        plan = self._one_step(Action("click 10 10"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 10 10")]}),
            assessor=lambda p, observations: [Citation("r1", "obs-9999")],
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertTrue(any("not recorded in this run" in problem for problem in result.problems))

    def test_evidence_gate_blocks_when_outcome_unresolved(self):
        plan = self._one_step(Action("click 10 10"))
        executor = MockExecutor(uncertain_on={"click 10 10"})
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 10 10")]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.AWAITING_INPUT)
        self.assertEqual(len(self.journal.unresolved()), 1)

    def test_approval_recheck_refuses_when_screen_changed(self):
        plan = self._one_step(Action("click 820 610", target_name="Send"))
        executor = MockExecutor(frames=[Frame(b"screen-A", 1280, 800), Frame(b"screen-B", 1280, 800)])
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 820 610", target_name="Send")]}),
            approver=lambda req: True,
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "observation_changed_after_approval")
        self.assertEqual(executor.dispatched, [])
        refusals = [e for e in self.journal.entries if e["kind"] == "action.refused"]
        self.assertEqual(refusals[-1]["payload"]["reason"], "observation-changed-after-approval")

    def test_approval_recheck_passes_when_screen_same(self):
        plan = self._one_step(Action("click 820 610", target_name="Send"))
        executor = MockExecutor(frames=[Frame(b"same-screen", 1280, 800)])
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 820 610", target_name="Send")]}),
            approver=lambda req: True,
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.SUCCEEDED)
        self.assertEqual(executor.dispatched, ["click 820 610"])
        # obs-0001, recheck obs-0002, loop obs-0003
        self.assertEqual(len(runtime.observations), 3)

    def test_approval_consume_error_fails_closed(self):
        class BrokenApprovals(ApprovalStore):
            def consume(self, *args, **kwargs):
                raise ApprovalError("exact-call mismatch: simulated")

        plan = self._one_step(Action("click 820 610", target_name="Send"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 820 610", target_name="Send")]}),
            approvals=BrokenApprovals(self.journal),
            approver=lambda req: True,
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "approval_invalid")
        self.assertEqual(executor.dispatched, [])

    def test_duplicate_requirement_ids_rejected(self):
        plan = Plan(
            "t",
            [
                Step("s1", "a", [Requirement("r1", "x")]),
                Step("s2", "b", [Requirement("r1", "y")]),
            ],
        )
        runtime = TaskRuntime(plan, MockExecutor(), self.journal, source=ScriptedSource({}), assessor=cite_all)
        with self.assertRaises(ValueError):
            runtime.run()

    def test_max_observations_budget(self):
        plan = self._one_step(Action("click 1 1"))
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 1 1")]}),
            config=RuntimeConfig(max_observations=1),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "budget:max_observations")
        self.assertEqual(executor.dispatched, ["click 1 1"])

    def test_second_step_failure_keeps_first_step_result(self):
        plan = Plan(
            "t",
            [
                Step("s1", "ok", [Requirement("r1", "a")]),
                Step("s2", "blocked", [Requirement("r2", "b")]),
            ],
        )
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource({"s1": [Action("click 1 1")], "s2": [Action('type "sudo ls"')]}),
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "gate_denied")
        self.assertEqual(plan.steps[0].status, "succeeded")
        self.assertEqual(plan.steps[1].status, "blocked")
        self.assertEqual(executor.dispatched, ["click 1 1"])

    def test_confirm_requests_budget(self):
        plan = self._one_step(None)
        executor = MockExecutor()
        runtime = TaskRuntime(
            plan,
            executor,
            self.journal,
            source=ScriptedSource(
                {"s1": [Action("click 1 1", target_name="Send"), Action("click 2 2", target_name="Send")]}
            ),
            config=RuntimeConfig(max_confirm_requests=1),
            approver=lambda req: True,
            assessor=cite_all,
        )
        result = runtime.run()
        self.assertEqual(result.state, TaskState.FAILED)
        self.assertEqual(result.reason, "budget:max_confirm_requests")
        self.assertEqual(len(executor.dispatched), 1)


if __name__ == "__main__":
    unittest.main()
