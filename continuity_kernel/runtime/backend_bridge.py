from __future__ import annotations

"""Loopback-only host adapter for the existing IRIS/Continuity Kernel API.

The local API uses the checked-out repository and a file workspace on the persistent
Vercel Drive. Its bearer token is generated locally, stored with mode 0600, and never
printed. The server binds only to 127.0.0.1 and mutations remain disabled.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

READ_ONLY_TOOLS = frozenset({
    "iris_ping", "iris_state", "iris_summaries", "iris_behavior_report",
    "iris_news_read", "resume_load", "resume_locate", "resume_reconstruct",
})
SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DEFAULT_BASE_URL = "http://127.0.0.1:8765"


def validate_scope_id(scope_id: str) -> str:
    if not isinstance(scope_id, str) or not SCOPE_PATTERN.fullmatch(scope_id) or ".." in scope_id:
        raise ValueError("INVALID_SCOPE_ID")
    return scope_id


def validate_tool_request(tool_name: str, arguments: dict[str, Any], scope_id: str) -> dict[str, Any]:
    if tool_name not in READ_ONLY_TOOLS:
        raise ValueError("BACKEND_TOOL_NOT_READ_ONLY")
    if not isinstance(arguments, dict):
        raise ValueError("BACKEND_ARGUMENTS_MUST_BE_OBJECT")
    validate_scope_id(scope_id)
    safe_arguments = dict(arguments)
    if "scope_id" in safe_arguments and safe_arguments["scope_id"] != scope_id:
        raise ValueError("CROSS_SCOPE_TOOL_ARGUMENT")
    if tool_name != "iris_ping":
        safe_arguments["scope_id"] = scope_id
    return safe_arguments


def build_ck_run_arguments(tool_name: str, arguments: dict[str, Any], scope_id: str) -> dict[str, Any]:
    return {
        "instruction": f"Run read-only IRIS capability {tool_name}",
        "tool_name": tool_name,
        "arguments": validate_tool_request(tool_name, arguments, scope_id),
        "scope_id": scope_id,
        "authorized": False,
    }


def _ck_home() -> Path:
    return Path(os.getenv("CK_HOME", "/var/lib/continuity")).expanduser().resolve()


def _backend_root() -> Path:
    return _ck_home() / "backend"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _base_url() -> str:
    value = os.getenv("CK_BACKEND_LOCAL_URL", DEFAULT_BASE_URL).rstrip("/")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("BACKEND_URL_MUST_BE_LOOPBACK_HTTP")
    return value


def _load_or_create_runtime_env() -> dict[str, str]:
    root = _backend_root()
    root.mkdir(parents=True, exist_ok=True)
    path = root / "runtime.env"
    values: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" not in line or line.lstrip().startswith("#"):
                continue
            key, value = line.split("=", 1)
            if key in {
                "IRIS_API_TOKEN", "IRIS_STORAGE_BACKEND", "CK_STORAGE_BACKEND", "IRIS_RUNTIME_WORKSPACE",
                "CONTINUITY_KERNEL_ENABLED", "CK_MUTATIONS_ENABLED", "IRIS_REQUIRE_CONSENT",
            }:
                values[key] = value
    values.setdefault("IRIS_API_TOKEN", secrets.token_urlsafe(48))
    values.update({
        "IRIS_STORAGE_BACKEND": "file",
        "CK_STORAGE_BACKEND": "local_jsonl",
        "IRIS_RUNTIME_WORKSPACE": str(root / "workspace"),
        "CONTINUITY_KERNEL_ENABLED": "true",
        "CK_MUTATIONS_ENABLED": "false",
        "IRIS_REQUIRE_CONSENT": "0",
    })
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)
    return values


def _http_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None,
               token: str | None = None, timeout: float = 5.0) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(1_000_001)
    if len(raw) > 1_000_000:
        raise RuntimeError("BACKEND_RESPONSE_TOO_LARGE")
    result = json.loads(raw.decode()) if raw else {}
    if not isinstance(result, dict):
        raise RuntimeError("BACKEND_RESPONSE_NOT_OBJECT")
    return result


def ensure_backend() -> dict[str, Any]:
    values = _load_or_create_runtime_env()
    base = _base_url()
    try:
        return {"status": "ready", "started": False, "health": _http_json(base + "/health", timeout=1.5)}
    except Exception:
        pass

    root = _backend_root()
    env = os.environ.copy()
    env.update(values)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONPATH"] = str(_repo_root()) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    port = urllib.parse.urlparse(base).port or 8765
    log_path = root / "uvicorn.log"
    with log_path.open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "iris_core_runtime.api:app",
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=str(_repo_root()), env=env, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, close_fds=True, start_new_session=True,
        )
    pid_path = root / "uvicorn.pid"
    pid_path.write_text(str(process.pid), encoding="ascii")
    pid_path.chmod(0o600)
    deadline = time.monotonic() + 25
    last_error = "not started"
    while time.monotonic() < deadline:
        try:
            health = _http_json(base + "/health", timeout=1.5)
            return {"status": "ready", "started": True, "health": health, "pid": process.pid}
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.25)
    tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:] if log_path.exists() else ""
    raise RuntimeError(f"BACKEND_START_FAILED:{last_error}:{tail}")


def _mcp_call(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    token = _load_or_create_runtime_env()["IRIS_API_TOKEN"]
    response = _http_json(
        _base_url() + "/continuity/mcp", method="POST",
        payload={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": name, "arguments": arguments}},
        token=token, timeout=15,
    )
    if "error" in response:
        raise RuntimeError("BACKEND_MCP_ERROR:" + json.dumps(response["error"], ensure_ascii=False))
    content = (response.get("result") or {}).get("content") or []
    if not content or not isinstance(content[0].get("text"), str):
        raise RuntimeError("BACKEND_MCP_EMPTY_RESULT")
    result = json.loads(content[0]["text"])
    if not isinstance(result, dict):
        raise RuntimeError("BACKEND_MCP_RESULT_NOT_OBJECT")
    return result


def _run_read_only(tool_name: str, arguments: dict[str, Any], scope_id: str) -> dict[str, Any]:
    ensure_backend()
    return _mcp_call("ck_run", build_ck_run_arguments(tool_name, arguments, scope_id))


def probe_live_backend() -> dict[str, Any]:
    endpoints = {
        "render": "https://iris-core-runtime.onrender.com",
        "vercel": "https://iris-core-runtime.vercel.app",
    }
    results: dict[str, Any] = {}
    for label, base in endpoints.items():
        try:
            results[label] = {"status": "reachable", "health": _http_json(base + "/health", timeout=12)}
            if label == "render":
                try:
                    catalog = _http_json(base + "/tools", timeout=12)
                    results[label]["tool_count"] = len(catalog.get("tools", []))
                except Exception as exc:
                    results[label]["tools_status"] = f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            results[label] = {"status": "unavailable", "error": f"{type(exc).__name__}: {exc}"}
    return results


def execute(operation: str, scope_id: str = "default") -> dict[str, Any]:
    scope_id = validate_scope_id(scope_id)
    if operation == "live":
        return {"operation": operation, "live_backend": probe_live_backend()}
    if operation == "start":
        return {"operation": operation, "backend": ensure_backend()}
    if operation == "status":
        return {"operation": operation, "backend": ensure_backend(),
                "continuity": _mcp_call("ck_status", {"scope_id": scope_id})}
    if operation == "checkpoints":
        return {"operation": operation, "backend": ensure_backend(),
                "checkpoints": _mcp_call("ck_checkpoints", {"scope_id": scope_id, "limit": 100})}
    if operation == "ping":
        return {"operation": operation, "backend_result": _run_read_only("iris_ping", {}, scope_id)}
    if operation == "read-state":
        return {"operation": operation, "backend_result": _run_read_only(
            "iris_state", {"scope_id": scope_id, "limit": 20}, scope_id)}
    raise ValueError("BACKEND_OPERATION_NOT_ALLOWLISTED")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fixed read-only Continuity/IRIS backend host adapter")
    parser.add_argument("operation", choices=("start", "status", "checkpoints", "ping", "read-state", "live"))
    parser.add_argument("--scope", default="default")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(execute(args.operation, args.scope), ensure_ascii=False, indent=2, default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
