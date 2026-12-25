"""Resume continuity operations backed by the public canonical ledger and IRIS evidence storage."""

from __future__ import annotations

import base64
import json
import os
import hashlib
import threading
from collections import OrderedDict
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .errors import RuntimeGuardError
from .storage import get_ledger, storage_backend_name

REPOSITORY = "prasong-me/Portable-Memory-Ledger"
BRANCH = "main"
INDEX_PATH = "knowledge/memory-index-and-operating-context.md"
GITHUB_API = "https://api.github.com"


def _text(value: Any, key: str, *, maximum: int = 20000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise RuntimeGuardError(f"RESUME_ARGUMENT_INVALID:{key}")
    return value.strip()


def _scope(arguments: dict[str, Any], context: Any) -> tuple[str, Any]:
    scope_id = arguments.get("scope_id", "default")
    if not isinstance(scope_id, str) or not scope_id.strip():
        raise RuntimeGuardError("RESUME_ARGUMENT_INVALID:scope_id")
    return scope_id, context.resolve_scope(scope_id)


# Cache only immutable, pinned sources; every reuse requires an upstream 304.
_CACHE = OrderedDict()
_CACHE_LOCK = threading.Lock()
_COMMIT = re.compile(r"[0-9a-f]{40}\Z")

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _github_get(path: str, etag: str | None = None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Resume-Continuity-MCP/1.1", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.getenv("IRIS_RESUME_GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = "Bearer " + token
    if etag:
        headers["If-None-Match"] = etag
    request = urllib.request.Request(GITHUB_API + path, headers=headers, method="GET")
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=12) as response:
            return json.loads(response.read().decode("utf-8")), response.headers.get("ETag"), False
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and etag:
            return None, etag, True
        if exc.code in (403,429):
            rate = exc.code == 429 or exc.headers.get("X-RateLimit-Remaining") == "0" or bool(exc.headers.get("Retry-After"))
            raise RuntimeGuardError("RESUME_GITHUB_RATE_LIMIT" if rate else "RESUME_GITHUB_PERMISSION_403") from None
        raise RuntimeGuardError(f"RESUME_GITHUB_HTTP_{exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeGuardError(f"RESUME_GITHUB_UNAVAILABLE:{type(exc).__name__}") from None


def _source_commit():
    data, _, _ = _github_get(f"/repos/{REPOSITORY}/commits/{BRANCH}")
    value = data.get("sha") if isinstance(data,dict) else None
    if not isinstance(value,str) or not _COMMIT.fullmatch(value):
        raise RuntimeGuardError("RESUME_SOURCE_COMMIT_UNVERIFIED")
    return value


def _github_file(path: str, source_commit_sha: str) -> dict[str, Any]:
    if not isinstance(path, str) or not re.fullmatch(r"knowledge/[A-Za-z0-9._/-]+\.md", path) or ".." in path.split("/"):
        raise RuntimeGuardError("RESUME_PATH_NOT_ALLOWED")
    if not isinstance(source_commit_sha,str) or not _COMMIT.fullmatch(source_commit_sha):
        raise RuntimeGuardError("RESUME_SOURCE_COMMIT_UNVERIFIED")
    key=(source_commit_sha,path)
    with _CACHE_LOCK:
        cached=_CACHE.get(key)
    encoded_path = urllib.parse.quote(path, safe="/")
    data, etag, not_modified = _github_get(f"/repos/{REPOSITORY}/contents/{encoded_path}?ref={source_commit_sha}",cached[0] if cached else None)
    if not_modified:
        if not cached:
            raise RuntimeGuardError("RESUME_CACHE_REVALIDATION_FAILED")
        return dict(cached[1])
    if not isinstance(data,dict) or data.get("type") != "file" or data.get("encoding") != "base64":
        raise RuntimeGuardError(f"RESUME_SOURCE_NOT_TEXT:{path}")
    try:
        raw = base64.b64decode("".join(data["content"].split()),validate=True)
        decoded = raw.decode("utf-8")
        blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        if data.get("sha") != blob or data.get("size") != len(raw):
            raise ValueError("blob identity mismatch")
    except (ValueError,KeyError,TypeError,AttributeError):
        raise RuntimeGuardError(f"RESUME_SOURCE_DECODE_OR_IDENTITY_FAILED:{path}") from None
    result={"path":path,"content":decoded,"blob_sha":blob,"source_commit_sha":source_commit_sha,"html_url":data.get("html_url"),"size":len(raw)}
    if etag:
        with _CACHE_LOCK:
            _CACHE[key]=(etag,dict(result)); _CACHE.move_to_end(key)
            while len(_CACHE)>64: _CACHE.popitem(last=False)
    return result


def load(context: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("RESUME_ARGUMENTS_MUST_BE_OBJECT")
    source = _github_file(INDEX_PATH, _source_commit())
    return {
        "operation": "resume.load",
        "repository": REPOSITORY,
        "branch": BRANCH,
        "source": {k: v for k, v in source.items() if k != "content"},
        "memory_index": source["content"],
        "status": "loaded",
    }


def locate(context: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("RESUME_ARGUMENTS_MUST_BE_OBJECT")
    query = _text(arguments.get("query"), "query", maximum=500)
    source = _github_file(INDEX_PATH, _source_commit())
    lines = source["content"].splitlines()
    terms = [term.casefold() for term in re.findall(r"[^\s,;]+", query) if len(term) > 1]
    matches = []
    for index, line in enumerate(lines):
        folded = line.casefold()
        if terms and any(term in folded for term in terms):
            matches.append({
                "line": index + 1,
                "text": line.strip(),
                "context": "\n".join(lines[max(0, index - 1):min(len(lines), index + 2)]),
            })
    paths = sorted(set(re.findall(r"knowledge/[A-Za-z0-9._/-]+\.md", source["content"])))
    return {
        "operation": "resume.locate",
        "query": query,
        "index_source": {k: v for k, v in source.items() if k != "content"},
        "matches": matches[:50],
        "indexed_source_paths": paths,
        "match_count": len(matches),
    }


def reconstruct(context: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("RESUME_ARGUMENTS_MUST_BE_OBJECT")
    scope_id, workspace = _scope(arguments, context)
    paths = arguments.get("paths", [])
    if not isinstance(paths, list) or len(paths) > 8 or not all(isinstance(p, str) for p in paths):
        raise RuntimeGuardError("RESUME_ARGUMENT_INVALID:paths")
    sources_only = arguments.get("sources_only", False)
    pinned = arguments.get("source_commit_sha")
    if type(sources_only) is not bool or (pinned is not None and (not isinstance(pinned,str) or not _COMMIT.fullmatch(pinned))):
        raise RuntimeGuardError("RESUME_SOURCE_SELECTION_INVALID")
    if (pinned is not None and not sources_only) or (sources_only and (not pinned or not paths or len(paths)>2 or len(set(paths))!=len(paths))):
        raise RuntimeGuardError("RESUME_SOURCE_SELECTION_INVALID")
    commit = pinned or _source_commit()
    index = _github_file(INDEX_PATH, commit)
    if sources_only:
        indexed=set(re.findall(r"knowledge/[A-Za-z0-9._/-]+\.md",index["content"]))
        if not set(paths)<=indexed:
            raise RuntimeGuardError("RESUME_SOURCE_NOT_INDEXED")
        sources=[_github_file(path,commit) for path in paths]
        return {"operation":"resume.reconstruct","repository":REPOSITORY,"branch":BRANCH,"source_commit_sha":commit,
                "index_source":{k:v for k,v in index.items() if k!="content"},
                "sources":[{k:v for k,v in item.items() if k!="content"} | {"content":item["content"][:16000],"content_truncated":len(item["content"])>16000} for item in sources]}
    sources = []
    for path in paths:
        sources.append(_github_file(path, commit))
    ledger = get_ledger(workspace, scope_id)
    verification = ledger.verify()
    if verification.get("valid") is not True:
        raise RuntimeGuardError("RESUME_LEDGER_VERIFICATION_FAILED")
    entries = ledger.read_recent(30)
    return {
        "operation": "resume.reconstruct",
        "repository": REPOSITORY,
        "branch": BRANCH,
        "source_commit_sha": commit,
        "index_source": {k: v for k, v in index.items() if k != "content"},
        "index_excerpt": index["content"][:12000],
        "sources": [{k: v for k, v in item.items() if k != "content"} | {"content": item["content"][:16000]} for item in sources],
        "runtime_evidence": {
            "storage_backend": storage_backend_name(ledger),
            "verification": verification,
            "recent_entries": entries,
        },
        "evidence_labels": {
            "OBSERVED": "Values returned directly by GitHub or the runtime ledger in this call.",
            "DECLARED": "Statements in retrieved source documents.",
            "UNKNOWN": "Current live state not established by these reads.",
            "BLOCKED": "A requested source or dependency that could not be retrieved.",
        },
    }


def continue_work(context: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("RESUME_ARGUMENTS_MUST_BE_OBJECT")
    task = _text(arguments.get("task"), "task", maximum=4000)
    reconstructed = reconstruct(context, arguments)
    allow_dispatch = arguments.get("allow_dispatch", False)
    if not isinstance(allow_dispatch, bool):
        raise RuntimeGuardError("RESUME_ARGUMENT_INVALID:allow_dispatch")
    result: dict[str, Any] = {
        "operation": "resume.continue",
        "status": "context_reconstructed",
        "task": task,
        "reconstruction": reconstructed,
        "dispatch": "not_requested",
    }
    if allow_dispatch:
        from .controller import RuntimeController
        from .tools import dispatch_config

        scope_id, workspace = _scope(arguments, context)
        evidence_id = _text(arguments.get("evidence_id"), "evidence_id", maximum=160)
        controller = RuntimeController(workspace, dispatch_config())
        controller.ledger = get_ledger(workspace, scope_id)
        dispatched = controller.dispatch(
            evidence_id,
            {
                "task": task,
                "source": "resume.continue",
                "repository": REPOSITORY,
                "branch": BRANCH,
                "index_path": INDEX_PATH,
                "source_commit_sha": reconstructed["source_commit_sha"],
                "context_bundle": reconstructed,
            },
        )
        result["dispatch"] = {"status": "executed", "evidence_id": evidence_id, "result": dispatched}
    return result


def save(context: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("RESUME_ARGUMENTS_MUST_BE_OBJECT")
    scope_id, workspace = _scope(arguments, context)
    evidence_id = _text(arguments.get("evidence_id"), "evidence_id", maximum=160)
    title = _text(arguments.get("title"), "title", maximum=300)
    content = _text(arguments.get("content"), "content", maximum=20000)
    evidence_status = arguments.get("evidence_status", "DECLARED")
    if evidence_status not in {"OBSERVED", "DECLARED", "UNKNOWN", "BLOCKED"}:
        raise RuntimeGuardError("RESUME_ARGUMENT_INVALID:evidence_status")
    refs = arguments.get("artifact_refs", [])
    if not isinstance(refs, list) or len(refs) > 30 or not all(isinstance(ref, str) and len(ref) <= 1000 for ref in refs):
        raise RuntimeGuardError("RESUME_ARGUMENT_INVALID:artifact_refs")
    ledger = get_ledger(workspace, scope_id)
    entry = ledger.append(
        "resume.save",
        {
            "evidence_id": evidence_id,
            "title": title,
            "content": content,
            "evidence_status": evidence_status,
            "artifact_refs": refs,
            "canonical_repository": REPOSITORY,
            "canonical_branch": BRANCH,
            "canonical_sync": "not_performed_by_runtime",
        },
    )
    verification = ledger.verify()
    return {
        "operation": "resume.save",
        "persistence": "IRIS append-only evidence ledger",
        "storage_backend": storage_backend_name(ledger),
        "entry": entry,
        "verification": verification,
        "canonical_github_sync": "not_performed",
    }
