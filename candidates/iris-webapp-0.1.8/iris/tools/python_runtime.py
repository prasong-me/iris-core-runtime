"""Allowlisted trusted Python module runner.

This executes only pre-installed modules under iris/python_tools. It does not
accept source text or paths from callers. A subprocess, timeout, bounded output,
minimal environment and per-task working directory reduce accidental impact,
but this is not an OS-level security sandbox.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

PYTHON_TOOLS_DIR = Path(__file__).resolve().parents[1] / "python_tools"
MAX_INPUT_BYTES = 64 * 1024
MAX_OUTPUT_CHARS = 16_384
MAX_TIMEOUT_SECONDS = 30
DEFAULT_TIMEOUT_SECONDS = 10
MODULE_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class PythonRuntimePolicyError(ValueError):
    """Raised when a Python tool invocation violates its allowlist policy."""


def _allowlist() -> set[str]:
    raw = os.getenv("IRIS_PYTHON_MODULE_ALLOWLIST", "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def execute_python_tool(payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
    module_id = payload.get("module_id")
    module_input = payload.get("input", {})
    timeout = payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)

    if not isinstance(module_id, str) or not MODULE_ID.fullmatch(module_id):
        raise PythonRuntimePolicyError("module_id must be a valid registered module identifier")
    if module_id not in _allowlist():
        raise PythonRuntimePolicyError(f"Python module is not in IRIS_PYTHON_MODULE_ALLOWLIST: {module_id}")
    if not isinstance(module_input, dict):
        raise PythonRuntimePolicyError("input must be a JSON object")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise PythonRuntimePolicyError("timeout_seconds must be a number")
    if timeout <= 0 or timeout > MAX_TIMEOUT_SECONDS:
        raise PythonRuntimePolicyError(f"timeout_seconds must be between 0 and {MAX_TIMEOUT_SECONDS}")

    module_path = (PYTHON_TOOLS_DIR / f"{module_id}.py").resolve()
    if module_path.parent != PYTHON_TOOLS_DIR.resolve() or not module_path.is_file():
        raise PythonRuntimePolicyError(f"Trusted Python module is not installed: {module_id}")

    request_bytes = json.dumps(module_input, ensure_ascii=False).encode("utf-8")
    if len(request_bytes) > MAX_INPUT_BYTES:
        raise PythonRuntimePolicyError(f"Python tool input exceeds {MAX_INPUT_BYTES} bytes")

    task_workspace = workspace.resolve()
    task_workspace.mkdir(parents=True, exist_ok=True)
    env = {"PYTHONIOENCODING": "utf-8", "PYTHONHASHSEED": "0"}

    try:
        completed = subprocess.run(
            [sys.executable, "-I", str(module_path)],
            input=request_bytes,
            cwd=task_workspace,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=float(timeout),
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"Python module {module_id} exceeded {float(timeout)} seconds") from exc

    stdout = completed.stdout[:MAX_OUTPUT_CHARS].decode("utf-8", errors="replace")
    stderr = completed.stderr[:MAX_OUTPUT_CHARS].decode("utf-8", errors="replace")
    if len(completed.stdout) > MAX_OUTPUT_CHARS or len(completed.stderr) > MAX_OUTPUT_CHARS:
        raise PythonRuntimePolicyError("Python tool output exceeded the configured output limit")
    if completed.returncode != 0:
        raise RuntimeError(f"Python module {module_id} failed ({completed.returncode}): {stderr[:2000]}")
    try:
        output = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Python module {module_id} returned invalid JSON") from exc
    if not isinstance(output, dict):
        raise RuntimeError(f"Python module {module_id} must return a JSON object")

    return {
        "module_id": module_id,
        "returncode": completed.returncode,
        "output": output,
        "stderr": stderr,
        "workspace": task_workspace.name,
        "execution_mode": "allowlisted_subprocess_not_os_sandbox",
    }
