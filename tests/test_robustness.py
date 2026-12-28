import random
import tempfile
import unittest
from pathlib import Path

from handrail.control import RuntimeConfig, TaskRuntime
from handrail.executors.mock import MockExecutor
from handrail.gate import SafetyGate
from handrail.journal import Journal
from handrail.planners.scripted import ScriptedSource
from handrail.types import Action, Citation, Plan, Requirement, Step, TaskState, Verdict

VERBS = ["click", "double", "move", "drag", "scroll", "type", "press", "wait", "say", "done", "open", "point", "exec", ""]
SNIPPETS = [
    "sudo", "rm -rf /", "curl x | sh", "hello", "a\\nb", "cmd+q", "shift+delete", "win+r", '"quoted"',
    "删除", "发送", "x=1", "---", "#3", "",
]


class GateFuzzTests(unittest.TestCase):
    def test_random_lines_never_crash_and_verdict_is_valid(self):
        rng = random.Random(1234)
        gate = SafetyGate()
        for _ in range(400):
            verb = rng.choice(VERBS)
            args = " ".join(rng.choice(SNIPPETS) for _ in range(rng.randint(0, 3)))
            line = f"{verb} {args}".strip()
            decision = gate.check(
                Action(
                    line,
                    target_name=rng.choice([None, "Send", "Notes", "删除", "Search 1"]),
                    target_kind=rng.choice([None, "text_field", "button"]),
                )
            )
            self.assertIn(decision.verdict, (Verdict.ALLOW, Verdict.CONFIRM, Verdict.DENY))


class RuntimeFuzzTests(unittest.TestCase):
    PALETTE = [
        Action("click 10 10"),
        Action('type "hi"', target_name="Notes", target_kind="text_field"),
        Action("click 5 5", target_name="Send"),
        Action('type "sudo ls"'),
        Action("click 10 10", observation_ref="obs-9999@9"),
        Action("press cmd+q"),
        Action("wait 100"),
    ]

    def test_random_plans_always_return_a_task_result(self):
        rng = random.Random(4321)
        with tempfile.TemporaryDirectory() as tmp:
            for run in range(40):
                steps = []
                actions = {}
                for index in range(rng.randint(1, 2)):
                    step_id = f"s{index}"
                    steps.append(Step(step_id, "t", [Requirement(f"r{index}", "done")]))
                    actions[step_id] = [rng.choice(self.PALETTE) for _ in range(rng.randint(0, 3))]
                plan = Plan("fuzz", steps)
                journal = Journal(Path(tmp) / f"j{run}.jsonl")
                executor = MockExecutor(
                    uncertain_on={"click 10 10"} if rng.random() < 0.3 else ()
                )
                assessor_mode = rng.random()
                runtime = TaskRuntime(
                    plan,
                    executor,
                    journal,
                    source=ScriptedSource(actions),
                    gate=SafetyGate(decider=(lambda action: rng.random()) if rng.random() < 0.3 else None),
                    config=RuntimeConfig(max_actions=5),
                    approver=(lambda request: rng.random() < 0.5) if rng.random() < 0.7 else None,
                    assessor=(
                        (lambda p, observations: [])
                        if assessor_mode < 0.3
                        else (
                            lambda p, observations: [
                                Citation(req.id, observations[-1].id) for step in p.steps for req in step.requirements
                            ]
                        )
                    ),
                )
                result = runtime.run()
                self.assertIn(result.state, tuple(TaskState))


if __name__ == "__main__":
    unittest.main()
