"""Minimal MCP stdio server (newline-delimited JSON-RPC 2.0) used by adapter tests.

Environment switches:
  FAKE_MCP_HANG=1   never answer (timeout test)
  FAKE_MCP_EXIT=1   exit immediately
"""

import base64
import json
import os
import sys
import time


def synthetic_jpeg(width=320, height=240):
    return (
        b"\xff\xd8"
        + b"\xff\xc0"
        + (11).to_bytes(2, "big")
        + bytes([8])
        + height.to_bytes(2, "big")
        + width.to_bytes(2, "big")
        + b"\x03"
        + b"\x00" * 10
    )

TOOLS = (
    "freefall_observe", "freefall_run_task", "freefall_task_status", "freefall_tasks", "freefall_act",
    "freefall_point", "freefall_decide", "freefall_stop", "freefall_set_mode",
)


def main() -> None:
    if os.environ.get("FAKE_MCP_HANG") == "1":
        time.sleep(60)
        return
    if os.environ.get("FAKE_MCP_EXIT") == "1":
        sys.exit(3)
    jpeg = synthetic_jpeg()
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        message = json.loads(raw)
        method = message.get("method")
        request_id = message.get("id")
        if request_id is None:
            continue  # notification
        if method == "initialize":
            result = {
                "protocolVersion": "2025-06-18",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-freefall", "version": "0.0.0"},
            }
        elif method == "tools/list":
            result = {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in TOOLS]}
        elif method == "tools/call":
            name = (message.get("params") or {}).get("name")
            if name == "freefall_observe":
                result = {
                    "content": [
                        {"type": "text", "text": json.dumps({"seq": 42, "label": "Fake", "mode": "dry-run", "tasks": []})},
                        {"type": "image", "data": base64.b64encode(jpeg).decode("ascii"), "mimeType": "image/jpeg"},
                    ],
                    "isError": False,
                }
            elif name == "freefall_act":
                result = {"content": [{"type": "text", "text": json.dumps(["ran"])}], "isError": False}
            elif name == "freefall_stop":
                result = {"content": [{"type": "text", "text": "stopped"}], "isError": False}
            else:
                result = {"content": [{"type": "text", "text": "unknown tool"}], "isError": True}
        else:
            print(
                json.dumps({"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "method not found"}}),
                flush=True,
            )
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)


if __name__ == "__main__":
    main()
