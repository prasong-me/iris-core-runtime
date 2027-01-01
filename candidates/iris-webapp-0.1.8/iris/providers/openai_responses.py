"""OpenAI Responses API adapter with injectable transport for offline tests.

No request is made during import, discovery, or startup. A request is sent only
when an authorized IRIS Skill is explicitly executed and credentials are set.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from iris.providers.contracts import ProviderRequest, ProviderResponse

ENDPOINT = "https://api.openai.com/v1/responses"
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_PROMPT_CHARS = 100_000
MAX_OUTPUT_TOKENS = 4096
DEFAULT_TIMEOUT_SECONDS = 30


class ProviderConfigurationError(RuntimeError):
    """Provider configuration is absent or invalid."""


class ProviderRequestError(RuntimeError):
    """The provider request failed or returned an invalid response."""


def _http_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
            return int(response.status), data
    except urllib.error.HTTPError as exc:
        # Do not propagate provider response bodies, which may contain sensitive details.
        raise ProviderRequestError(f"Provider HTTP request failed with status {exc.code}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ProviderRequestError(f"Provider transport failed: {type(exc).__name__}") from None


class OpenAIResponsesAdapter:
    provider_id = "openai"
    adapter_type = "ai_provider:openai_responses"

    def __init__(self, transport: Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]] | None = None):
        self._transport = transport or _http_transport

    def invoke(self, request: ProviderRequest) -> ProviderResponse:
        api_key = os.getenv("IRIS_OPENAI_API_KEY", "").strip()
        configured_model = os.getenv("IRIS_OPENAI_MODEL", "").strip()
        if not api_key or not configured_model:
            raise ProviderConfigurationError("Set IRIS_OPENAI_API_KEY and IRIS_OPENAI_MODEL")
        if request.model != configured_model:
            raise ProviderConfigurationError("Requested model does not match configured IRIS_OPENAI_MODEL")

        body = json.dumps({
            "model": configured_model,
            "input": request.prompt,
            "max_output_tokens": request.max_output_tokens,
        }, ensure_ascii=False).encode("utf-8")
        status, raw = self._transport(
            ENDPOINT,
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            body,
            float(request.metadata.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)),
        )
        if status < 200 or status >= 300:
            raise ProviderRequestError(f"Provider returned HTTP status {status}")
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderRequestError("Provider response exceeded the configured size limit")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ProviderRequestError("Provider returned invalid JSON") from None

        output_parts: list[str] = []
        for item in payload.get("output", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            for content in item.get("content", []):
                if isinstance(content, dict) and content.get("type") == "output_text":
                    text = content.get("text")
                    if isinstance(text, str):
                        output_parts.append(text)
        output_text = "\n".join(output_parts)
        if not output_text:
            raise ProviderRequestError("Provider response contained no output text")

        usage = payload.get("usage", {}) if isinstance(payload, dict) else {}
        if not isinstance(usage, dict):
            usage = {}
        return ProviderResponse(
            provider_id=self.provider_id,
            request_id=request.request_id,
            model=str(payload.get("model") or configured_model),
            output_text=output_text,
            provider_response_id=payload.get("id") if isinstance(payload.get("id"), str) else None,
            usage=usage,
        )


class OpenAIResponsesToolAdapter:
    """Maps an IRIS Tool call to the provider-neutral contract."""
    adapter_type = "ai_provider:openai_responses"

    def __init__(self, provider: OpenAIResponsesAdapter | None = None):
        self.provider = provider or OpenAIResponsesAdapter()

    def invoke(self, payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
        prompt = payload.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError(f"prompt must be a non-empty string up to {MAX_PROMPT_CHARS} characters")
        max_tokens = payload.get("max_output_tokens", 512)
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= MAX_OUTPUT_TOKENS:
            raise ValueError(f"max_output_tokens must be an integer from 1 to {MAX_OUTPUT_TOKENS}")
        timeout = payload.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 90:
            raise ValueError("timeout_seconds must be between 1 and 90")
        model = os.getenv("IRIS_OPENAI_MODEL", "").strip()
        if not model:
            raise ProviderConfigurationError("Set IRIS_OPENAI_MODEL")

        request_id = f"provreq_{uuid4().hex}"
        request = ProviderRequest(
            request_id=request_id,
            prompt=prompt,
            model=model,
            max_output_tokens=max_tokens,
            metadata={"timeout_seconds": timeout},
        )
        response = self.provider.invoke(request)
        artifact = workspace / "provider-response.json"
        artifact.write_text(json.dumps({
            "provider_id": response.provider_id,
            "request_id": response.request_id,
            "provider_response_id": response.provider_response_id,
            "model": response.model,
            "usage": response.usage,
            "output_text": response.output_text,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "provider_id": response.provider_id,
            "request_id": response.request_id,
            "provider_response_id": response.provider_response_id,
            "model": response.model,
            "output_text": response.output_text,
            "usage": response.usage,
            "artifact": artifact.name,
            "dispatch_status": "RESPONSE_RECEIVED",
        }
