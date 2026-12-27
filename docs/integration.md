# Integration guide

## Freefall (execution plane)

Handrail speaks Freefall's MCP server over stdio (`freefall mcp`).

**Prerequisites**

- Freefall installed (`freefall` on PATH, or set `FREEFALL_BIN=/path/to/freefall`), and its
  brain running (`freefall serve` with the app connected, or the headless client). With no
  brain connected Freefall captures the screen itself and stays in dry-run.
- Read-only check: `handrail probe` calls only `tools/list` and `freefall_observe`.

```bash
handrail probe --freefall-bin /path/to/freefall
# or: FREEFALL_BIN=/path/to/freefall handrail probe
```

**Programmatic use**

```python
from handrail.control import TaskRuntime
from handrail.executors.freefall_mcp import FreefallMCPExecutor
from handrail.gate import SafetyGate
from handrail.journal import Journal
from handrail.planners.scripted import ScriptedSource
from handrail.types import Action, Citation, Plan, Requirement, Step

plan = Plan("open notes and type a line", [
    Step("s1", "type into the notes field", [Requirement("r1", "text is in the field")]),
])
source = ScriptedSource({"s1": [Action('type "hello"', target_name="Notes", target_kind="text_field")]})
executor = FreefallMCPExecutor()           # spawns `freefall mcp`
try:
    result = TaskRuntime(
        plan, executor, Journal("run.journal.jsonl"),
        source=source, gate=SafetyGate(),
        approver=None,                      # None: any CONFIRM pauses the task
        assessor=lambda p, observations: [Citation("r1", observations[-1].id)],
    ).run()
finally:
    executor.close()
```

Notes

- Coordinates in `freefall_act` are **JPEG pixels**. If a planner model answers on a
  0-1000 grid (DeepSeek convention), `handrail.planners.deepseek.to_pixels` converts them.
- Freefall's own safety gate runs again inside the brain on the same command line
  (defence in depth). Handrail's `SafetyGate` is the outer command-level check.
- `handrail probe` never calls `freefall_act` or `freefall_stop`.

## NVIDIA NOCA (control plane reference; future controller adapter)

Handrail re-implements NOCA's five controls as an independent, small control plane. To
combine the two today:

1. Run NOCA's operator stack (OpenShell sandbox + target controllers) as usual.
2. Register `freefall mcp` as an MCP server for NOCA's agent (NOCA relays MCP tools from
   the host; host credentials stay on the host). Approvals for MCP tool calls are part of
   NOCA's native runtime.
3. Treat the Freefall-backed executor as a **real-machine profile**: NOCA's default
   assumption is an isolated target VM, and the real-machine path does not inherit NOCA's
   Landlock write guard. Turn it on per task, explicitly.

Not yet implemented: a NOCA controller adapter (HTTPS 8000 computer / 8001 browser /
8002 terminal) as a Handrail `Executor`. The target controller contract (observation id
+ version, preflight focus/geometry/occlusion) maps directly onto Handrail's
`Observation.ref` and stale-action refusal, so the adapter is straightforward.

## DeepSeek (model plane, experimental)

```bash
export DEEPSEEK_API_KEY=...
```

```python
from handrail.planners.deepseek import DeepSeekPlanner
planner = DeepSeekPlanner(model="deepseek-flash")   # DeepSeek-V4.1-Flash-1214+
# planner.next_action(step, observation, frame, history) -> Action | None
```

- Uses the documented chat-completions endpoint with an `image_url` data URL and
  `thinking: {"type": "disabled"}`; asks for one Freefall-style command line per turn.
- Coordinates are requested on a 0-1000 grid and converted to pixels.
- DeepSeek's **native** computer-use tool protocol is not publicly documented yet
  (2026-12); when it is, a native adapter belongs next to `DeepSeekPlanner`.
- This planner has not been exercised against the live API in the test suite; only its
  payload shape, parsing and coordinate conversion are covered by unit tests.
