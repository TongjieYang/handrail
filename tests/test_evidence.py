import tempfile
import unittest
from pathlib import Path

from handrail.evidence import check_completion
from handrail.journal import Journal
from handrail.types import Citation, Observation, Plan, Requirement, Step, StepStatus


def make_obs(obs_id="obs-0001"):
    return Observation(id=obs_id, version=1, width=10, height=10, digest="d", captured_at=0.0)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = Journal(Path(self.tmp.name) / "j.jsonl")
        self.plan = Plan("g", [Step("s1", "t", [Requirement("r1", "done")])])
        self.observations = {"obs-0001": make_obs()}

    def test_ok(self):
        self.plan.steps[0].status = StepStatus.SUCCEEDED.value
        ok, problems = check_completion(self.plan, [Citation("r1", "obs-0001")], self.observations, self.journal)
        self.assertTrue(ok)
        self.assertEqual(problems, [])

    def test_step_not_succeeded(self):
        ok, problems = check_completion(self.plan, [Citation("r1", "obs-0001")], self.observations, self.journal)
        self.assertFalse(ok)
        self.assertTrue(any("not succeeded" in problem for problem in problems))

    def test_unknown_requirement_citation(self):
        self.plan.steps[0].status = StepStatus.SUCCEEDED.value
        citations = [Citation("r1", "obs-0001"), Citation("rx", "obs-0001")]
        ok, problems = check_completion(self.plan, citations, self.observations, self.journal)
        self.assertFalse(ok)
        self.assertTrue(any("unknown requirement rx" in problem for problem in problems))

    def test_unresolved_intent_blocks(self):
        self.plan.steps[0].status = StepStatus.SUCCEEDED.value
        self.journal.append("action.intent", action="click 1 1")
        ok, problems = check_completion(self.plan, [Citation("r1", "obs-0001")], self.observations, self.journal)
        self.assertFalse(ok)
        self.assertTrue(any("unresolved outcome" in problem for problem in problems))


if __name__ == "__main__":
    unittest.main()
