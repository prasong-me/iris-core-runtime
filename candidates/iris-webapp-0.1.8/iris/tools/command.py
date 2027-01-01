"""Restricted command adapter for IRIS.

This is an allowlisted host-command adapter, not an arbitrary shell or code runner.
It executes argv directly (shell=False) inside the task workspace.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

MAX_ARGS = 64
MAX_ARG_LENGTH = 4096
MAX_OUTPUT_CHARS = 16_384
DEFAULT_TIMEOUT_SECONDS = 10
MAX_TIMEOUT_SECONDS = 30


class CommandPolicyError(ValueError):
    """Raised when a command request violates the local execution policy."""


def _allowlist() -> set[str]:
    raw = os.getenv("IRIS_COMMAND_ALLOWLIST", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def execute_command(payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
    executable = payload.get("executable")
    args = payload.get("args", [])
    timeout = payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)

    if not isinstance(executable, str) or not executable or executable.strip() != executable:
        raise CommandPolicyError("executable must be a non-empty exact executable name")
    if "/" in executable or "\\" in executable or executable in {".", ".."}:
        raise CommandPolicyError("executable paths are not accepted; use an allowlisted executable name")
    allowed = _allowlist()
    if executable not in allowed:
        raise CommandPolicyError(f"executable is not in IRIS_COMMAND_ALLOWLIST: {executable}")
    if not isinstance(args, list) or len(args) > MAX_ARGS:
        raise CommandPolicyError(f"args must be a list with at most {MAX_ARGS} entries")
    if any(not isinstance(arg, str) or len(arg) > MAX_ARG_LENGTH or "\x00" in arg for arg in args):
        raise CommandPolicyError("each argument must be a string of at most 4096 characters without NUL bytes")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise CommandPolicyError("timeout_seconds must be a number")
    if timeout <= 0 or timeout > MAX_TIMEOUT_SECONDS:
        raise CommandPolicyError(f"timeout_seconds must be between 0 and {MAX_TIMEOUT_SECONDS}")

    resolved = shutil.which(executable)
    if resolved is None:
        raise CommandPolicyError(f"allowlisted executable is not installed or not on PATH: {executable}")

    task_workspace = workspace.resolve()
    task_workspace.mkdir(parents=True, exist_ok=True)
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT", "WINDIR") if key in os.environ}
    env["LANG"] = "C.UTF-8"

    try:
        completed = subprocess.run(
            [resolved, *args],
            cwd=task_workspace,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=float(timeout),
            check=False,
            shell=False,
        )
        return {
            "executable": executable,
            "args": list(args),
            "returncode": completed.returncode,
            "stdout": completed.stdout[:MAX_OUTPUT_CHARS],
            "stderr": completed.stderr[:MAX_OUTPUT_CHARS],
            "stdout_truncated": len(completed.stdout) > MAX_OUTPUT_CHARS,
            "stderr_truncated": len(completed.stderr) > MAX_OUTPUT_CHARS,
            "timed_out": False,
            "workspace": task_workspace.name,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        return {
            "executable": executable,
            "args": list(args),
            "returncode": None,
            "stdout": str(stdout)[:MAX_OUTPUT_CHARS],
            "stderr": str(stderr)[:MAX_OUTPUT_CHARS],
            "stdout_truncated": len(str(stdout)) > MAX_OUTPUT_CHARS,
            "stderr_truncated": len(str(stderr)) > MAX_OUTPUT_CHARS,
            "timed_out": True,
            "timeout_seconds": float(timeout),
            "workspace": task_workspace.name,
        }
