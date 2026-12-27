"""Experimental DeepSeek planner (OpenAI-compatible chat completions).

DeepSeek-V4.1-Flash-1214 (model id ``deepseek-flash`` on the DeepSeek platform)
is the model DeepSeek trained for computer use. Its *native* computer-use tool
protocol is not publicly documented as of 2026-12; this planner therefore uses
the documented chat-completions endpoint with image input and asks the model
for one Freefall-style command line per turn, following the conventions of
Freefall's own DeepSeek provider:

* images go in as ``image_url`` data URLs;
* coordinates are on a 0-1000 grid over the screenshot and are converted to
  pixels here before they reach the executor;
* thinking is disabled so the first command is not delayed.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any, Sequence

from ..types import Action, Frame, Observation, Step

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
GRID = 1000

SYSTEM_PROMPT = (
    "You are the executor of a computer-use task. You see one screenshot per turn. "
    "Reply with EXACTLY ONE command line and nothing else, using this grammar: "
    'click X Y | double X Y | move X Y | type "text" | press KEYS | '
    'scroll X Y DX DY | drag X1 Y1 X2 Y2 | wait MS | done "summary". '
    "Coordinates are on a 0-1000 grid over the screenshot (0,0 top-left, 1000,1000 bottom-right)."
)

_VERBS = ("click", "double", "move", "type", "press", "scroll", "drag", "wait", "say", "done", "open", "point")
_COORD_VERBS = {"click": 2, "double": 2, "move": 2, "scroll": 2, "drag": 4}


class PlannerError(RuntimeError):
    pass


def norm1000_to_pixels(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    if width <= 0 or height <= 0:
        raise ValueError("screenshot dimensions must be positive")
    px = int(max(0.0, min(float(GRID), float(x))) / GRID * width)
    py = int(max(0.0, min(float(GRID), float(y))) / GRID * height)
    return min(px, width - 1), min(py, height - 1)


def parse_first_command(text: str) -> str | None:
    """Return the first line that starts with a known command verb, or None."""
    for raw in text.splitlines():
        line = raw.strip().strip("`").strip()
        if not line:
            continue
        verb = line.split(" ", 1)[0].lower().rstrip(":")
        if verb in _VERBS:
            return line
    return None


def to_pixels(line: str, width: int, height: int) -> str:
    """Convert the leading grid coordinates of a command line to pixel coordinates."""
    verb, _, rest = line.strip().partition(" ")
    count = _COORD_VERBS.get(verb.lower())
    if not count:
        return line
    tokens = rest.split()
    if len(tokens) < count:
        return line
    try:
        values = [float(token) for token in tokens[:count]]
    except ValueError:
        return line
    coords: list[int] = []
    for index in range(0, count, 2):
        px, py = norm1000_to_pixels(values[index], values[index + 1], width, height)
        coords.extend([px, py])
    tail = " ".join(tokens[count:])
    body = " ".join(str(value) for value in coords)
    return f"{verb} {body}" + (f" {tail}" if tail else "")


class DeepSeekPlanner:
    """Action source backed by DeepSeek chat completions (experimental)."""

    name = "deepseek"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = DEFAULT_MODEL,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
    ):
        self.api_key = api_key if api_key is not None else os.environ.get("DEEPSEEK_API_KEY", "")
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise PlannerError(f"DeepSeek request failed: {exc}") from exc

    def complete(self, messages: list[dict[str, Any]]) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 256,
            "thinking": {"type": "disabled"},
        }
        data = self._post(payload)
        try:
            return str(data["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError) as exc:
            raise PlannerError("unexpected DeepSeek response shape") from exc

    def build_messages(
        self, step: Step, observation: Observation, frame: Frame, history: Sequence[str]
    ) -> list[dict[str, Any]]:
        requirements = "; ".join(f"{req.id}: {req.text}" for req in step.requirements) or "(none)"
        context = "\n".join(history[-6:]) or "(none)"
        user_text = (
            f"Step: {step.title}\nRequirements: {requirements}\nHistory:\n{context}\n"
            f"Screenshot: {observation.width}x{observation.height} pixels, observation {observation.ref}."
        )
        content: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
        if frame.data:
            encoded = base64.b64encode(frame.data).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ]

    def next_action(
        self, step: Step, observation: Observation, frame: Frame, history: Sequence[str]
    ) -> Action | None:
        if not self.api_key:
            raise PlannerError("DEEPSEEK_API_KEY is not set")
        reply = self.complete(self.build_messages(step, observation, frame, history))
        command = parse_first_command(reply)
        if command is None:
            raise PlannerError(f"no command in reply: {reply[:200]!r}")
        if command.split(" ", 1)[0].lower() == "done":
            return None
        line = to_pixels(command, observation.width, observation.height)
        return Action(line=line, observation_ref=observation.ref)
