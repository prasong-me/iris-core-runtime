from __future__ import annotations
from pathlib import Path
from typing import Any, Callable
from iris.tools.adapters import CallableToolAdapter, ToolAdapter

Handler = Callable[[dict[str, Any], Path], dict[str, Any]]

class Runtime:
    """Single explicit dispatcher for trusted, registered tool adapters.

    Legacy ``register(tool_id, handler)`` remains supported. Adapter metadata
    augments the same handler map; it is not a second tool registry.
    """
    def __init__(self):
        self.handlers: dict[str, Handler] = {}
        self._adapter_metadata: dict[str, dict[str, str]] = {}

    def register(self, tool_id: str, handler: Handler) -> None:
        """Backward-compatible registration for existing Python handlers."""
        self.register_adapter(tool_id, CallableToolAdapter(handler), source="legacy_register")

    def register_adapter(self, tool_id: str, adapter: ToolAdapter, *, source: str = "startup") -> None:
        if not tool_id or not tool_id.strip():
            raise ValueError("tool_id must be non-empty")
        if tool_id in self.handlers:
            raise ValueError(f"Runtime handler already registered: {tool_id}")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source must be a non-empty string")
        if not isinstance(adapter, ToolAdapter):
            raise TypeError("adapter must implement adapter_type and invoke(payload, workspace)")

        def dispatch(payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
            return adapter.invoke(payload, workspace)

        self.handlers[tool_id] = dispatch
        self._adapter_metadata[tool_id] = {
            "adapter_type": adapter.adapter_type,
            "binding_status": "BOUND",
            "source": source,
        }

    def capabilities(self) -> list[str]:
        return sorted(self.handlers)

    def adapter_details(self, tool_id: str) -> dict[str, str]:
        details = self._adapter_metadata.get(tool_id)
        if details is None:
            return {"adapter_type": "unknown", "binding_status": "UNBOUND", "source": "unknown"}
        return dict(details)

    def execute(self, tool_id: str, payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
        handler = self.handlers.get(tool_id)
        if handler is None:
            raise KeyError(f"No runtime handler registered for tool: {tool_id}")
        if not isinstance(payload, dict):
            raise TypeError("Runtime payload must be a dictionary")
        result = handler(payload, workspace)
        if not isinstance(result, dict):
            raise TypeError(f"Runtime handler {tool_id} must return a dictionary")
        return result
