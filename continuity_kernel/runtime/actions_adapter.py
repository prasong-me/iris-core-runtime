"""On-demand delivery adapter for the existing CK and IRIS catalog, not a host."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from continuity_kernel.host import build_kernel
from continuity_kernel.state import canonical_json, get_checkpoint_ledger
from continuity_kernel.runtime.backend_bridge import build_ck_run_arguments
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.security import jailed_path
from iris_core_runtime.supabase_http import ACTIONS_GATEWAY_URL, SupabaseHttpClient
from iris_core_runtime.tools import ToolContext, build_catalog

SCOPE = "github-actions-runtime"
AUDIENCE = "iris-runtime-gateway:github-actions:1492983992"
ROUTES = {"read-state": "iris_state", "resume-reconstruct": "resume_reconstruct"}


def oidc_token() -> str:
    raw = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL", "")
    identity = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "")
    url = urlsplit(raw)
    if (url.scheme != "https" or not url.hostname or not url.hostname.endswith(".actions.githubusercontent.com")
            or url.username or url.password or not identity):
        raise RuntimeGuardError("ACTIONS_OIDC_UNAVAILABLE")
    request = Request(raw + ("&" if "?" in raw else "?") + urlencode({"audience": AUDIENCE}),
                      headers={"Authorization": "Bearer " + identity, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=20) as response:
            value = json.loads(response.read())["value"]
    except Exception as exc:
        raise RuntimeGuardError("ACTIONS_OIDC_REQUEST_FAILED:" + type(exc).__name__) from None
    if not isinstance(value, str) or value.count(".") != 2:
        raise RuntimeGuardError("ACTIONS_OIDC_INVALID_RESPONSE")
    return value


def configure() -> str:
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("GITHUB_REPOSITORY") != "prasong-me/iris-core-runtime"
            or os.environ.get("GITHUB_REF") != "refs/heads/main"
            or not re.fullmatch(r"[1-9][0-9]*", run_id)):
        raise RuntimeGuardError("ACTIONS_EXECUTION_CONTEXT_INVALID")
    # Process-local credential; never placed in an artifact, GITHUB_ENV or output.
    os.environ["IRIS_GITHUB_ACTIONS_OIDC_TOKEN"] = oidc_token()
    os.environ.update(IRIS_STORAGE_BACKEND="supabase_http", CK_STORAGE_BACKEND="supabase_http",
                      IRIS_SUPABASE_GATEWAY_URL=ACTIONS_GATEWAY_URL, CK_MUTATIONS_ENABLED="false")
    return run_id


def check_scope_policy() -> dict:
    """Live negative read, no mutation or access to production data."""
    try:
        SupabaseHttpClient().request("GET", "/ledger/default")
    except RuntimeGuardError as exc:
        if str(exc).startswith("SUPABASE_GATEWAY_HTTP_403:"):
            return {"foreign_scope_read": "DENIED_HTTP_403"}
        raise
    raise RuntimeGuardError("ACTIONS_FOREIGN_SCOPE_ACCESS_NOT_DENIED")


def digest(value) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def read_owner(store, receipt: dict, expected_digest: str | None = None) -> dict:
    """Return metadata and the exact recorded outcome; no tool reexecution."""
    found = store.read_checkpoint(receipt)
    recorded = found["record"]["checkpoint"]
    action = recorded.get("action_result", {})
    actual = digest(action)
    if expected_digest is not None and expected_digest != actual:
        raise RuntimeGuardError("ACTIONS_OWNER_ACTION_RESULT_MISMATCH")
    if found["valid"] is not True or action.get("status") != "SUCCESS":
        raise RuntimeGuardError("ACTIONS_OWNER_RESULT_NOT_SUCCESSFUL")
    data = action.get("data", {})
    result = {"receipt": found["receipt"], "count": found["count"], "head": found["head"],
              "valid": found["valid"], "action_sha256": actual, "action_status": action["status"],
              "tool": action.get("tool_name"), "workflow_status": recorded["status"],
              "independent_verifier": recorded.get("verification", {}).get("status", "UNKNOWN")}
    # Only non-content metadata may reach the public repository's run summary.
    if action.get("tool_name") == "iris_state":
        result["owner_observation"] = {k: data[k] for k in
            ("scope_id", "storage_backend", "ledger", "returned_count", "complete") if k in data}
    elif action.get("tool_name") == "resume_reconstruct":
        runtime = data.get("runtime_evidence", {})
        result["owner_observation"] = {k: runtime[k] for k in
            ("storage_backend", "verification", "returned_count", "complete") if k in runtime}
        result["canonical_source"] = {"repository": data.get("repository"), "branch": data.get("branch"),
                                       "blob_sha": data.get("index_source", {}).get("blob_sha")}
    return result


# Delivery copy only: expose a closed subset of existing public Run Summary
# metadata. The durable owner record remains the source of truth.
def receipt_delivery(result: dict) -> dict:
    fields = ("action_sha256", "workflow_status", "action_status", "independent_verifier",
              "valid", "count", "head", "execution", "run_url", "commit", "job")
    receipt = result["receipt"]
    return {"receipt": {key: receipt[key] for key in
                        ("scope_id", "work_id", "sequence", "entry_hash")},
            **{key: result[key] for key in fields}}


def run_operation(operation: str, run_id: str, workspace: Path):
    if operation not in ROUTES:
        raise RuntimeGuardError("ACTIONS_ROUTE_NOT_ALLOWED")
    scoped = jailed_path(workspace, SCOPE)
    ctx = ToolContext(lambda scope: jailed_path(workspace, scope) if scope == SCOPE
                      else (_ for _ in ()).throw(RuntimeGuardError("ACTIONS_SCOPE_MISMATCH")))
    kernel = build_kernel(ctx, build_catalog(ctx), scoped, SCOPE)
    store = kernel.state_store
    if store.backend != "supabase_http":
        raise RuntimeGuardError("ACTIONS_OWNER_STORE_REQUIRED")
    work_id = "gha-" + run_id
    prior = store.find_work_receipt(work_id)
    if prior is not None:
        observed = read_owner(store, prior)
        if observed["tool"] != ROUTES[operation]:
            raise RuntimeGuardError("ACTIONS_EXISTING_WORK_ROUTE_MISMATCH")
        return {**observed, "execution": "RESUMED_OWNER_RECORD_NO_REEXECUTION"}
    options = build_ck_run_arguments(ROUTES[operation], {"limit": 20} if operation == "read-state" else {}, SCOPE)
    result = kernel.run(**options, work_id=work_id)
    handoff = result.handoff or {}
    if handoff.get("readback_status") != "OWNER_RECORD_MATCHED":
        raise RuntimeGuardError("ACTIONS_CK_HANDOFF_UNAVAILABLE")
    from dataclasses import asdict
    observed = read_owner(store, handoff["receipt"], digest(asdict(result.action_result)))
    return {**observed, "execution": "EXECUTED_AND_OWNER_RECORDED"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=(*ROUTES, "resume"))
    args = parser.parse_args()
    try:
        run_id = configure()
        scope_policy = check_scope_policy()
        with tempfile.TemporaryDirectory(prefix="iris-actions-") as tmp:
            root = Path(tmp)
            if args.operation == "resume":
                receipt = json.loads(os.environ.get("IRIS_RECEIPT", ""))
                store = get_checkpoint_ledger(root, SCOPE)
                if store.backend != "supabase_http":
                    raise RuntimeGuardError("ACTIONS_OWNER_STORE_REQUIRED")
                result = read_owner(store, receipt, os.environ.get("IRIS_EXPECTED_ACTION_SHA") or None)
                result["execution"] = "RESUMED_OWNER_RECORD_NO_REEXECUTION"
            else:
                result = run_operation(args.operation, run_id, root)
        result["scope_policy"] = scope_policy
        result["run_url"] = f"https://github.com/prasong-me/iris-core-runtime/actions/runs/{run_id}"
        result["commit"] = os.environ.get("GITHUB_SHA")
        result["job"] = os.environ.get("GITHUB_JOB")
        text = json.dumps(result, ensure_ascii=False, indent=2)
        print(text)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(summary, "a", encoding="utf-8") as out:
                out.write("## Storage owner read-back\n\n```json\n" + text + "\n```\n")
        if delivery := os.environ.get("IRIS_OWNER_RECEIPT_PATH"):
            if args.operation != "resume" or not os.environ.get("IRIS_EXPECTED_ACTION_SHA"):
                raise RuntimeGuardError("ACTIONS_DELIVERY_REQUIRES_OWNER_READBACK")
            Path(delivery).write_text(json.dumps(receipt_delivery(result), ensure_ascii=False,
                                                 indent=2) + "\\n", encoding="utf-8")
        if output := os.environ.get("GITHUB_OUTPUT"):
            with open(output, "a", encoding="utf-8") as out:
                out.write("receipt=" + canonical_json(result["receipt"]) + "\n")
                out.write("action_sha256=" + result["action_sha256"] + "\n")
        return 0
    except (RuntimeGuardError, ValueError) as exc:
        # Only report bounded error class/code, never credentials, request or record content.
        print("BLOCKED:", str(exc).split(":")[0])
        return 1
    except Exception as exc:
        print("BLOCKED:", type(exc).__name__)
        return 1
    finally:
        os.environ.pop("IRIS_GITHUB_ACTIONS_OIDC_TOKEN", None)


if __name__ == "__main__":
    raise SystemExit(main())
