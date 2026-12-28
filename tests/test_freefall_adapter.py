import os
import shutil
import sys
import unittest
from pathlib import Path

from handrail.executors.freefall_mcp import (
    FreefallMCPExecutor,
    MCPError,
    default_command,
    jpeg_size,
    sanitized_env,
)

FAKE_SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


def _probe_command():
    command = default_command()
    if shutil.which(command[0]) or os.path.exists(command[0]):
        return command
    return None


class FreefallAdapterTests(unittest.TestCase):
    def test_jpeg_size(self):
        data = (
            b"\xff\xd8"
            + b"\xff\xc0"
            + (11).to_bytes(2, "big")
            + bytes([8])
            + (831).to_bytes(2, "big")
            + (1280).to_bytes(2, "big")
            + b"\x03"
            + b"\x00" * 10
        )
        self.assertEqual(jpeg_size(data), (1280, 831))
        self.assertEqual(jpeg_size(b"not a jpeg"), (0, 0))

    def test_sanitized_env_drops_secrets(self):
        env = sanitized_env(
            {"PATH": "/bin", "DEEPSEEK_API_KEY": "x", "GITHUB_TOKEN": "y", "FREEFALL_MCP_TOKEN": "z"}
        )
        self.assertNotIn("DEEPSEEK_API_KEY", env)
        self.assertNotIn("GITHUB_TOKEN", env)
        self.assertIn("FREEFALL_MCP_TOKEN", env)
        self.assertIn("PATH", env)

    @unittest.skipUnless(_probe_command(), "freefall binary not available")
    def test_live_mcp_handshake_and_observe(self):
        executor = FreefallMCPExecutor(command=_probe_command())
        try:
            tools = executor.list_tools()
            for name in ("freefall_observe", "freefall_act", "freefall_decide", "freefall_stop", "freefall_set_mode"):
                self.assertIn(name, tools)
            frame = executor.observe()
            self.assertEqual(frame.data[:2], b"\xff\xd8")
            self.assertGreater(frame.width, 0)
            self.assertGreater(frame.height, 0)
        finally:
            executor.close()


class FakeMCPTests(unittest.TestCase):
    def test_fake_mcp_handshake_list_observe_and_act(self):
        executor = FreefallMCPExecutor(command=[sys.executable, FAKE_SERVER], timeout=5)
        try:
            tools = executor.list_tools()
            self.assertIn("freefall_observe", tools)
            self.assertEqual(len(tools), 9)
            frame = executor.observe()
            self.assertEqual((frame.width, frame.height), (320, 240))
            self.assertEqual(frame.label, "Fake")
            self.assertEqual(frame.seq, 42)
            self.assertEqual(frame.data[:2], b"\xff\xd8")
            self.assertEqual(executor.last_meta["mode"], "dry-run")
            results = executor.act(["click 1 1"])
            self.assertTrue(results[0].ok)
            self.assertIn("ran", results[0].output)
        finally:
            executor.close()

    def test_fake_mcp_timeout_raises(self):
        executor = FreefallMCPExecutor(
            command=[sys.executable, FAKE_SERVER], env={"FAKE_MCP_HANG": "1"}, timeout=0.5
        )
        try:
            with self.assertRaises(MCPError):
                executor.list_tools()
        finally:
            executor.close()

    def test_fake_mcp_early_exit_raises(self):
        executor = FreefallMCPExecutor(
            command=[sys.executable, FAKE_SERVER], env={"FAKE_MCP_EXIT": "1"}, timeout=1.5
        )
        try:
            with self.assertRaises(MCPError):
                executor.list_tools()
        finally:
            executor.close()


if __name__ == "__main__":
    unittest.main()
