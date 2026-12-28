"""Resume continuity operations backed by the public canonical ledger and IRIS evidence storage."""

from __future__ import annotations

import base64
import json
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


def _github_file(path: str) -> dict[str, Any]:
    if not isinstance(path, str) or not path.startswith("knowledge/") or ".." in path.split("/") or not path.endswith(".md"):
        raise RuntimeGuardError("RESUME_PATH_NOT_ALLOWED")
    encoded_path = urllib.parse.quote(path, safe="/")
    url = f"{GITHUB_API}/repos/{REPOSITORY}/contents/{encoded_path}?ref={BRANCH}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Resume-Continuity-MCP/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise RuntimeGuardError(f"RESUME_SOURCE_NOT_FOUND:{path}") from exc
        raise RuntimeGuardError(f"RESUME_GITHUB_HTTP_{exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeGuardError(f"RESUME_GITHUB_UNAVAILABLE:{type(exc).__name__}") from exc
    if data.get("type") != "file" or data.get("encoding") != "base64":
        raise RuntimeGuardError(f"RESUME_SOURCE_NOT_TEXT:{path}")
    try:
        decoded = base64.b64decode(data["content"]).decode("utf-8")
    except Exception as exc:
        raise RuntimeGuardError(f"RESUME_SOURCE_DECODE_FAILED:{path}") from exc
    return {
        "path": path,
        "content": decoded,
        "blob_sha": data.get("sha"),
        "html_url": data.get("html_url"),
        "size": data.get("size"),
    }


def load(context: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise RuntimeGuardError("RESUME_ARGUMENTS_MUST_BE_OBJECT")
    source = _github_file(INDEX_PATH)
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
    source = _github_file(INDEX_PATH)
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
    index = _github_file(INDEX_PATH)
    sources = []
    for path in paths:
        sources.append(_github_file(path))
    ledger = get_ledger(workspace, scope_id)
    verification, entries = ledger.read_snapshot(30)
    return {
        "operation": "resume.reconstruct",
        "repository": REPOSITORY,
        "branch": BRANCH,
        "index_source": {k: v for k, v in index.items() if k != "content"},
        "index_excerpt": index["content"][:12000],
        "sources": [{k: v for k, v in item.items() if k != "content"} | {"content": item["content"][:16000]} for item in sources],
        "runtime_evidence": {
            "storage_backend": storage_backend_name(ledger),
            "verification": verification,
            "recent_entries": entries,
            "returned_count": len(entries),
            "complete": len(entries) == verification["entries"],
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
