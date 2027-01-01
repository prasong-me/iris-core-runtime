from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

COOKIE_NAME = "iris_session"
SESSION_TTL_SECONDS = 8 * 60 * 60


class AuthNotConfigured(RuntimeError):
    pass


def _settings() -> tuple[str, bytes]:
    password = os.getenv("IRIS_AUTH_PASSWORD", "")
    secret = os.getenv("IRIS_AUTH_SECRET", "")
    if len(password) < 12 or len(secret) < 32:
        raise AuthNotConfigured(
            "Set IRIS_AUTH_PASSWORD (at least 12 characters) and IRIS_AUTH_SECRET (at least 32 characters)."
        )
    return password, secret.encode("utf-8")


def configured() -> bool:
    try:
        _settings()
        return True
    except AuthNotConfigured:
        return False


def verify_password(candidate: str) -> bool:
    expected, _ = _settings()
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def configured_permissions() -> list[str]:
    raw = os.getenv("IRIS_ADMIN_PERMISSIONS", "")
    return sorted({item.strip() for item in raw.split(",") if item.strip()})


def issue_session(now: int | None = None) -> str:
    _, secret = _settings()
    issued = int(time.time() if now is None else now)
    payload = base64.urlsafe_b64encode(
        json.dumps({"sub": "admin", "iat": issued, "exp": issued + SESSION_TTL_SECONDS,
                   "permissions": configured_permissions()},
                  separators=(",", ":")).encode("utf-8")
    ).rstrip(b"=")
    signature = hmac.new(secret, payload, hashlib.sha256).digest()
    return payload.decode("ascii") + "." + base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")


def verify_session(token: str | None, now: int | None = None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        _, secret = _settings()
        payload_text, signature_text = token.split(".", 1)
        expected = hmac.new(secret, payload_text.encode("ascii"), hashlib.sha256).digest()
        supplied = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        if not hmac.compare_digest(expected, supplied):
            return None
        payload = base64.urlsafe_b64decode(payload_text + "=" * (-len(payload_text) % 4))
        data = json.loads(payload)
        current = int(time.time() if now is None else now)
        if data.get("sub") != "admin" or not isinstance(data.get("exp"), int) or data["exp"] <= current:
            return None
        if not isinstance(data.get("iat"), int) or data["iat"] > current + 60:
            return None
        if not isinstance(data.get("permissions", []), list) or not all(isinstance(x, str) for x in data.get("permissions", [])):
            return None
        return data
    except (AuthNotConfigured, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
