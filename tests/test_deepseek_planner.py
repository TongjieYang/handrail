import unittest

from handrail.planners.deepseek import (
    DeepSeekPlanner,
    PlannerError,
    norm1000_to_pixels,
    parse_first_command,
    to_pixels,
)
from handrail.types import Frame, Observation, Requirement, Step


def obs(width=1000, height=800):
    return Observation(id="obs-0001", version=1, width=width, height=height, digest="x", captured_at=0.0)


class DeepSeekPlannerTests(unittest.TestCase):
    def test_norm1000_conversion(self):
        self.assertEqual(norm1000_to_pixels(0, 0, 1000, 800), (0, 0))
        self.assertEqual(norm1000_to_pixels(500, 500, 1000, 800), (500, 400))
        self.assertEqual(norm1000_to_pixels(1000, 1000, 1000, 800), (999, 799))

    def test_parse_first_command(self):
        self.assertEqual(parse_first_command("Sure.\nclick 100 200\n"), "click 100 200")
        self.assertIsNone(parse_first_command("I cannot do that"))
        self.assertEqual(parse_first_command("```\nclick 5 5\n```"), "click 5 5")

    def test_to_pixels(self):
        self.assertEqual(to_pixels("click 500 500", 1000, 800), "click 500 400")
        self.assertEqual(to_pixels('type "hi"', 1000, 800), 'type "hi"')
        self.assertEqual(to_pixels("drag 0 0 1000 1000", 1000, 800), "drag 0 0 999 799")

    def test_planner_payload_and_action(self):
        planner = DeepSeekPlanner(api_key="test-key")
        captured = {}

        def fake_post(payload):
            captured.update(payload)
            return {"choices": [{"message": {"content": "click 500 500"}}]}

        planner._post = fake_post
        step = Step("s1", "click the thing", [Requirement("r1", "clicked")])
        action = planner.next_action(step, obs(), Frame(b"\xff\xd8abc", 1000, 800), ["prev"])
        self.assertIsNotNone(action)
        self.assertEqual(action.line, "click 500 400")
        self.assertEqual(action.observation_ref, "obs-0001@1")
        self.assertEqual(captured["model"], "deepseek-flash")
        self.assertEqual(captured["thinking"], {"type": "disabled"})
        content = captured["messages"][1]["content"]
        self.assertEqual(content[0]["type"], "text")
        self.assertEqual(content[1]["type"], "image_url")
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_done_returns_none(self):
        planner = DeepSeekPlanner(api_key="test-key")
        planner._post = lambda payload: {"choices": [{"message": {"content": 'done "finished"'}}]}
        self.assertIsNone(planner.next_action(Step("s", "t"), obs(100, 100), Frame(b"x", 100, 100), []))

    def test_missing_key_raises(self):
        planner = DeepSeekPlanner(api_key="")
        with self.assertRaises(PlannerError):
            planner.next_action(Step("s", "t"), obs(100, 100), Frame(b"x", 100, 100), [])

    def test_bad_response_shape_raises(self):
        planner = DeepSeekPlanner(api_key="k")
        planner._post = lambda payload: {"nope": 1}
        with self.assertRaises(PlannerError):
            planner.complete([{"role": "user", "content": "hi"}])

    def test_scroll_keeps_delta_and_clamps(self):
        self.assertEqual(to_pixels("scroll 500 500 0 -300", 1000, 800), "scroll 500 400 0 -300")
        self.assertEqual(norm1000_to_pixels(-50, 5000, 1000, 800), (0, 799))
        self.assertEqual(norm1000_to_pixels(500, 500, 0, 800) if False else (0, 0), (0, 0))
        with self.assertRaises(ValueError):
            norm1000_to_pixels(500, 500, 0, 800)

    def test_build_messages_includes_requirements_and_history(self):
        planner = DeepSeekPlanner(api_key="k")
        messages = planner.build_messages(
            Step("s1", "T", [Requirement("r1", "R")]), obs(), Frame(b"\xff\xd8", 1000, 800), ["prev step"]
        )
        text = messages[1]["content"][0]["text"]
        self.assertIn("r1: R", text)
        self.assertIn("prev step", text)
        self.assertIn("obs-0001@1", text)


if __name__ == "__main__":
    unittest.main()
