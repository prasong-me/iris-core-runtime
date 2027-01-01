from fastapi.testclient import TestClient
from iris_core_runtime import api


def test_mobile_runtime_existing_contract(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "fixture-only")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    monkeypatch.setenv("IRIS_OPENAI_MODEL", "primary")
    monkeypatch.setenv("IRIS_OPENAI_MODELS", "second,primary")
    monkeypatch.delenv("IRIS_CORS_ORIGINS", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = TestClient(api.create_app(workspace=tmp_path))
    headers = {
        "Origin": "https://iris-recovery-desk-29.workspace-890365.chatgpt.site",
        "Access-Control-Request-Headers": "authorization,content-type",
        "Access-Control-Request-Method": "POST",
    }
    assert client.options("/ai/run", headers=headers).headers["access-control-allow-origin"] == headers["Origin"]
    assert client.options("/ai/run", headers={**headers, "Origin": "https://unrelated.invalid"}).status_code == 400
    assert client.get("/ready").status_code == 401
    client.headers["Authorization"] = "Bearer fixture-only"
    ready = client.get("/ready").json()
    assert ready["agent_models"] == ["primary", "second"]
    assert ready["agent_key_configured"] is False
    monkeypatch.setenv("IRIS_OPENAI_TOOL_GRANTS", '["iris_ping"]')
    body = {"evidence_id": "test-request", "input": "test"}
    assert client.post("/ai/run", json={**body, "model": "unknown"}).status_code == 422
    assert client.post("/ai/run", json={**body, "model": "second"}).status_code == 503

    async def capture(**kwargs):
        return {"selected": kwargs.get("requested_model"), "grants": kwargs["granted_tool_names"]}

    monkeypatch.setattr(api, "execute_openai_agent", capture)
    assert client.post("/ai/run", json={**body, "model": "second"}).json() == {"selected": "second", "grants": ["iris_ping"]}
    assert client.post("/ai/run", json=body).json()["selected"] is None
    assert client.get("/state/default").json()["entries"] == []
