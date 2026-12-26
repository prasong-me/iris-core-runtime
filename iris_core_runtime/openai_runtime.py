"""OpenAI Agents SDK adapter for the IRIS Core Runtime.

IRIS remains the source of truth for state and evidence. OpenAI runs bounded
model turns; all side effects pass through the existing server-owned dispatcher.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Any

from .errors import RuntimeGuardError
from .storage import get_ledger, storage_backend_name
from .tools import ToolContext, dispatch
from continuity_kernel.agent_events import AgentLifecycleHooks, ShellEventRuntime, SHELL_COMMANDS


async def execute_openai_agent(
    *,
    scope_id: str,
    evidence_id: str,
    user_input: str,
    workspace: Path,
    tool_context: ToolContext,
    tool_catalog: dict,
    allow_dispatch: bool = False,
    max_turns: int = 8,
    max_dispatch_calls: int = 4,
    max_shell_calls: int = 4,
) -> dict[str, Any]:
    """Execute one bounded Agent run and verify its evidence write-back."""
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise RuntimeGuardError("OPENAI_API_KEY_REQUIRED")
    model = os.getenv("IRIS_OPENAI_MODEL", "").strip()
    if not model:
        raise RuntimeGuardError("IRIS_OPENAI_MODEL_REQUIRED")

    try:
        from agents import Agent, FunctionTool, RunConfig, RunHooks, Runner
    except ImportError as exc:
        raise RuntimeGuardError("OPENAI_AGENTS_SDK_NOT_INSTALLED") from exc

    trace_id = "iris-trace-" + uuid.uuid4().hex
    ledger = awa¶»§q«^