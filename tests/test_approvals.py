import tempfile
import unittest
from pathlib import Path

from handrail.approvals import ApprovalError, ApprovalStore
from handrail.journal import Journal
from handrail.types import Action


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = Journal(Path(self.tmp.name) / "j.jsonl")
        self.store = ApprovalStore(self.journal)

    def test_grant_and_consume_once(self):
        action = Action("click 10 10", observation_ref="obs-0001@1", target_name="Send")
        req = self.store.request(action, "obs-0001@1", ("floor",))
        self.assertEqual(req.state, "pending")
        self.store.decide(req.id, True)
        self.store.consume(req.id, action.digest(), "obs-0001@1")
        self.assertEqual(req.state, "used")
        with self.assertRaises(ApprovalError):
            self.store.consume(req.id, action.digest(), "obs-0001@1")

    def test_exact_call_digest_mismatch(self):
        action = Action("click 10 10", observation_ref="obs-0001@1")
        req = self.store.request(action, "obs-0001@1", ("floor",))
        self.store.decide(req.id, True)
        other = Action("click 20 20", observation_ref="obs-0001@1")
        with self.assertRaises(ApprovalError):
            self.store.consume(req.id, other.digest(), "obs-0001@1")

    def test_exact_call_observation_mismatch(self):
        action = Action("click 10 10", observation_ref="obs-0001@1")
        req = self.store.request(action, "obs-0001@1", ("floor",))
        self.store.decide(req.id, True)
        with self.assertRaises(ApprovalError):
            self.store.consume(req.id, action.digest(), "obs-0002@2")

    def test_denied_cannot_be_consumed(self):
        action = Action("click 10 10", observation_ref="obs-0001@1")
        req = self.store.request(action, "obs-0001@1", ())
        self.store.decide(req.id, False)
        with self.assertRaises(ApprovalError):
            self.store.consume(req.id, action.digest(), "obs-0001@1")

    def test_invalidate_all_expires_pending_and_granted(self):
        a1 = Action("click 1 1")
        a2 = Action("click 2 2")
        r1 = self.store.request(a1, "obs-1@1", ())
        r2 = self.store.request(a2, "obs-2@2", ())
        self.store.decide(r2.id, True)
        count = self.store.invalidate_all("resume")
        self.assertEqual(count, 2)
        self.assertEqual(r1.state, "expired")
        self.assertEqual(r2.state, "expired")
        with self.assertRaises(ApprovalError):
            self.store.consume(r2.id, a2.digest(), "obs-2@2")

    def test_decide_twice_raises(self):
        action = Action("click 1 1", observation_ref="obs-0001@1")
        req = self.store.request(action, "obs-0001@1", ())
        self.store.decide(req.id, True)
        with self.assertRaises(ApprovalError):
            self.store.decide(req.id, False)

    def test_invalidate_leaves_used_alone(self):
        action = Action("click 1 1", observation_ref="obs-1@1")
        req = self.store.request(action, "obs-1@1", ())
        self.store.decide(req.id, True)
        self.store.consume(req.id, action.digest(), "obs-1@1")
        self.assertEqual(self.store.invalidate_all("x"), 0)
        self.assertEqual(req.state, "used")


if __name__ == "__main__":
    unittest.main()
