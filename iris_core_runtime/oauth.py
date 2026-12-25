from __future__ import annotations
import base64, hashlib, html, hmac, json, os, secrets, time
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlencode, urlparse
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

_FALLBACK_KEY: bytes | None = None
REFRESH_TTL_SECONDS = 30 * 24 * 3600
ACCESS_TTL_SECONDS = 3600


def _fallback_signing_key() -> bytes:
    """Process-local key used when no secret is configured.

    A random per-process key keeps signed tokens unforgeable; the previous
    hardcoded default let anyone mint a valid bearer token.
    """
    global _FALLBACK_KEY
    if _FALLBACK_KEY is None:
        _FALLBACK_KEY = secrets.token_bytes(32)
    return _FALLBACK_KEY


class OAuthStore:
    def __init__(self) -> None:
        self.clients: Dict[str, Dict[str, Any]] = {}
        self.auth_codes: Dict[str, Dict[str, Any]] = {}
        self.tokens: Dict[str, Dict[str, Any]] = {}
        self.refresh_tokens: Dict[str, Dict[str, Any]] = {}
        self.used_refresh: Dict[str, float] = {}

    @staticmethod
    def _signing_key() -> bytes:
        secret = os.getenv("IRIS_OAUTH_SECRET") or os.getenv("IRIS_API_TOKEN")
        return secret.encode("utf-8") if secret else _fallback_signing_key()

    def _prune(self, now: float) -> None:
        for bucket in (self.auth_codes, self.tokens, self.refresh_tokens):
            for key in [k for k, v in bucket.items() if v.get("exp", 0) <= now]:
                bucket.pop(key, None)
        for key in [k for k, exp in self.used_refresh.items() if exp <= now]:
            self.used_refresh.pop(key, None)

    def _sign(self, body: str) -> str:
        return hmac.new(self._signing_key(), body.encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    def _pack(self, prefix: str, payload: Dict[str, Any]) -> str:
        body = base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).rstrip(b"=").decode("ascii")
        return f"{prefix}{body}.{self._sign(body)}"

    def _unpack(self, prefix: str, token: str) -> Optional[Dict[str, Any]]:
        if not isinstance(token, str) or not token.startswith(prefix):
            return None
        body, _, signature = token[len(prefix):].partition(".")
        if not body or not signature or not hmac.compare_digest(signature, self._sign(body)):
            return None
        try:
            padded = body + "=" * (-len(body) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        except Exception:
            return None
        return payload if isinstance(payload, dict) else None

    def encode_client(self, client_name: str, redirect_uris: list) -> str:
        """Self-describing client id so a restart cannot forget registrations.

        Render (and most small hosts) recycle the process and drop memory; a
        stored client id made every connector fail with "Unknown client_id"
        after idle. The id now carries its own signed registration.
        """
        return self._pack("iris_client_", {"c": client_name, "r": list(redirect_uris)})

    def decode_client(self, client_id: str) -> Optional[Dict[str, Any]]:
        payload = self._unpack("iris_client_", client_id)
        if not payload:
            return None
        redirect_uris = payload.get("r")
        if not isinstance(redirect_uris, list) or not redirect_uris:
            return None
        if not all(isinstance(uri, str) and uri for uri in redirect_uris):
            return None
        name = payload.get("c") if isinstance(payload.get("c"), str) else "MCP Client"
        return {
            "client_id": client_id,
            "client_name": name,
            "redirect_uris": redirect_uris,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        }

    def issue_token(self, client_id: str, scope: str) -> Dict[str, Any]:
        now = time.time()
        access_token = self._pack(
            "iris_mcp_",
            {"exp": int(now + ACCESS_TTL_SECONDS), "j": secrets.token_urlsafe(9), "cid": client_id, "s": scope},
        )
        refresh_token = self._pack(
            "iris_ref_",
            {"cid": client_id, "s": scope, "exp": int(now + REFRESH_TTL_SECONDS), "j": secrets.token_urlsafe(9)},
        )
        self.tokens[access_token] = {"client_id": client_id, "scope": scope, "exp": now + ACCESS_TTL_SECONDS}
        self.refresh_tokens[refresh_token] = {"client_id": client_id, "scope": scope, "exp": now + REFRESH_TTL_SECONDS}
        self._prune(now)
        return {"access_token": access_token, "token_type": "Bearer", "expires_in": ACCESS_TTL_SECONDS, "refresh_token": refresh_token, "scope": scope}

    def consume_refresh(self, refresh_token: str, client_id: Optional[str]) -> Optional[Dict[str, Any]]:
        """Single-use refresh tokens: a replay after rotation fails closed.

        The token is also self-describing, so a process restart (common on free
        hosting tiers) does not invalidate a connector that is still authorised.
        Replay protection stays best effort per process: the consumed-token set
        lives in memory and is rebuilt empty after a restart.
        """
        now = time.time()
        record = self.refresh_tokens.pop(refresh_token, None)
        if record and (record.get("exp", 0) <= now or (client_id and record.get("client_id") != client_id)):
            record = None
        if record:
            self.used_refresh[refresh_token] = record.get("exp", now + REFRESH_TTL_SECONDS)
            return record
        payload = self._unpack("iris_ref_", refresh_token)
        if not payload:
            return None
        expires_at = payload.get("exp")
        issued_to = payload.get("cid")
        if not isinstance(expires_at, (int, float)) or expires_at <= now:
            return None
        if not isinstance(issued_to, str) or not issued_to:
            return None
        if client_id and issued_to != client_id:
            return None
        if refresh_token in self.used_refresh:
            return None
        scope = payload.get("s") if isinstance(payload.get("s"), str) else "iris:mcp"
        self.used_refresh[refresh_token] = float(expires_at)
        self._prune(now)
        return {"client_id": issued_to, "scope": scope, "exp": float(expires_at)}

    def verify_bearer(self, authorization: Optional[str]) -> bool:
        scheme, _, supplied = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not supplied:
            return False
        api_token = os.getenv("IRIS_API_TOKEN")
        if api_token and hmac.compare_digest(supplied, api_token):
            return True
        rec = self.tokens.get(supplied)
        if rec and rec["exp"] > time.time():
            return True
        if supplied.startswith("iris_mcp_") and "." in supplied:
            payload = self._unpack("iris_mcp_", supplied)
            if not payload:
                return False
            exp = payload.get("exp")
            return isinstance(exp, (int, float)) and exp > time.time()
        return False


    def verify_event_operator(self, authorization: Optional[str]) -> bool:
        """New event actions are opt-in for operator token or explicitly approved OAuth clients.
        Legacy signed tokens lacking a client identity cannot authorize this role.
        """
        if not self.verify_bearer(authorization):
            return False
        supplied = (authorization or "").partition(" ")[2]
        operator = os.getenv("IRIS_API_TOKEN", "")
        if operator and hmac.compare_digest(supplied, operator):
            return os.getenv("IRIS_EVENT_STATIC_OPERATOR_ENABLED", "").lower() == "true"
        allowed = {x.strip() for x in os.getenv("IRIS_EVENT_OAUTH_CLIENT_IDS", "").split(",") if x.strip()}
        rec = self.tokens.get(supplied) or self._unpack("iris_mcp_", supplied) or {}
        return (rec.get("client_id") or rec.get("cid")) in allowed and (rec.get("scope") or rec.get("s")) == "iris:mcp"

def _base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")

def _verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    try:
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    except UnicodeEncodeError:
        return False
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(encoded, code_challenge)


def _consent_secret() -> str:
    """Optional operator passphrase that gates the consent screen.

    Unset by default so an operator can never lock themselves out of their own
    runtime; when set, approving a client requires the passphrase.
    """
    return os.getenv("IRIS_CONSENT_SECRET", "")


def _require_consent() -> bool:
    """Opt-in strict mode: refuse to run an operator-gated consent screen without a secret.

    Default False preserves existing deployments (no lockout). Set
    IRIS_REQUIRE_CONSENT=1 together with IRIS_CONSENT_SECRET to fail closed at
    startup if the passphrase is missing, and to surface consent_gated in /ready.
    """
    return os.getenv("IRIS_REQUIRE_CONSENT", "").strip().lower() in {"1", "true", "yes", "on"}


def _registered_client(store: OAuthStore, client_id: str, redirect_uri: str) -> Dict[str, Any]:
    """Fail closed unless the client is registered and owns this exact redirect URI."""
    record = store.clients.get(client_id) or store.decode_client(client_id)
    if not record:
        raise HTTPException(status_code=400, detail="Unknown client_id")
    store.clients.setdefault(client_id, record)
    if redirect_uri not in record.get("redirect_uris", []):
        raise HTTPException(status_code=400, detail="redirect_uri is not registered for this client")
    return record


def _valid_redirect_uri(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlparse(value)
    return parsed.scheme in {"https", "http"} and bool(parsed.netloc) and not parsed.fragment

def create_oauth_router(store: OAuthStore) -> APIRouter:
    router = APIRouter()

    @router.get("/.well-known/oauth-protected-resource")
    @router.get("/.well-known/oauth-protected-resource/mcp")
    async def protected_resource_metadata(request: Request) -> Dict[str, Any]:
        base = _base_url(request)
        return {"resource": f"{base}/mcp", "authorization_servers": [base], "scopes_supported": ["iris:mcp"], "bearer_methods_supported": ["header"]}

    @router.get("/.well-known/oauth-authorization-server")
    @router.get("/.well-known/openid-configuration")
    async def auth_server_metadata(request: Request) -> Dict[str, Any]:
        base = _base_url(request)
        return {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
            "scopes_supported": ["iris:mcp"],
        }

    @router.post("/oauth/register", status_code=201)
    async def register_client(payload: Dict[str, Any]) -> Dict[str, Any]:
        redirect_uris = payload.get("redirect_uris") or []
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise HTTPException(status_code=400, detail="redirect_uris is required")
        if len(redirect_uris) > 10 or not all(_valid_redirect_uri(uri) for uri in redirect_uris):
            raise HTTPException(status_code=400, detail="redirect_uris must be absolute http(s) URIs")
        client_name = payload.get("client_name") if isinstance(payload.get("client_name"), str) else "MCP Client"
        cid = store.encode_client(client_name, redirect_uris)
        rec = {"client_id": cid, "client_name": client_name, "redirect_uris": redirect_uris, "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}
        store.clients[cid] = rec
        return rec

    @router.get("/oauth/authorize", response_class=HTMLResponse)
    async def authorize_page(client_id: str, redirect_uri: str, response_type: str = "code", state: str = "", code_challenge: str = "", code_challenge_method: str = "S256", scope: str = "iris:mcp") -> HTMLResponse:
        if response_type != "code" or code_challenge_method != "S256" or not code_challenge:
            raise HTTPException(status_code=400, detail="PKCE S256 code_challenge is required")
        _registered_client(store, client_id, redirect_uri)
        gate = ""
        if _consent_secret():
            gate = (
                '<label style="display:block;margin:18px 0 6px;font-size:13px">Operator passphrase</label>'
                '<input type="password" name="consent" required autocomplete="current-password" '
                'style="width:100%;padding:12px;border-radius:9px;border:1px solid #2a3a56;background:#0a1323;color:#fff">'
            )
        return HTMLResponse(f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Authorize IRIS MCP</title></head><body style="font-family:-apple-system,sans-serif;background:#111;color:#fff;padding:24px;max-width:440px;margin:40px auto"><h2>IRIS Core Runtime MCP</h2><p>Client: <code>{html.escape(client_id)}</code></p><form method="post" action="/oauth/authorize"><input type="hidden" name="client_id" value="{html.escape(client_id)}"><input type="hidden" name="redirect_uri" value="{html.escape(redirect_uri)}"><input type="hidden" name="state" value="{html.escape(state)}"><input type="hidden" name="code_challenge" value="{html.escape(code_challenge)}"><input type="hidden" name="scope" value="{html.escape(scope)}">{gate}<button type="submit" style="width:100%;padding:14px;font-size:16px;border-radius:10px;border:0;background:#10a37f;color:#fff;font-weight:600">Approve Access</button></form></body></html>')

    @router.post("/oauth/authorize")
    async def authorize_submit(request: Request) -> RedirectResponse:
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8"), keep_blank_values=True).items()}
        client_id, redirect_uri, state, code_challenge, scope = form.get("client_id", ""), form.get("redirect_uri", ""), form.get("state", ""), form.get("code_challenge", ""), form.get("scope", "iris:mcp")
        if not client_id or not redirect_uri or not code_challenge:
            raise HTTPException(status_code=400, detail="Missing required fields")
        _registered_client(store, client_id, redirect_uri)
        secret = _consent_secret()
        if secret and not hmac.compare_digest(form.get("consent", ""), secret):
            raise HTTPException(status_code=401, detail="Operator passphrase required")
        code = secrets.token_urlsafe(24)
        store.auth_codes[code] = {"client_id": client_id, "redirect_uri": redirect_uri, "code_challenge": code_challenge, "scope": scope, "exp": time.time() + 300}
        qs = urlencode({"code": code, **({"state": state} if state else {})})
        return RedirectResponse(url=f"{redirect_uri}{'&' if '?' in redirect_uri else '?'}{qs}", status_code=302)

    @router.post("/oauth/token")
    async def token_exchange(request: Request) -> Dict[str, Any]:
        ctype = (request.headers.get("content-type") or "").lower()
        raw = (await request.body()).decode("utf-8")
        form = json.loads(raw or "{}") if "application/json" in ctype else {k: v[0] for k, v in parse_qs(raw, keep_blank_values=True).items()}
        gt = form.get("grant_type", "")
        if gt == "refresh_token":
            issued = store.consume_refresh(str(form.get("refresh_token", "")), form.get("client_id"))
            if not issued:
                raise HTTPException(status_code=400, detail="Invalid refresh_token")
            return store.issue_token(issued["client_id"], issued["scope"])
        if gt != "authorization_code":
            raise HTTPException(status_code=400, detail="Unsupported grant_type")
        code = form.get("code", "")
        rec = store.auth_codes.get(code)
        if (
            not rec
            or rec["exp"] < time.time()
            or rec["redirect_uri"] != form.get("redirect_uri", "")
            or not _verify_pkce_s256(form.get("code_verifier", ""), rec["code_challenge"])
        ):
            raise HTTPException(status_code=400, detail="Invalid code or PKCE verifier")
        store.auth_codes.pop(code, None)
        return store.issue_token(rec["client_id"], rec["scope"])

    return router
