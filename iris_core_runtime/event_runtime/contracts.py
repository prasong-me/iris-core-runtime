"""Shared event, request and receipt contracts. No model owns execution state."""
from __future__ import annotations
import hashlib
import json
import re
from typing import Any
from ..errors import RuntimeGuardError

IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}\Z")
SENSITIVE = {"authorization", "access_token", "api_token", "api_key", "password", "secret", "private_key", "refresh_token"}


def identity(value: Any, field: str) -> str:
    if not isinstance(value, str) or not IDENTITY.fullmatch(value) or ".." in value:
        raise RuntimeGuardError(f"EVENT_ID_INVALID:{field}")
    return value


def encode(value: Any) -> str:
    try:
        out = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise RuntimeGuardError("EVENT_PAYLOAD_INVALID") from exc
    if len(out.encode()) > 262144:
        raise RuntimeGuardError("EVENT_PAYLOAD_TOO_LARGE")
    return out


def sha(value: Any) -> str:
    return hashlib.sha256(encode(value).encode()).hexdigest()


def payload(value: Any) -> dict:
    if not isinstance(value, dict):
        raise RuntimeGuardError("EVENT_PAYLOAD_MUST_BE_OBJECT")
    def walk(obj):
        if isinstance(obj, dict):
            for key, val in obj.items():
                if not isinstance(key, str) or key.lower() in SENSITIVE:
                    raise RuntimeGuardError("EVENT_SECRET_FIELD_DENIED")
                walk(val)
        elif isinstance(obj, list):
            for val in obj:
                walk(val)
    walk(value)
    encode(value)
    return value
