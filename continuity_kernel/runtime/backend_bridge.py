from __future__ import annotations

"""Loopback-only host adapter between the fixed Shell Runner and the existing IRIS/CK API.

The local backend runs from the checked-out repository. Its workspace and API token
live on CK_HOME, which is mounted from the persistent Vercel Drive. The API binds
only to 127.0.0.1; no public listener or production credential is used.
"""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

READ_ONLY_TOOLS = frozenset({
    "iris_ping",
    "iris_state",
    "iris_summaries",
    "iris_behavior_report",
    "iris_news_read",
    "resume_load",
    "resume_locate",
    "resume_reconstruct",
})
SCOPE_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
DEFAULT_BASE_URL = "http://127.0.0.1:8765"


def validate_scope_id(scope_id: str) -> str:
    if not isinstance(scope_id, str) or not SCOPE_PATTERN.fullmatch(scope_id) or ".." in scope_id:
        raise ValueError("INVALID_SCOPE_ID")
    return scope_id


def validate_tool_request(tool_name: str, arguments: dict[str, Any], scope_id: str) -> dict[str, Any]:
    if tool_name not in READ_ONLY_TOOLS:
        raise ValueError("BACKEND_TOOL_NOT_READ_ONLY")
    if not isinstance(arguments, dict):
        raise ValueError("BACKEND_ARGUMENTS_MUST_BE_OBJECT")
    validate_scope_id(scope_id)
    safe_arguments = dict(arguments)
    if "scope_id" in safe_arguments an¶»§q«^