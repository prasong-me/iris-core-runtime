"""Minimal MCP stdio server backed by the existing IRIS CoreController.

Implements the MCP JSON-RPC initialize, ping, tools/list and tools/call flow
without introducing a second registry or execution controller. Only stdio is
implemented; this module does not expose an unauthenticated network endpoint.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, TextIO

from iris.api import controller, registry

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
SERVER_NAME = "iris-mcp-stdio"
SERVER_VERSION = "0.1.0"


def _permissions() -> list[str]:
    raw = os.getenv("IRIS_MCP_PERMISSIONS", "")
    return sorted({part.strip() for part in raw.split(",") if part.strip()})


def _tool_definitions() -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = []
    for skill_id, skill in sorted(registry.skills.items()):
        tools.append({
            "name": skill_id,
            "description": str(skill.get("description") or skill.get("name") or skill_id),
            "inputSchema": skill.get("input_schema") or {"type": "object", "properties": {}},
        })
    return tools


def _response(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid JSON-RPC request")

    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}
    is_notification = "id" not in message

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        protocol_version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return _response(request_id, {
            "protocolVersion": protocol_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": "IRIS exposes registered Skills as MCP tools. Calls run through CoreController.run_task and server-configured permissions.",
        })
    if method == "ping":
        return _response(request_id, {})
    if method == "tools/list":
        return _response(request_id, {"tools": _tool_definitions()})
    if method == "tools/call":
        if not isinstance(params, dict):
            return _error(request_id, -32602, "params must be an object")
        skill_id = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(skill_id, str) or not skill_id:
            return _error(request_id, -32602, "name must be a non-empty Skill ID")
        if not isinstance(arguments, dict):
            return _error(request_id, -32602, "arguments must be an object")
        if skill_id not in registry.skills:
            return _response(request_id, {
                "content": [{"type": "text", "text": f"Unknown IRIS Skill: {skill_id}"}],
                "isError": True,
            })
        try:
            result = controller.run_task(skill_id, arguments, _permissions())
            return _response(request_id, {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": False,
            })
        except Exception as exc:
            return _response(request_id, {
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True,
            })

    if is_notification:
        return None
    return _error(request_id, -32601, f"Method not found: {method}")


def serve(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    """Serve newline-delimited JSON-RPC messages over MCP stdio transport."""
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "Parse error")
        else:
            response = handle_message(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()


def main() -> None:
    serve()


if __name__ == "__main__":
    main()
