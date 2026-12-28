import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from handrail.cli import main
from handrail.journal import Journal


class CliTests(unittest.TestCase):
    def test_demo_returns_ok_and_reports_success(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["demo"])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["state"], "succeeded")
        self.assertEqual(payload["dispatched"], ['type "hello handrail"', "click 820 610", "press cmd+s"])
        self.assertIn("chain intact", payload["journal_chain"])

    def test_verify_ok_and_tampered(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "j.jsonl"
            Journal(path).append("a", x=1)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["verify", str(path)]), 0)
            path.write_text(path.read_text().replace('"x": 1', '"x": 2'))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["verify", str(path)]), 1)


if __name__ == "__main__":
    unittest.main()
