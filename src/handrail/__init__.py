"""Handrail: safety rails for computer-use agents.

Three planes, one pipeline:

* control  -- the five controls from NVIDIA's NOCA paper, implemented here:
  separation of authority, observation-bound actions, reconciliation instead
  of replay, exact-call approvals, evidence-gated completion;
* execution -- a Freefall MCP (stdio) executor adapter, plus a scripted mock;
* model    -- an experimental DeepSeek chat-completions planner.
"""

__version__ = "0.1.0"
