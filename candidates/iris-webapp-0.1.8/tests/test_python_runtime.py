from pathlib import Path
import pytest
from iris.tools.python_runtime import execute_python_tool, PythonRuntimePolicyError


def test_python_runtime_requires_allowlisted_trusted_module(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_PYTHON_MODULE_ALLOWLIST", "")
    with pytest.raises(PythonRuntimePolicyError, match="not in IRIS_PYTHON_MODULE_ALLOWLIST"):
        execute_python_tool({"module_id": "hello", "input": {"message": "hi"}}, tmp_path)


def test_python_runtime_executes_only_trusted_module_in_subprocess(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_PYTHON_MODULE_ALLOWLIST", "hello")
    result = execute_python_tool({"module_id": "hello", "input": {"message": "IRIS"}}, tmp_path)
    assert result["returncode"] == 0
    assert result["output"] == {"module": "hello", "message": "IRIS"}
    assert result["execution_mode"] == "allowlisted_subprocess_not_os_sandbox"


def test_python_runtime_rejects_caller_selected_paths(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_PYTHON_MODULE_ALLOWLIST", "../hello")
    with pytest.raises(PythonRuntimePolicyError, match="valid registered module"):
        execute_python_tool({"module_id": "../hello", "input": {}}, tmp_path)


def test_python_runtime_rejects_oversized_input(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("IRIS_PYTHON_MODULE_ALLOWLIST", "hello")
    with pytest.raises(PythonRuntimePolicyError, match="exceeds"):
        execute_python_tool({"module_id": "hello", "input": {"data": "x" * 70000}}, tmp_path)
