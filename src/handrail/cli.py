"""handrail command line: demo, probe, verify."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import __version__
from .control import TaskRuntime
from .executors.mock import MockExecutor
from .gate import SafetyGate
from .journal import Journal, verify
from .planners.scripted import ScriptedSource
from .types import Action, Citation, Frame, Plan, Requirement, Step, TaskState


def _demo_plan() -> Plan:
    return Plan(
        goal="demo: write a note, press Send, save (mock executor)",
        steps=[
            Step("step-1", "Type a note", [Requirement("req-1", "note text is in the field")]),
            Step("step-2", "Press the Send button", [Requirement("req-2", "message was sent")]),
            Step("step-3", "Save", [Requirement("req-3", "file was saved")]),
        ],
    )


def _demo_source() -> ScriptedSource:
    return ScriptedSource(
        {
            "step-1": [Action('type "hello handrail"', target_name="Notes", target_kind="text_field")],
            "step-2": [Action("click 820 610", target_name="Send")],
            "step-3": [Action("press cmd+s")],
        }
    )


def cmd_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="handrail-demo-") as tmp:
        journal = Journal(Path(tmp) / "demo.journal.jsonl")
        plan = _demo_plan()
        executor = MockExecutor(
            frames=[
                Frame(b"\xff\xd8frame-1", 1280, 800, "demo-1", seq=1),
                Frame(b"\xff\xd8frame-2", 1280, 800, "demo-2", seq=2),
            ]
        )
        runtime = TaskRuntime(
            plan,
            executor,
            journal,
            source=_demo_source(),
            gate=SafetyGate(),
            approver=lambda request: True,  # demo only; a real deployment asks a person
            assessor=lambda p, observations: [
                Citation(req.id, observations[-1].id) for step in p.steps for req in step.requirements
            ],
        )
        result = runtime.run()
        ok_chain, chain_message = verify(journal.path)
        counts: dict[str, int] = {}
        for entry in journal.entries:
            counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1
        print(
            json.dumps(
                {
                    "state": result.state.value,
                    "reason": result.reason,
                    "dispatched": executor.dispatched,
                    "observations": len(runtime.observations),
                    "journal_entries": counts,
                    "journal_chain": chain_message if ok_chain else f"INVALID: {chain_message}",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if (result.state == TaskState.SUCCEEDED and ok_chain) else 1


def cmd_probe(args) -> int:
    from .executors.freefall_mcp import FreefallMCPExecutor, default_command

    command = [args.freefall_bin, "mcp"] if args.freefall_bin else default_command()
    executor = FreefallMCPExecutor(command=command)
    try:
        tools = executor.list_tools()
        frame = executor.observe()
        print(
            json.dumps(
                {
                    "command": command,
                    "tools": tools,
                    "frame": {
                        "width": frame.width,
                        "height": frame.height,
                        "label": frame.label,
                        "seq": frame.seq,
                        "jpeg_bytes": len(frame.data),
                    },
                    "meta": executor.last_meta,
                    "note": "read-only probe: only tools/list and freefall_observe were called",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"handrail probe failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    finally:
        executor.close()


def cmd_verify(args) -> int:
    ok, message = verify(args.path)
    print(message)
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="handrail", description="Safety rails for computer-use agents")
    parser.add_argument("--version", action="version", version=f"handrail {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="run an end-to-end mock task exercising the five controls")
    probe = sub.add_parser("probe", help="read-only: connect to Freefall MCP, list tools, observe one frame")
    probe.add_argument(
        "--freefall-bin", default=None, help="path to the freefall binary (default: $FREEFALL_BIN or PATH)"
    )
    ver = sub.add_parser("verify", help="verify a journal file's hash chain")
    ver.add_argument("path")
    args = parser.parse_args(argv)
    if args.command == "demo":
        return cmd_demo()
    if args.command == "probe":
        return cmd_probe(args)
    if args.command == "verify":
        return cmd_verify(args)
    return 2
