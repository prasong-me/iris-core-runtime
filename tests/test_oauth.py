import base64
import hashlib
import hmac

from fastapi.testclient import TestClient

from iris_core_runtime.api import create_app


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _register(client, redirect_uri: str = "https://client.example/callback") -> str:
    response = client.post(
        "/oauth/register",
        json={"client_name": "Test MCP Client", "redirect_uris": [redirect_uri]},
    )
    assert response.status_code == 201, response.text
    return response.json()["client_id"]


def _authorization_code(client, client_id: str, redirect_uri: str, verifier: str) -> str:
    response = client.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": _challenge(verifier),
            "scope": "iris:mcp",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    location = response.headers["location"]
    assert location.startswith(redirect_uri)
    return location.split("code=", 1)[1].split("&", 1)[0]


def test_refresh_token_must_have_been_issued(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": "iris_ref_made-up-value"},
    )
    assert response.status_code == 400
    assert "access_token" not in response.json()


def test_refresh_token_rotates_and_cannot_be_replayed(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    redirect_uri = "https://client.example/callback"
    client_id = _register(client, redirect_uri)
    verifier = "verifier-0123456789-abcdefghijklmnopqrstuvwxyz"
    code = _authorization_code(client, client_id, redirect_uri, verifier)
    first = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert first.status_code == 200, first.text
    refresh_token = first.json()["refresh_token"]

    rotated = client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id},
    )
    assert rotated.status_code == 200, rotated.text
    assert rotated.json()["refresh_token"] != refresh_token

    replay = client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id},
    )
    assert replay.status_code == 400


def test_authorize_rejects_unknown_client(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.get(
        "/oauth/authorize",
        params={
            "client_id": "iris_client_unknown",
            "redirect_uri": "https://client.example/callback",
            "code_challenge": _challenge("x" * 43),
            "response_type": "code",
        },
    )
    assert response.status_code == 400


def test_authorize_rejects_unregistered_redirect_uri(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    client_id = _register(client, "https://client.example/callback")
    response = client.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": "https://attacker.example/steal",
            "code_challenge": _challenge("x" * 43),
        },
        follow_redirects=False,
    )
    assert response.status_code == 400


