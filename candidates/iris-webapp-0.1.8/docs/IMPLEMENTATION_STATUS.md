# IRIS Unified Foundation — Implementation Status

Status: LOCAL FOUNDATION BUILT; NOT INSTALLED OR DEPLOYED

## Implemented
- New unified package assembled from the inspectable command-adapter integration source.
- Single-file Web App at `web/index.html` (HTML/CSS/JS).
- FastAPI root route serves the Web App.
- Existing API endpoints retained: `/health`, `/v1/capabilities`, `/v1/tasks`, `/v1/evidence`.
- Existing `CoreController.run_task` remains the only task orchestration entry point.
- Existing permission gate, explicit handler dispatch, per-task workspaces, and lifecycle evidence retained.
- Legacy compatibility matrix and API contract included.

## Verification observed
- Source Starter v0.1.0: 4 passed.
- Source Core Runtime v0.2.0: 9 passed.
- Source Command Adapter Integration: 15 passed.
- New Unified Foundation after Web App integration: 16 passed.
- Controller v0.6.x full test collection remains blocked by missing `mcp` Python package in this environment.

## Not yet implemented or verified
- No source Web App archive was present in the inspected Library listing; this package contains a new minimal Web App, not a port of an unseen prior frontend.
- v0.6.x MCP compatibility adapter and contract equivalence.
- Authenticated MCP transport, hosted deployment, production database persistence, external AI/provider invocation.
- Hardened sandboxing or safe execution of arbitrary submitted Python source.
- Mobile UX validation and browser/device acceptance.

## Change control
- Original archives were read as source material and were not modified.
- This package is a separate candidate foundation.
- Do not mark production acceptance or installation complete based on local tests.

## 0.2.1 authentication increment
- Signed expiring administrator session cookie; login/session/logout endpoints.
- Operational `/v1/*` API protected; missing auth configuration fails closed.
- Effective permissions are server-issued from `IRIS_ADMIN_PERMISSIONS`; client request fields cannot self-grant permissions.
- Web App login/logout gate.
- Single administrator only. Multi-user identity, MFA, recovery, revocation store, distributed throttling, TLS termination and production deployment remain out of scope/unverified.


## AWPIC increment — candidate 0.1.3

Implemented locally:
- AWPIC package creation, listing, detail retrieval, assignment, and checklist updates.
- Append-only package snapshots with independent package/snapshot/checklist IDs and revision parent links.
- Evidence records for package generation, assignment, and checklist updates.
- Responsive Web App AWPIC view.
- EvidenceStore reserved metadata precedence regression fix.

Explicit boundary:
- Assignment is metadata only (`ASSIGNED`, `NOT_SENT`). There is no connected external AI transport, so `INJECTED`, `ACKNOWLEDGED`, `EXECUTING`, `RETURNED`, and `ACCEPTED` are not asserted.
- Existing `CoreController.run_task()` remains the sole runtime execution path; AWPIC package management is not a second controller.
- Package storage is local append-only JSONL in the configured data directory; production database persistence and multi-user isolation are not verified.

## Candidate 0.1.4 — Capability Discovery increment
- Discovery now separates `DECLARED`, `BOUND`/`UNBOUND`, `READY`/`MISSING_CONFIGURATION`, and `CALLABLE` states.
- Tool manifests may declare required environment configuration names; discovery reports missing names only and never returns their values.
- `command_exec` explicitly requires `IRIS_COMMAND_ALLOWLIST`, so a registered handler is not misreported as callable while its allowlist is empty.
- Aggregate `callable_tools`, `unbound_tools`, and `integration_readiness` fields added.
- MCP transport, AI-provider dispatch, and arbitrary Python-source execution are explicitly reported `NOT_IMPLEMENTED`.
- Local verification after changes: 31 passed.
- This is a Capability Discovery increment; it does not mean all six integration workstreams are complete.


## Candidate 0.1.5 — Tool Adapter Contract

