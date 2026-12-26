from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app


def test_continuity_kernel_is_mounted_without_replacing_iris(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    headers = {"Authorization": "Bearer test-secret"}

    assert client.get("/health").status_code == 200
    iris_tools = client.get("/tools")
    assert iris_tools.status_code == 200
    iris_names = {item["name"] for item in iris_tools.json()["tools"]}
    assert "iris_ping" in iris_names
    assert "ck_run" not in iris_names

    ck_health = client.get("/continuity/health", headers=headers)
    assert ck_health.status_code == 200
    assert ck_health.json()["service"] == "continuity-kernel"
    assert ck_health.json()["host"] == "iris-core-runtime"


def test_continuity_mcp_catalog_is_separate_and_authenticated(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    client = TestClient(create_app(tmp_path))
    assert client.get("/continuity/tools").status_code == 401
    response = client.get("/continuity/tools", headers={"Authorization": "Bearer test-secret"})
    assert response.status_code == 200
    names = {item["name"] for item in response.json()["tools"]}
    assert names == {"ck_status", "ck_run", "ck_checkpoints"}


def test_ck_run_blocks_mutation_withou¶»§q«^