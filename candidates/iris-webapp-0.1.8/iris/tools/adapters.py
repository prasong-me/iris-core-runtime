"""Small adapter contract for binding integrations to the existing IRIS Runtime.

Adapters are executable Python objects registered explicitly by trusted startup
code. Registry manifests describe tools but never import or instantiate code.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol, runtime_checkable


@runtime_checkable
class ToolAdapter(Protocol):
    adapter_type: str

    def invoke(self, payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
        """Execute one tool invocation within its task workspace."""


class CallableToolAdapter:
    """Compatibility adapter around an existing two-argument handler."""

    def __init__(self, handler: Callable[[dict[str, Any], Path], dict[str, Any]],
                 adapter_type: str = "local_callable") -> None:
        if not callable(handler):
            raise TypeError("handler must be callable")
        if not isinstance(adapter_type, str) or not adapter_type.strip():
            raise ValueError("adapter_type must be a non-empty string")
        self._handler = handler
        self.adapter_type = adapter_type

    def invoke(self, payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
        return self._handler(payload, workspace)