Implemented locally:
- `ToolAdapter` protocol and `CallableToolAdapter` wrapper.
- Existing `Runtime` remains the single dispatcher; adapter bindings are metadata on its existing handler map, not a second registry.
- `Runtime.register()` remains backward compatible and uses the same dispatcher.
- Built-in `echo` and `command_exec` are explicitly bound through adapter objects.
- Capability discovery exposes adapter type, binding state, and registration source.
- Adapter implementations are trusted in-process code registered at startup; JSON manifests cannot import or execute code.

Verification:
- Local test suite: 34 passed.
- No live external integration, MCP transport, provider dispatch, arbitrary Python source execution, installation, or deployment is claimed.

Next workstreams remain: Python Runtime, MCP Integration, AI Provider Integration, and expanded Evidence & Permission controls.


## Candidate 0.1.6 — Python Runtime increment

Implemented locally:
- Added `python_exec` Tool and `run_python_tool` Skill to the existing Registry.
- Added an allowlisted subprocess runner for trusted `.py` modules located under `iris/python_tools`.
- Caller can select only a validated module ID and JSON input; cannot submit source code or filesystem paths.
- Requires `IRIS_PYTHON_MODULE_ALLOWLIST` and `execute_python` permission.
- Uses Python isolated mode, no shell, minimal environment, task workspace, timeout, and bounded input/output validation.
- Execution remains behind the existing `CoreController.run_task()` permission and evidence lifecycle.

Verification:
- Local test suite: 39 passed.
- Candidate status: local source candidate only; not installed or deployed.

Security boundary:
- The subprocess is not an OS/container sandbox. The allowlist must contain only reviewed trusted modules. Do not execute untrusted uploaded `.py` files or expose this runner to untrusted callers without stronger OS/container isolation and resource controls.


## Candidate 0.1.7 — MCP stdio Integration increment

Implemented locally:
- Added `iris-mcp` console command and `iris.mcp.server` stdio JSON-RPC transport.
- Supports initialize, initialized notification, ping, tools/list, and tools/call.
- Exposes existing Skills as MCP tools; each invocation calls `CoreController.run_task()` and inherits its permission gate, Runtime adapter, workspace, and evidence behavior.
- `IRIS_MCP_PERMISSIONS` controls the permissions granted to the local MCP process; empty configuration fails closed.
- Capability discovery and Web App now show MCP stdio readiness separately from MCP HTTP transport.

Verification:
- Local test suite: 43 passed.
- Live local stdio smoke test: initialize, tools/list, and hello tools/call succeeded.
- Candidate status: local source candidate only; not installed or deployed.

Limitations:
- Stdio only; no HTTP/SSE transport or remote authentication.
- No external MCP SDK client interoperability test has been run.
- A stdio process shares its configured permissions with its connected client; separate processes are required for separate trust boundaries.


## Candidate 0.1.8 — AI Provider Adapter increment

Implemented locally:
- Added provider-neutral request/response dataclasses and `AIProviderAdapter` protocol.
- Added OpenAI Responses API adapter with fixed endpoint and `IRIS_OPENAI_API_KEY` / `IRIS_OPENAI_MODEL` configuration.
- Added `ai_provider_dispatch` Tool and `delegate_ai_task` Skill, requiring `dispatch_ai`.
- Bound the provider tool behind the existing Runtime adapter and CoreController.
- Capability discovery does not claim remote provider callability from credentials alone; it reports connectivity `NOT_CHECKED` and `CONFIGURED_NOT_VERIFIED`.
- Tests use fake transports/providers; no network request or external account access was performed.

Verification:
- Local test suite: 49 passed.
- Candidate status: local source candidate only; not installed or deployed.

Limitations:
- OpenAI adapter code is present, but live API connectivity, account entitlement, model availability, rate limits, and real provider response have not been verified.
- No Gemini, Copilot, Anthropic, or other provider-specific adapter is implemented yet.
