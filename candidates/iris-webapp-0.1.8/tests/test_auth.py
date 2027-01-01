from fastapi.testclient import TestClient
from iris.api import app


def test_operational_api_requires_login():
    client = TestClient(app)
    response = client.get("/v1/capabilities")
    assert response.status_code == 401


def test_login_session_and_logout():
    client = TestClient(app)
    denied = client.post("/auth/login", json={"password": "wrong-password"})
    assert denied.status_code == 401
    accepted = client.post("/auth/login", json={"password": "test-password-123"})
    assert accepted.status_code == 200
    assert accepted.json()["authenticated"] is True
    assert "httponly" in accepted.headers["set-cookie"].lower()
    assert client.get("/auth/session").json()["authenticated"] is True
    assert client.get("/v1/capabilities").status_code == 200
    client.post("/auth/logout")
    assert client.get("/v1/capabilities").status_code == 401


def test_auth_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("IRIS_AUTH_PASSWORD", raising=False)
    monkeypatch.delenv("IRIS_AUTH_SECRET", raising=False)
    client = TestClient(app)
    assert client.get("/v1/capabilities").status_code == 503
    assert client.post("/auth/login", json={"password": "anything"}).status_code == 503


def test_session_signature_and_expiry_are_checked(monkeypatch):
    from iris.auth import issue_session, verify_session
    token = issue_session(now=1000)
    assert verify_session(token, now=1001) is not None
    assert verify_session(token, now=1000 + 8 * 60 * 60) is None
    payload, signature = token.split(".", 1)
    tampered = payload[:-1] + ("A" if payload[-1] != "A" else "B") + "." + signature
    assert verify_session(tampered, now=1001) is None


def test_browser_cannot_self_grant_task_permissions(monkeypatch):
    monkeypatch.setenv("IRIS_ADMIN_PERMISSIONS", "")
    client = TestClient(app)
    client.post("/auth/login", json={"password": "test-password-123"})
    response = client.post("/v1/tasks", json={
        "skill_id": "hello", "input": {"message": "must be denied"},
        "requested_permissions": ["execute"],
    })
    assert response.status_code == 403


def test_awpic_api_requires_authenticated_session():
    client = TestClient(app)
    assert client.get('/v1/awpic/packages').status_code == 401
    client.post('/auth/login', json={'password': 'test-password-123'})
    assert client.get('/v1/awpic/packages').status_code == 200
