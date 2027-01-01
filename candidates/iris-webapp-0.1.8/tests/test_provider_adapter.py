import json
from pathlib import Path
import pytest
from iris.providers.contracts import ProviderRequest, ProviderResponse
from iris.providers.openai_responses import (
    ENDPOINT, OpenAIResponsesAdapter, OpenAIResponsesToolAdapter,
    ProviderConfigurationError, ProviderRequestError,
)


def test_openai_responses_adapter_normalizes_response_without_network(monkeypatch):
    monkeypatch.setenv("IRIS_OPENAI_API_KEY", "test-secret")
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "test-model")
    captured = {}

    def fake_transport(url, headers, body, timeout):
        captured.update(url=url, headers=headers, body=json.loads(body), timeout=timeout)
        return 200, json.dumps({
            "id": "resp_test",
            "model": "test-model",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "provider answer"}]}],
            "usage": {"input_tokens": 3, "output_tokens": 4},
        }).encode()

    adapter = OpenAIResponsesAdapter(transport=fake_transport)
    response = adapter.invoke(ProviderRequest("req_test", "hello", "test-model", 100, {"timeout_seconds": 5}))
    assert captured["url"] == ENDPOINT
    assert captured["headers"]["Authorization"] == "Bearer test-secret"
    assert captured["body"]["input"] == "hello"
    assert response.provider_id == "openai"
    assert response.provider_response_id == "resp_test"
    assert response.output_text == "provider answer"
    assert response.usage["input_tokens"] == 3


def test_provider_adapter_fails_closed_without_credentials(monkeypatch):
    monkeypatch.delenv("IRIS_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "test-model")
    adapter = OpenAIResponsesAdapter(transport=lambda *args: pytest.fail("transport must not run"))
    with pytest.raises(ProviderConfigurationError):
        adapter.invoke(ProviderRequest("req", "hello", "test-model"))


def test_provider_adapter_rejects_missing_output_text(monkeypatch):
    monkeypatch.setenv("IRIS_OPENAI_API_KEY", "test-secret")
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "test-model")
    adapter = OpenAIResponsesAdapter(transport=lambda *args: (200, b'{"id":"resp","output":[]}'))
    with pytest.raises(ProviderRequestError, match="no output text"):
        adapter.invoke(ProviderRequest("req", "hello", "test-model"))


def test_provider_tool_adapter_writes_normalized_artifact(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "test-model")

    class FakeProvider:
        provider_id = "fake"
        def invoke(self, request):
            return ProviderResponse("fake", request.request_id, request.model, "offline result", "fake-response", {"tokens": 2})

    adapter = OpenAIResponsesToolAdapter(provider=FakeProvider())
    result = adapter.invoke({"prompt": "do a task"}, tmp_path)
    artifact = json.loads((tmp_path / "provider-response.json").read_text())
    assert result["dispatch_status"] == "RESPONSE_RECEIVED"
    assert result["output_text"] == "offline result"
    assert artifact["provider_response_id"] == "fake-response"


def test_provider_dispatch_uses_existing_controller_permission_and_evidence(tmp_path: Path, monkeypatch):
    from iris.backend.evidence import EvidenceStore
    from iris.core.controller import CoreController, PermissionDenied
    from iris.registry import Registry
    from iris.runtime.executor import Runtime
    from iris.runtime.workspace import WorkspaceManager
    from iris.tools.adapters import CallableToolAdapter
    from iris.tools.handlers import echo
    from iris.tools.command import execute_command
    from iris.tools.python_runtime import execute_python_tool

    monkeypatch.setenv("IRIS_OPENAI_MODEL", "test-model")
    class FakeProvider:
        provider_id = "fake"
        def invoke(self, request):
            return ProviderResponse("fake", request.request_id, request.model, "accepted output", "fake-response", {})

    root = Path(__file__).parent.parent
    registry = Registry(root / "iris" / "skills" / "definitions", root / "iris" / "tools" / "definitions")
    runtime = Runtime()
    runtime.register("echo", echo)
    runtime.register("command_exec", execute_command)
    runtime.register("python_exec", execute_python_tool)
    runtime.register_adapter("ai_provider_dispatch", OpenAIResponsesToolAdapter(provider=FakeProvider()))
    evidence = EvidenceStore(tmp_path / "data")
    controller = CoreController(registry, runtime, WorkspaceManager(tmp_path / "workspaces"), evidence)

    with pytest.raises(PermissionDenied):
        controller.run_task("delegate_ai_task", {"prompt": "blocked"}, [])
    result = controller.run_task("delegate_ai_task", {"prompt": "allowed"}, ["dispatch_ai"])
    assert result["status"] == "succeeded"
    assert result["output"]["output_text"] == "accepted output"
    rows = evidence.list()
    events = [row.get("event_type") for row in rows if row.get("record_type") == "lifecycle_event"]
    assert "PERMISSION_CHECK" in events
    assert "EXECUTION_SUCCEEDED" in events
    assert "TASK_FAILED" in events