def test_registration_rejects_non_https_redirect_uri(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    response = client.post("/oauth/register", json={"redirect_uris": ["javascript:alert(1)"]})
    assert response.status_code == 400


def test_bearer_signed_with_public_default_key_is_rejected(monkeypatch, tmp_path):
    monkeypatch.delenv("IRIS_API_TOKEN", raising=False)
    monkeypatch.delenv("IRIS_OAUTH_SECRET", raising=False)
    client = TestClient(create_app(tmp_path))
    raw = "forged-token-body"
    signature = hmac.new(b"iris-ephemeral-oauth-key", raw.encode(), hashlib.sha256).hexdigest()[:16]
    response = client.get("/mcp", headers={"Authorization": f"Bearer iris_mcp_{raw}.{signature}"})
    assert response.status_code == 401


def _cold_start(store) -> None:
    """Drop everything a process restart would drop, keeping only the secrets."""
    store.clients.clear()
    store.auth_codes.clear()
    store.tokens.clear()
    store.refresh_tokens.clear()
    store.used_refresh.clear()


def test_connector_survives_restart_without_reregistering(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    app = create_app(tmp_path)
    client = TestClient(app)
    redirect_uri = "https://claude.example/api/mcp/auth_callback"
    client_id = _register(client, redirect_uri)

    _cold_start(app.state.oauth_store)

    verifier = "verifier-0123456789-abcdefghijklmnopqrstuvwxyz"
    code = _authorization_code(client, client_id, redirect_uri, verifier)
    token = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert token.status_code == 200, token.text


def test_refresh_token_survives_restart(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    app = create_app(tmp_path)
    client = TestClient(app)
    redirect_uri = "https://client.example/callback"
    client_id = _register(client, redirect_uri)
    verifier = "verifier-0123456789-abcdefghijklmnopqrstuvwxyz"
    code = _authorization_code(client, client_id, redirect_uri, verifier)
    first = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert first.status_code == 200, first.text
    refresh_token = first.json()["refresh_token"]

    _cold_start(app.state.oauth_store)

    refreshed = client.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": refresh_token, "client_id": client_id},
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["access_token"].startswith("iris_mcp_")


def test_tampered_client_id_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    client = TestClient(create_app(tmp_path))
    client_id = _register(client, "https://client.example/callback")
    tampered = client_id[:-1] + ("A" if client_id[-1] != "A" else "B")
    response = client.post(
        "/oauth/authorize",
        data={
            "client_id": tampered,
            "redirect_uri": "https://client.example/callback",
            "code_challenge": _challenge("verifier-0123456789-abcdefghijklmnopqrstuvwxyz"),
            "scope": "iris:mcp",
        },
        follow_redirects=False,
    )
    assert response.status_code == 400


def _authorize(client, client_id, redirect_uri, verifier, consent=None):
    data = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "code_challenge": _challenge(verifier),
        "scope": "iris:mcp",
    }
    if consent is not None:
        data["consent"] = consent
    return client.post("/oauth/authorize", data=data, follow_redirects=False)


def test_consent_passphrase_gates_approval(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_CONSENT_SECRET", "operator-only-passphrase")
    client = TestClient(create_app(tmp_path))
    redirect_uri = "https://client.example/callback"
    client_id = _register(client, redirect_uri)
    verifier = "verifier-0123456789-abcdefghijklmnopqrstuvwxyz"

    page = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": _challenge(verifier),
            "code_challenge_method": "S256",
            "scope": "iris:mcp",
        },
    )
    assert page.status_code == 200
    assert 'name="consent"' in page.text

    assert _authorize(client, client_id, redirect_uri, verifier).status_code == 401
    assert _authorize(client, client_id, redirect_uri, verifier, consent="wrong").status_code == 401
    assert _authorize(client, client_id, redirect_uri, verifier, consent="operator-only-passphrase").status_code == 302


def test_consent_page_stays_simple_without_passphrase_configured(monkeypatch, tmp_path):
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.delenv("IRIS_CONSENT_SECRET", raising=False)
    client = TestClient(create_app(tmp_path))
    redirect_uri = "https://client.example/callback"
    client_id = _register(client, redirect_uri)
    page = client.get(
        "/oauth/authorize",
        params={
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "code_challenge": _challenge("verifier-0123456789-abcdefghijklmnopqrstuvwxyz"),
            "code_challenge_method": "S256",
            "scope": "iris:mcp",
        },
    )
    assert page.status_code == 200
    assert 'name="consent"' not in page.text


def test_expired_self_describing_access_token_is_rejected(monkeypatch, tmp_path):
    """S-2: a signed access token must expire even after cold start."""
    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    app = create_app(tmp_path)
    client = TestClient(app)
    store = app.state.oauth_store
    expired = store._pack("iris_mcp_", {"exp": int(__import__("time").time()) - 60, "j": "stale"})
    response = client.get("/mcp", headers={"Authorization": f"Bearer {expired}"})
    assert response.status_code == 401


def test_require_consent_fails_closed_without_secret(monkeypatch, tmp_path):
    """S-4: strict mode must not run an operator-gated consent screen with no secret."""
    from iris_core_runtime.errors import RuntimeGuardError

    monkeypatch.setenv("IRIS_API_TOKEN", "test-secret")
    monkeypatch.setenv("IRIS_REQUIRE_CONSENT", "1")
    monkeypatch.delenv("IRIS_CONSENT_SECRET", raising=False)
    try:
        create_app(tmp_path)
    except RuntimeGuardError as exc:
        assert "CONSENT_SECRET_REQUIRED_WHEN_ENFORCED" in str(exc)
    else:
        raise AssertionError("create_app should fail closed when consent is required but unset")
