"""Freefall MCP (stdio) executor adapter.

Spawns ``freefall mcp`` and speaks newline-delimited JSON-RPC 2.0 (MCP stdio):
``initialize`` -> ``notifications/initialized`` -> ``tools/list`` -> ``tools/call``.

Mapping:
    freefall_observe -> Executor.observe()   (read-only)
    freefall_act     -> Executor.act()       (called only after gate + approvals)

The child process is started with model keys and other secrets removed from its
environment (separation of authority): the control plane never hands model
credentials to an executor.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import re
import shlex
import shutil
import subprocess
import threading
import time
from typing import Any, Mapping, Sequence

from .. import __version__
from ..types import ActionResult, Frame

PROTOCOL_VERSION = "2025-06-18"
_SENSITIVE = re.compile(r"(API_KEY|_TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.I)


class MCPError(RuntimeError):
    pass


def default_command() -> list[str]:
    raw = os.environ.get("FREEFALL_MCP_CMD")
    if raw:
        return shlex.split(raw)
    binary = os.environ.get("FREEFALL_BIN") or shutil.which("freefall") or "freefall"
    return [binary, "mcp"]


def sanitized_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment for the executor subprocess without model keys or tokens."""
    env = dict(os.environ if base is None else base)
    for key in list(env):
        if _SENSITIVE.search(key) and not key.startswith("FREEFALL_"):
            env.pop(key)
    return env


def jpeg_size(data: bytes) -> tuple[int, int]:
    """Read (width, height) from a JPEG's SOF marker; (0, 0) if unknown."""
    if len(data) < 4 or data[0:2] != b"\xff\xd8":
        return (0, 0)
    i = 2
    n = len(data)
    while i + 3 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if marker in (0xD9, 0xDA):
            break
        segment_length = (data[i + 2] << 8) | data[i + 3]
        if segment_length < 2:
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if i + 8 < n:
                height = (data[i + 5] << 8) | data[i + 6]
                width = (data[i + 7] << 8) | data[i + 8]
                return (width, height)
            break
        i += 2 + segment_length
    return (0, 0)


def _result_text(result: dict) -> str:
    parts: list[str] = []
    for item in result.get("content", []) or []:
        if item.get("type") == "text" and item.get("text") is not None:
            parts.append(str(item["text"]))
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return "\n".join(parts)


class _StdioClient:
    """Minimal MCP stdio client: newline-delimited JSON-RPC 2.0."""

    def __init__(self, command: Sequence[str], env: Mapping[str, str], timeout: float):
        self._timeout = timeout
        self._proc = subprocess.Popen(
            list(command),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=dict(env),
        )
        self._queue: "queue.Queue[dict]" = queue.Queue()
        self._stderr: list[str] = []
        self._next_id = 0
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        stream = self._proc.stdout
        if stream is None:
            return
        try:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    self._queue.put(json.loads(line))
                except json.JSONDecodeError:
                    continue
        except (ValueError, OSError):
            return  # pipe closed by close()

    def _read_stderr(self) -> None:
        stream = self._proc.stderr
        if stream is None:
            return
        try:
            for line in stream:
                self._stderr.append(line.rstrip())
                if len(self._stderr) > 200:
                    del self._stderr[:100]
        except (ValueError, OSError):
            return

    @property
    def stderr_tail(self) -> str:
        return "\n".join(self._stderr[-20:])

    def notify(self, method: str, params: dict | None = None) -> None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self._write(message)

    def request(self, method: str, params: dict | None = None, timeout: float | None = None) -> dict:
        self._next_id += 1
        request_id = self._next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._write(message)
        deadline = time.monotonic() + (timeout if timeout is not None else self._timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MCPError(f"timeout waiting for {method}")
            try:
                incoming = self._queue.get(timeout=remaining)
            except queue.Empty as exc:
                raise MCPError(f"timeout waiting for {method}") from exc
            if incoming.get("id") != request_id:
                continue
            if "error" in incoming:
                raise MCPError(f"{method}: {incoming['error']}")
            return incoming.get("result", {}) or {}

    def _write(self, message: dict) -> None:
        if self._proc.poll() is not None:
            raise MCPError(f"server exited (code {self._proc.returncode}): {self.stderr_tail[-300:]}")
        assert self._proc.stdin is not None
        try:
            self._proc.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise MCPError(f"write failed: {exc}") from exc

    def close(self) -> None:
        proc = self._proc
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass


class FreefallMCPExecutor:
    name = "freefall-mcp"

    def __init__(
        self,
        command: Sequence[str] | None = None,
        *,
        env: Mapping[str, str] | None = None,
        timeout: float = 30.0,
    ):
        self.command = list(command) if command else default_command()
        self._env = dict(env) if env is not None else sanitized_env()
        self._timeout = timeout
        self._client: _StdioClient | None = None
        self._tools: list[str] = []
        self._meta: dict = {}

    def _ensure(self) -> _StdioClient:
        if self._client is None:
            client = _StdioClient(self.command, self._env, self._timeout)
            try:
                client.request(
                    "initialize",
                    {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {},
                        "clientInfo": {"name": "handrail", "version": __version__},
                    },
                )
                client.notify("notifications/initialized")
                listing = client.request("tools/list", {})
                self._tools = [tool.get("name", "") for tool in listing.get("tools", [])]
            except Exception:
                client.close()
                raise
            self._client = client
        return self._client

    def list_tools(self) -> list[str]:
        self._ensure()
        return list(self._tools)

    def call_tool(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict:
        client = self._ensure()
        return client.request("tools/call", {"name": name, "arguments": dict(arguments or {})})

    def observe(self) -> Frame:
        result = self.call_tool("freefall_observe")
        if result.get("isError"):
            raise MCPError(f"freefall_observe failed: {_result_text(result)[:200]}")
        meta: dict = {}
        image: dict | None = None
        for item in result.get("content", []) or []:
            if item.get("type") == "text":
                try:
                    meta = json.loads(item.get("text", "{}"))
                except (json.JSONDecodeError, TypeError):
                    meta = {"text": item.get("text", "")}
            elif item.get("type") == "image":
                image = item
        data = base64.b64decode(image.get("data", "") or "") if image else b""
        width, height = jpeg_size(data)
        self._meta = meta if isinstance(meta, dict) else {}
        return Frame(
            data=data,
            width=width,
            height=height,
            label=str(self._meta.get("label", "")),
            seq=self._meta.get("seq"),
        )

    @property
    def last_meta(self) -> dict:
        return dict(self._meta)

    def act(self, lines: Sequence[str]) -> list[ActionResult]:
        result = self.call_tool("freefall_act", {"lines": list(lines)})
        return [ActionResult(ok=not bool(result.get("isError")), output=_result_text(result))]

    def stop(self) -> None:
        """Ask Freefall to cancel its current task (freefall_stop)."""
        if self._client is not None:
            try:
                self.call_tool("freefall_stop")
            except MCPError:
                pass

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
            self._client = None
