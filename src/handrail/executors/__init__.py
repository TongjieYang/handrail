"""Executor adapters: Freefall MCP (stdio) and a deterministic mock."""

from .base import Executor
from .mock import MockExecutor
from .freefall_mcp import FreefallMCPExecutor, MCPError

__all__ = ["Executor", "MockExecutor", "FreefallMCPExecutor", "MCPError"]
