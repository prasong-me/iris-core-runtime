"""Provider-neutral request/response contract used behind IRIS tool adapters."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class ProviderRequest:
    request_id: str
    prompt: str
    model: str
    max_output_tokens: int = 512
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderResponse:
    provider_id: str
    request_id: str
    model: str
    output_text: str
    provider_response_id: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class AIProviderAdapter(Protocol):
    provider_id: str

    def invoke(self, request: ProviderRequest) -> ProviderResponse:
        """Send a provider request and normalize its response."""
