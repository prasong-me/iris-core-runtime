from pathlib import Path
import pytest
from iris.runtime.executor import Runtime
from iris.runtime.workspace import WorkspaceManager

def test_runtime_requires_explicit_registered_handler(tmp_path: Path):
    runtime = Runtime()
    with pytest.raises(KeyError):
        runtime.execute("unregistered", {}, tmp_path)

def test_runtime_rejects_duplicate_handler_registration():
    runtime = Runtime()
    handler = lambda payload, workspace: {"ok": True}
    runtime.register("test", handler)
    with pytest.raises(ValueError):
        runtime.register("test", handler)

def test_runtime_requires_dictionary_output(tmp_path: Path):
    runtime = Runtime()
    runtime.register("bad", lambda payload, workspace: "not-a-dict")
    with pytest.raises(TypeError):
        runtime.execute("bad", {}, tmp_path)

def test_workspace_isolated_per_task(tmp_path: Path):
    manager = WorkspaceManager(tmp_path)
    first = manager.for_task("task_a")
    second = manager.for_task("task_b")
    assert first != second
    assert first.parent == second.parent == tmp_path


def test_runtime_adapter_registration_preserves_single_dispatcher(tmp_path: Path):
    from iris.tools.adapters import CallableToolAdapter

    runtime = Runtime()
    runtime.register_adapter(
        "adapted", CallableToolAdapter(lambda payload, workspace: {"value": payload["value"]}, "test_adapter"),
        source="test",
    )
    assert runtime.capabilities() == ["adapted"]
    assert runtime.adapter_details("adapted") == {
        "adapter_type": "test_adapter", "binding_status": "BOUND", "source": "test"
    }
    assert runtime.execute("adapted", {"value": 7}, tmp_path) == {"value": 7}


def test_legacy_register_remains_backward_compatible(tmp_path: Path):
    runtime = Runtime()
    runtime.register("legacy", lambda payload, workspace: {"ok": True})
    assert runtime.execute("legacy", {}, tmp_path) == {"ok": True}
    assert runtime.adapter_details("legacy")["binding_status"] == "BOUND"


def test_runtime_rejects_invalid_adapter():
    runtime = Runtime()
    with pytest.raises(TypeError, match="implement adapter_type"):
        runtime.register_adapter("invalid", object())
