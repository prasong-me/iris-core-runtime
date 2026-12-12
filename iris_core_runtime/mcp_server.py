from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .controller import RuntimeConfig, RuntimeController
from .routes import RouteSpec

MODULE_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
ROOT = Path(os.getenv("IRIS_RUNTIME_WORKSPACE", ".iris-runtime")).resolve()
REGISTRY_PATH = Path(os.getenv("IRIS_MODULE_REGISTRY", "registry/modules.json")).resolve()
mcp = FastMCP("IRIS Module Control Plane")


def _read_registry() -> dict[str, Any]:
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"expected_units": {"working_units": 5, "python_scripts": 61, "total": 66}, "modules": []}
    if not isinstance(data, dict) or not isinstance(data.get("modules"), list):
        raise ValueError("MODULE_REGISTRY_INVALID")
    return data


def _module(module_id: str) -> dict[str, Any] | None:
    if not MODULE_ID.fullmatch(module_id):
        raise ValueError("MODULE_ID_INVALID")
    for item in _read_registry()["modules"]:
        if isinstance(item, dict) and item.get("module_id") == module_id:
            return item
    return None


@mcp.tool()
def iris_registry_summary() -> dict[str, Any]:
    """Return declared target counts and the currently registered module identities."""
    registry = _read_registry()
    modules = registry["modules"]
    expected = registry.get("expected_units", {"working_units": 5, "python_scripts": 61, "total": 66})
    registered = len(modules)
    return {
        "registry_id": registry.get("registry_id", "UNKNOWN"),
        "expected": expected,
        "registered": registered,
        "unregistered": max(0, int(expected.get("total", 66)) - registered),
        "identity_complete": registered == int(expected.get("total", 66)),
        "module_ids": [m.get("module_id") for m in modules if isinstance(m, dict)],
    }


@mcp.tool()
def iris_module_inspect(module_id: str) -> dict[str, Any]:
    """Read one module's identity and capability declaration; never invent missing fields."""
    item = _module(module_id)
    if item is None:
        return {"status": "UNKNOWN", "module_id": module_id, "reason": "MODULE_ID_NOT_REGISTERED"}
    required = ("module_id", "name", "meaning", "capabilities", "function", "input_contract",
                "output_contract", "dependencies", "interface", "state", "execution", "evidence")
    missing = [key for key in required if key not in item]
    return {"status": "OBSERVED" if not missing else "INCOMPLETE", "module": item, "missing_fields": missing}


@mcp.tool()
def iris_module_dispatch(module_id: str, evidence_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Dispatch only through a registered, explicitly enabled module route. Unregistered modules fail closed."""
    item = _module(module_id)
    if item is None:
        return {"status": "BLOCKED", "reason": "MODULE_ID_NOT_REGISTERED", "module_id": module_id}
    execution = item.get("execution")
    if not isinstance(execution, dict) or execution.get("enabled") is not True:
        return {"status": "BLOCKED", "reason": "MODULE_EXECUTION_NOT_ENABLED", "module_id": module_id}
    route = execution.get("route")
    if not isinstance(route, dict):
        return {"status": "BLOCKED", "reason": "MODULE_ROUTE_NOT_DECLARED", "module_id": module_id}
    route_id = "module_" + module_id
    kind = route.get("kind")
    if kind not in {"python_callable", "http_json"}:
        return {"status": "BLOCKED", "reason": "ROUTE_KIND_NOT_ALLOWED", "module_id": module_id}
    route_spec = RouteSpec(route_id=route_id, kind=kind, config=route.get("config", {}))
    fallback = execution.get("fallback")
    if not isinstance(fallback, dict) or fallback.get("kind") not in {"python_callable", "http_json"}:
        return {"status": "BLOCKED", "reason": "SECONDARY_ROUTE_NOT_DECLARED", "module_id": module_id}
    fallback_id = "fallback_" + module_id
    config = RuntimeConfig(
        two_tier_mode=True,
        primary_route=route_id,
        secondary_route=fallback_id,
        max_attempts_on_route=1,
        routes={
            route_id: route_spec,
            fallback_id: RouteSpec(route_id=fallback_id, kind=fallback["kind"], config=fallback.get("config", {})),
        },
    )
    result = RuntimeController(ROOT, config).dispatch(evidence_id, payload)
    return {"status": "EXECUTED" if result.get("success") else "FAILED", "module_id": module_id, **result}


def main() -> None:
    transport = os.getenv("IRIS_MCP_TRANSPORT", "stdio")
    if transport not in {"stdio", "streamable-http"}:
        raise RuntimeError("IRIS_MCP_TRANSPORT_MUST_BE_STDIO_OR_STREAMABLE_HTTP")
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
