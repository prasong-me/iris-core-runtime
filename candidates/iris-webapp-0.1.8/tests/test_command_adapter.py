from pathlib import Path
import shutil
import pytest
from iris.tools.command import CommandPolicyError, execute_command


def test_command_adapter_requires_explicit_allowlist(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("IRIS_COMMAND_ALLOWLIST", raising=False)
    with pytest.raises(CommandPolicyError, match="not in IRIS_COMMAND_ALLOWLIST"):
        execute_command({"executable": "printf", "args": ["--version"]}, tmp_path)


def test_command_adapter_runs_allowlisted_argv_in_task_workspace(tmp_path: Path, monkeypatch):
    executable = "printf"
    assert shutil.which(executable)
    monkeypatch.setenv("IRIS_COMMAND_ALLOWLIST", executable)
    result = execute_command({"executable": executable, "args": ["iris-ok\n"]}, tmp_path)
    assert result["returncode"] == 0
    assert result["stdout"].strip() == "iris-ok"
    assert result["workspace"] == tmp_path.name


def test_command_adapter_rejects_executable_paths(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_COMMAND_ALLOWLIST", "printf")
    with pytest.raises(CommandPolicyError, match="paths are not accepted"):
        execute_command({"executable": "/usr/bin/printf", "args": []}, tmp_path)


def test_command_adapter_rejects_shell_string_and_bad_arguments(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_COMMAND_ALLOWLIST", "printf")
    with pytest.raises(CommandPolicyError, match="args must be a list"):
        execute_command({"executable": "printf", "args": "-V"}, tmp_path)


def test_command_adapter_enforces_timeout_ceiling(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_COMMAND_ALLOWLIST", "printf")
    with pytest.raises(CommandPolicyError, match="between 0 and 30"):
        execute_command({"executable": "printf", "timeout_seconds": 31}, tmp_path)


def test_command_skill_uses_existing_controller_gate_and_lifecycle_evidence(tmp_path: Path, monkeypatch):
    from iris.backend.evidence import EvidenceStore
    from iris.core.controller import CoreController, PermissionDenied
    from iris.registry import Registry
    from iris.runtime.executor import Runtime
    from iris.runtime.workspace import WorkspaceManager
    from iris.tools.handlers import echo

    monkeypatch.setenv("IRIS_COMMAND_ALLOWLIST", "printf")
    root = Path(__file__).parent.parent
    registry = Registry(root / "iris" / "skills" / "definitions", root / "iris" / "tools" / "definitions")
    runtime = Runtime()
    runtime.register("echo", echo)
    runtime.register("command_exec", execute_command)
    evidence = EvidenceStore(tmp_path / "data")
    controller = CoreController(registry, runtime, WorkspaceManager(tmp_path / "workspaces"), evidence)

    with pytest.raises(PermissionDenied):
        controller.run_task("run_command", {"executable": "printf", "args": ["blocked"]}, [])

    result = controller.run_task(
        "run_command", {"executable": "printf", "args": ["controller-ok\\n"]}, ["execute_command"]
    )
    assert result["status"] == "succeeded"
    assert result["output"]["stdout"].strip() == "controller-ok"
    events = [row["event_type"] for row in evidence.list() if row.get("record_type") == "lifecycle_event"]
    assert "TASK_ACCEPTED" in events
    assert "PERMISSION_CHECK" in events
    assert "EXECUTION_STARTED" in events
    assert "EXECUTION_SUCCEEDED" in events
    assert "TASK_DELIVERED" in events
    assert "TASK_FAILED" in events  # denied attempt retained independently


def test_python_tool_uses_existing_controller_permission_and_evidence(tmp_path: Path, monkeypatch):
    from iris.backend.evidence import EvidenceStore
    from iris.core.controller import CoreController, PermissionDenied
    from iris.registry import Registry
    from iris.runtime.executor import Runtime
    from iris.runtime.workspace import WorkspaceManager
    from iris.tools.adapters import CallableToolAdapter
    from iris.tools.python_runtime import execute_python_tool
    from iris.tools.handlers import echo
    from iris.tools.command import execute_command

    monkeypatch.setenv("IRIS_PYTHON_MODULE_ALLOWLIST", "hello")
    root = Path(__file__).parent.parent
    registry = Registry(root / "iris" / "skills" / "definitions", root / "iris" / "tools" / "definitions")
    runtime = Runtime()
    runtime.register("echo", echo)
    runtime.register("command_exec", execute_command)
    runtime.register_adapter("python_exec", CallableToolAdapter(execute_python_tool, "isolated_python_process"))
    evidence = EvidenceStore(tmp_path / "data")
    controller = CoreController(registry, runtime, WorkspaceManager(tmp_path / "workspaces"), evidence)

    with pytest.raises(PermissionDenied):
        controller.run_task("run_python_tool", {"module_id": "hello", "input": {"message": "blocked"}}, [])

    result = controller.run_task(
        "run_python_tool", {"module_id": "hello", "input": {"message": "allowed"}}, ["execute_python"]
    )
    assert result["status"] == "succeeded"
    assert result["output"]["output"]["message"] == "allowed"
    rows = evidence.list()
    events = [row.get("event_type") for row in rows if row.get("record_type") == "lifecycle_event"]
    assert "PERMISSION_CHECK" in events
    assert "EXECUTION_SUCCEEDED" in events
    assert "TASK_FAILED" in events
