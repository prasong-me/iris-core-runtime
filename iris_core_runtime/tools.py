"""Server-owned tool catalog.

The runtime holds every credential and every executable route definition.
Callers (an operator console or an AI client over MCP) name a tool and pass
arguments; they never supply a command, a callable, or a key. That boundary is
what keeps tools usable by an AI without handing it anything to carry.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Callable

from .controller import RuntimeConfig, RuntimeController
from .behavior import behavior_report, ingest_behavior_event
from .news import collect_news, read_news
from .errors import RuntimeGuardError
from .routes import RouteSpec
from .storage import get_ledger, get_summary_store, storage_backend_name
from . import resume as resume_ops

SERVICE_NAME = "iris-core-runtime"
IRIS_WIDGET_URI = "ui://iris/control-center-v1.html"


@dataclass(frozen=True)
class ToolContext:
    """Everything a tool needs to act on behalf of a caller.

    ``resolve_scope`` returns the jailed workspace for a scope id and is the
    only way a tool reaches storage, so scope isolation stays in one place.
    """

    resolve_scope: Callable[[str], Any]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[ToolContext, dict[str, Any]], Any]

    def public_definition(self) -> dict[str, Any]:
        result = {"name": self.name, "description": self.description, "inputSchema": self.input_schema}
        if self.name == "iris_ping":
            result["_meta"] = {
                "ui": {"resourceUri": IRIS_WIDGET_URI, "visibility": ["model", "app"]},
                "openai/widgetDescription": "IRIS Control Center overview. Shows the app/runtime boundary and evidence-first operating rule.",
            }
            result["annotations"] = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
        elif self.name in {"iris_state", "iris_summaries"}:
            result["annotations"] = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
        elif self.name == "iris_dispatch":
            result["annotations"] = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": True}
        elif self.name == "iris_summary_save":
            result["annotations"] = {"readOnlyHint": False, "destructiveHint": False, "openWorldHint": False}
        return result


def _require_object(arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("TOOL_ARGUMENTS_MUST_BE_OBJECT")
    return arguments


def _string_arg(arguments: dict[str, Any], key: str, default: str | None = None) -> str:
    value = arguments.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise RuntimeGuardError(f"TOOL_ARGUMENT_REQUIRED:{key}")
    return value


def _positive_int(arguments: dict[str, Any], key: str, default: int) -> int:
    value = arguments.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise RuntimeGuardError(f"TOOL_ARGUMENT_INVALID:{key}")
    return min(value, 100)


def server_routes() -> dict[str, RouteSpec]:
    """Route definitions come from the deployment, never from the caller."""
    raw = os.getenv("IRIS_ROUTES", "").strip()
    if not raw:
        raise RuntimeGuardError("IRIS_ROUTES_NOT_CONFIGURED")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeGuardError(f"IRIS_ROUTES_INVALID_JSON: {exc}") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise RuntimeGuardError("IRIS_ROUTES_MUST_BE_OBJECT")
    routes: dict[str, RouteSpec] = {}
    for route_id, spec in parsed.items():
        if not isinstance(route_id, str) or not isinstance(spec, dict) or not isinstance(spec.get("kind"), str):
            raise RuntimeGuardError(f"IRIS_ROUTES_INVALID_ROUTE:{route_id}")
        config = spec.get("config", {})
        if not isinstance(config, dict):
            raise RuntimeGuardError(f"IRIS_ROUTES_INVALID_CONFIG:{route_id}")
        routes[route_id] = RouteSpec(route_id=route_id, kind=spec["kind"], config=config)
    return routes


def dispatch_config() -> RuntimeConfig:
    routes = server_routes()
    primary = os.getenv("IRIS_PRIMARY_ROUTE", "").strip()
    secondary = os.getenv("IRIS_SECONDARY_ROUTE", "").strip()
    attempts_raw = os.getenv("IRIS_MAX_ATTEMPTS", "1").strip()
    try:
        attempts = int(attempts_raw)
    except ValueError as exc:
        raise RuntimeGuardError(f"IRIS_MAX_ATTEMPTS_INVALID: {attempts_raw}") from exc
    return RuntimeConfig(
        two_tier_mode=True,
        primary_route=primary,
        secondary_route=secondary,
        max_attempts_on_route=min(max(attempts, 1), 10),
        routes=routes,
    )


def ping(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    _require_object(arguments)
    return {"status": "ok", "service": SERVICE_NAME}


def read_state(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    limit = _positive_int(arguments, "limit", 20)
    ledger = get_ledger(ctx.resolve_scope(scope_id), scope_id)
    verification, entries = ledger.read_snapshot(limit)
    return {
        "scope_id": scope_id,
        "storage_backend": storage_backend_name(ledger),
        "exists": verification["entries"] > 0,
        "ledger": verification,
        "entries": entries,
        "latest": entries[-1] if entries else None,
        "returned_count": len(entries),
        "complete": len(entries) == verification["entries"],
    }


def dispatch(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    evidence_id = _string_arg(arguments, "evidence_id")
    payload = arguments.get("payload")
    if not isinstance(payload, dict):
        raise RuntimeGuardError("TOOL_ARGUMENT_REQUIRED:payload")
    scoped_workspace = ctx.resolve_scope(scope_id)
    config = dispatch_config()
    controller = RuntimeController(scoped_workspace, config)
    controller.ledger = get_ledger(scoped_workspace, scope_id)
    return {"scope_id": scope_id, **controller.dispatch(evidence_id, payload)}


def list_summaries(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    limit = _positive_int(arguments, "limit", 20)
    items = get_summary_store(ctx.resolve_scope(scope_id)).list_summaries(scope_id, limit)
    return {"scope_id": scope_id, "count": len(items), "summaries": items}


def save_summary(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    window_id = _string_arg(arguments, "window_id")
    summary_text = _string_arg(arguments, "summary_text")
    refs = arguments.get("artifact_refs", [])
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        raise RuntimeGuardError("TOOL_ARGUMENT_INVALID:artifact_refs")
    saved = get_summary_store(ctx.resolve_scope(scope_id)).save_summary(scope_id, window_id, summary_text, refs)
    return {"status": "saved", **saved}


def record_behavior(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    event = arguments.get("event")
    if not isinstance(event, dict):
        raise RuntimeGuardError("TOOL_ARGUMENT_REQUIRED:event")
    return ingest_behavior_event(ctx.resolve_scope(scope_id), scope_id, event)


def inspect_behavior(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    limit = _positive_int(arguments, "limit", 100)
    return behavior_report(ctx.resolve_scope(scope_id), scope_id, limit)


def collect_news_tool(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    maximum = _positive_int(arguments, "max_items_per_feed", 15)
    return collect_news(ctx.resolve_scope(scope_id), scope_id, maximum)


def read_news_tool(ctx: ToolContext, arguments: dict[str, Any]) -> dict[str, Any]:
    arguments = _require_object(arguments)
    scope_id = _string_arg(arguments, "scope_id", "default")
    limit = _positive_int(arguments, "limit", 50)
    return read_news(ctx.resolve_scope(scope_id), scope_id, limit)


def build_catalog(ctx: ToolContext) -> dict[str, ToolSpec]:
    scope_field = {"type": "string", "description": "Workspace scope id. Defaults to 'default'."}
    specs = [
        ToolSpec(
            name="iris_ping",
            description="Verify the IRIS Core Runtime MCP connection is live.",
            input_schema={"type": "object", "properties": {}},
            handler=ping,
        ),
        ToolSpec(
            name="iris_state",
            description="Read the verified evidence ledger and recent entries for a scope.",
            input_schema={
                "type": "object",
                "properties": {"scope_id": scope_field, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            },
            handler=read_state,
        ),
        ToolSpec(
            name="iris_dispatch",
            description=(
                "Run the deployment's configured two-tier dispatch for a payload. "
                "Routes and credentials are held by the runtime; the caller supplies only the work."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "evidence_id": {"type": "string", "description": "Unique evidence id; replays are rejected."},
                    "scope_id": scope_field,
                    "payload": {"type": "object", "description": "Work item handed to the primary route."},
                },
                "required": ["evidence_id", "payload"],
            },
            handler=dispatch,
        ),
        ToolSpec(
            name="iris_summaries",
            description="List rolling window summaries stored for a scope.",
            input_schema={
                "type": "object",
                "properties": {"scope_id": scope_field, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
            },
            handler=list_summaries,
        ),
        ToolSpec(
            name="iris_summary_save",
            description="Persist a rolling window summary for a scope.",
            input_schema={
                "type": "object",
                "properties": {
                    "scope_id": scope_field,
                    "window_id": {"type": "string"},
                    "summary_text": {"type": "string"},
                    "artifact_refs": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["window_id", "summary_text"],
            },
            handler=save_summary,
        ),
        ToolSpec(
            name="iris_behavior_record",
            description="Record one AI activity observation and a separate deterministic analysis entry in the append-only evidence ledger.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "event": {"type": "object"}}, "required": ["event"]},
            handler=record_behavior,
        ),
        ToolSpec(
            name="iris_behavior_report",
            description="Verify the evidence ledger and summarize AI behavior findings from the recent evidence window.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}},
            handler=inspect_behavior,
        ),
        ToolSpec(
            name="iris_news_collect",
            description="Collect allowlisted engineering and infrastructure RSS feeds and persist each source-attributed item in the append-only evidence ledger.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "max_items_per_feed": {"type": "integer", "minimum": 1, "maximum": 30}}},
            handler=collect_news_tool,
        ),
        ToolSpec(
            name="iris_news_read",
            description="Read collected news items and verify the evidence ledger.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}},
            handler=read_news_tool,
        ),
        ToolSpec(
            name="resume_load",
            description="Load the canonical Portable-Memory-Ledger index from GitHub main and return its source SHA and content.",
            input_schema={"type": "object", "properties": {}},
            handler=resume_ops.load,
        ),
        ToolSpec(
            name="resume_locate",
            description="Locate topics and source paths in the canonical Resume Memory Index.",
            input_schema={"type": "object", "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 500}}, "required": ["query"]},
            handler=resume_ops.locate,
        ),
        ToolSpec(
            name="resume_reconstruct",
            description="Reconstruct prior work from the canonical Memory Index, selected source files, and verified IRIS runtime evidence.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "paths": {"type": "array", "items": {"type": "string"}, "maxItems": 8}}},
            handler=resume_ops.reconstruct,
        ),
        ToolSpec(
            name="resume_continue",
            description="Reconstruct a task's latest context and optionally dispatch the task through the runtime's configured route when allow_dispatch is true.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "task": {"type": "string", "minLength": 1, "maxLength": 4000}, "paths": {"type": "array", "items": {"type": "string"}, "maxItems": 8}, "allow_dispatch": {"type": "boolean"}, "evidence_id": {"type": "string", "maxLength": 160}}, "required": ["task"]},
            handler=resume_ops.continue_work,
        ),
        ToolSpec(
            name="resume_save",
            description="Append a Resume record to the IRIS evidence ledger with hash-chain verification. This runtime write does not commit to GitHub.",
            input_schema={"type": "object", "properties": {"scope_id": scope_field, "evidence_id": {"type": "string", "minLength": 1, "maxLength": 160}, "title": {"type": "string", "minLength": 1, "maxLength": 300}, "content": {"type": "string", "minLength": 1, "maxLength": 20000}, "evidence_status": {"type": "string", "enum": ["OBSERVED", "DECLARED", "UNKNOWN", "BLOCKED"]}, "artifact_refs": {"type": "array", "items": {"type": "string"}, "maxItems": 30}}, "required": ["evidence_id", "title", "content"]},
            handler=resume_ops.save,
        ),
    ]
    return {spec.name: spec for spec in specs}


def catalog_definitions(ctx: ToolContext) -> list[dict[str, Any]]:
    return [spec.public_definition() for spec in build_catalog(ctx).values()]


if __name__ == "__main__":
    from pathlib import Path

    print(json.dumps({"service": SERVICE_NAME, "tools": catalog_definitions(ToolContext(resolve_scope=lambda _: Path(".")))}, indent=2))
