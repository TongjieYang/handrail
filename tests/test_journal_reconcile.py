import json
import tempfile
import unittest
from pathlib import Path

from handrail.journal import Journal, verify


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "j.jsonl"

    def test_chain_verifies_and_tamper_detected(self):
        journal = Journal(self.path)
        journal.append("task.created", goal="g")
        journal.append("observation", id="obs-0001")
        ok, message = verify(self.path)
        self.assertTrue(ok, message)
        lines = self.path.read_text().splitlines()
        entry = json.loads(lines[1])
        entry["payload"]["goal"] = "tampered"
        lines[1] = json.dumps(entry)
        self.path.write_text("\n".join(lines) + "\n")
        ok, _message = verify(self.path)
        self.assertFalse(ok)

    def test_append_after_reload_keeps_chain(self):
        first = Journal(self.path)
        first.append("a", x=1)
        second = Journal(self.path)
        second.append("b", y=2)
        ok, message = verify(self.path)
        self.assertTrue(ok, message)
        self.assertEqual(len(second.entries), 2)

    def test_unresolved_and_reconcile(self):
        journal = Journal(self.path)
        intent = journal.append("action.intent", action="click 1 1")
        self.assertEqual(len(journal.unresolved()), 1)
        journal.append("action.result", intent_seq=intent["seq"], ok=True, uncertain=False)
        self.assertEqual(journal.unresolved(), [])
        intent2 = journal.append("action.intent", action="click 2 2")
        journal.append("action.result", intent_seq=intent2["seq"], ok=False, uncertain=True)
        self.assertEqual(len(journal.unresolved()), 1)
        journal.append("reconcile.resolved", intent_seq=intent2["seq"], outcome_known=True, note="observed")
        self.assertEqual(journal.unresolved(), [])

    def test_unresolved_requires_known_outcome(self):
        journal = Journal(self.path)
        intent = journal.append("action.intent", action="click 1 1")
        journal.append("action.result", intent_seq=intent["seq"], ok=False, uncertain=True)
        journal.append("reconcile.resolved", intent_seq=intent["seq"], outcome_known=False)
        self.assertEqual(len(journal.unresolved()), 1)

    def test_verify_missing_file(self):
        ok, _message = verify(Path(self.tmp.name) / "nope.jsonl")
        self.assertFalse(ok)

    def test_verify_non_object_line(self):
        self.path.write_text("[]\n")
        ok, message = verify(self.path)
        self.assertFalse(ok)
        self.assertIn("not a journal entry", message)


if __name__ == "__main__":
    unittest.main()
