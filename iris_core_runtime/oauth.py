from __future__ import annotations
import base64, hashlib, html, hmac, json, os, secrets, time
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlencode
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

class OAuthStore:
    def __init__(self) -> None:
        self.clients: Dict[str, Dict[str, Any]] = {}
        self.auth_codes: Dict[str, Dict[str, Any]] = {}
        self.tokens: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def _signing_key() -> bytes:
        return (os.getenv("IRIS_API_TOKEN") or os.getenv("IRIS_OAUTH_SECRET") or "iris-ephemeral-oauth-key").encode("utf-8")

    def issue_token(self, client_id: str, scope: str) -> Dict[str, Any]:
        raw_token = secrets.token_urlsafe(32)
        sig = hmac.new(self._signing_key(), raw_token.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
        access_token = f"iris_mcp_{raw_token}.{sig}"
        refresh_token = f"iris_ref_{secrets.token_urlsafe(24)}"
        self.tokens[access_token] = {"client_id": client_id, "scope": scope, "exp": time.time() + 3600}
        return {"access_token": access_token, "token_type": "Bearer", "expires_in": 3600, "refresh_token": refresh_token, "scope": scope}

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
            body, _, sig = supplied.partition(".")
            raw_token = body[len("iris_mcp_"):]
            expected = hmac.new(self._signing_key(), raw_token.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
            return hmac.compare_digest(sig, expected)
        return False

def _base_url(request: Request) -> str:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}".rstrip("/")

def _verify_pkce_s256(code_verifier: str, code_challenge: str) -> bool:
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    encoded = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(encoded, code_challenge)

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
        cid = f"iris_client_{secrets.token_hex(8)}"
        rec = {"client_id": cid, "client_name": payload.get("client_name", "ChatGPT MCP Client"), "redirect_uris": redirect_uris, "token_endpoint_auth_method": "none", "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]}
        store.clients[cid] = rec
        return rec

    @router.get("/oauth/authorize", response_class=HTMLResponse)
    async def authorize_page(client_id: str, redirect_uri: str, response_type: str = "code", state: str = "", code_challenge: str = "", code_challenge_method: str = "S256", scope: str = "iris:mcp") -> HTMLResponse:
        if response_type != "code" or code_challenge_method != "S256" or not code_challenge:
            raise HTTPException(status_code=400, detail="PKCE S256 code_challenge is required")
        return HTMLResponse(f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Authorize IRIS MCP</title></head><body style="font-family:-apple-system,sans-serif;background:#111;color:#fff;padding:24px;max-width:440px;margin:40px auto"><h2>IRIS Core Runtime MCP</h2><p>Client: <code>{html.escape(client_id)}</code></p><form method="post" action="/oauth/authorize"><input type="hidden" name="client_id" value="{html.escape(client_id)}"><input type="hidden" name="redirect_uri" value="{html.escape(redirect_uri)}"><input type="hidden" name="state" value="{html.escape(state)}"><input type="hidden" name="code_challenge" value="{html.escape(code_challenge)}"><input type="hidden" name="scope" value="{html.escape(scope)}"><button type="submit" style="width:100%;padding:14px;font-size:16px;border-radius:10px;border:0;background:#10a37f;color:#fff;font-weight:600">Approve Access</button></form></body></html>')

    @router.post("/oauth/authorize")
    async def authorize_submit(request: Request) -> RedirectResponse:
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8"), keep_blank_values=True).items()}
        client_id, redirect_uri, state, code_challenge, scope = form.get("client_id", ""), form.get("redirect_uri", ""), form.get("state", ""), form.get("code_challenge", ""), form.get("scope", "iris:mcp")
        if not client_id or not redirect_uri or not code_challenge:
            raise HTTPException(status_code=400, detail="Missing required fields")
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
        if gt == "refresh_token" and str(form.get("refresh_token", "")).startswith("iris_ref_"):
            return store.issue_token(form.get("client_id") or "refreshed", "iris:mcp")
        if gt != "authorization_code":
            raise HTTPException(status_code=400, detail="Unsupported grant_type")
        rec = store.auth_codes.pop(form.get("code", ""), None)
        if not rec or rec["exp"] < time.time() or rec["redirect_uri"] != form.get("redirect_uri", "") or not _verify_pkce_s256(form.get("code_verifier", ""), rec["code_challenge"]):
            raise HTTPException(status_code=400, detail="Invalid code or PKCE verifier")
        return store.issue_token(rec["client_id"], rec["scope"])

    return router
