import pytest


def test_backend_bridge_is_read_only_and_scope_bound():
    from continuity_kernel.runtime.backend_bridge import READ_ONLY_TOOLS, build_ck_run_arguments, validate_tool_request

    assert "iris_ping" in READ_ONLY_TOOLS
    assert "iris_state" in READ_ONLY_TOOLS
    assert "iris_dispatch" not in READ_ONLY_TOOLS
    assert "iris_summary_save" not in READ_ONLY_TOOLS

    with pytest.raises(ValueError, match="NOT_READ_ONLY"):
        validate_tool_request("iris_dispatch", {}, "default")
    with pytest.raises(ValueError, match="CROSS_SCOPE"):
        validate_tool_request("iris_state", {"scope_id": "other"}, "default")
    with pytest.raises(ValueError, match="INVALID_SCOPE"):
        validate_tool_request("iris_state", {"scope_id": "../other"}, "../other")

    payload = build_ck_run_arguments("iris_ping", {}, "default")
    assert payload["tool_name"] == "iris_ping"
    assert payload["scope_id"] == "default"
    assert payload["authorized"] is False


def test_backend_bridge_operations_are_in_shell_allowlist():
    from continuity_kernel.agent_events import SHELL_COMMANDS

    expected = {"backend-start", "backend-status", "backend-checkpoints", "backend-ping", "backend-read-state", "backend-live"}
    assert expected <= SHELL_COMMANDS


def test_backend_runtime_token_is_private_persistent_and_fail_closed(monkeypatch, tmp_path):
    from continuity_kernel.runtime import backend_bridge

    monkeypatch.setenv("CK_HOME", str(tmp_path))
    first = backend_bridge._load_or_create_runtime_env()
    second = backend_bridge._load_or_create_runtime_env()
    env_path = tmp_path / "backend" / "runtime.env"

    assert first["IRIS_API_TOKEN"]
    assert first["IRIS_API_TOKEN"] == second["IRIS_API_TOKEN"]
    assert first["IRIS_STORAGE_BACKEND"] == "file"
    assert first["CK_MUTATIONS_ENABLED"] == "false"
    assert env_path.stat().st_mode & 0o777 == 0o600


def test_backend_bridge_refuses_non_loopback_api_targets(monkeypatch):
    from continuity_kernel.runtime.backend_bridge import _base_url

    monkeypatch.setenv("CK_BACKEND_LOCAL_URL", "https://example.com")
    with pytest.raises(RuntimeError, match="LOOPBACK"):
        _base_url()
