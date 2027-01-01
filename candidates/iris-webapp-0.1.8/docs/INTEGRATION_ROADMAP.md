# IRIS — Six Integration Workstreams

Status: INCREMENTAL IMPLEMENTATION. Candidate 0.1.8 advances Capability Discovery, Tool Adapter Contract, allowlisted Python modules, local MCP stdio, and a configured OpenAI Responses adapter. Live provider connectivity and expanded cross-adapter governance remain unverified/incomplete.

## Shared invariants
- One `CoreController`; preserve `CoreController.run_task()` and existing API contracts.
- Reuse the existing Skill/Tool Registry and Runtime dispatcher; no parallel controller or duplicate tool registry.
- Every integration must route through the same permission gate and append-only evidence lifecycle.
- A declaration, installed package, configured credential, successful handshake, and callable runtime are distinct states.
- No external dispatch, MCP transport, Python arbitrary-source execution, installation, or deployment is claimed without a verified implementation and test evidence.

## Workstreams and acceptance gates

| # | Workstream | Required implementation | Acceptance gate | Current status |
|---|---|---|---|---|
| 1 | Capability Discovery | Report declared capability, handler binding, configuration readiness, callable state, missing configuration names, and integration readiness. | API and UI distinguish declared / bound / configured / callable; no secret values exposed; tests cover every state. | PARTIAL — 0.1.4/0.1.5 add backend readiness and adapter binding metadata; UI presentation and broader adapter health checks remain. |
| 2 | Tool Integration | Define one adapter contract for native tools and external connectors; reuse Registry manifests and Runtime handler registration. | Adapter invocation goes through `run_task`, permission checks, and evidence; unavailable connectors remain visible but non-callable. | PARTIAL — 0.1.5 defines the adapter contract and 0.1.6 binds the trusted Python module runner; no external connector is connected. |
| 3 | Python Runtime | Support explicitly trusted Python modules/handlers, with declared entrypoints, dependency and permission metadata, workspace boundaries, execution limits, and auditable results. | No arbitrary client-submitted source execution; tests verify module allowlisting, permission denial, timeout/resource policy, and evidence. | PARTIAL — 0.1.6 adds an allowlisted trusted-module subprocess runner; not an OS sandbox and no caller-submitted .py files. |
| 4 | MCP Integration | Implement a real MCP transport adapter (stdio and/or authenticated HTTP as appropriate) mapping MCP tool calls to existing IRIS skills/tasks. | Protocol-level handshake, tool discovery, invocation, auth, permissions, error mapping, and lifecycle evidence tested with a real MCP client. | PARTIAL — 0.1.7 adds stdio JSON-RPC initialize, ping, tools/list, and tools/call mapped to CoreController; no HTTP transport or external SDK client interoperability test. |
| 5 | AI Provider Integration | Provider-neutral adapter contract, capability/model discovery, account/configuration state, request/response mapping, task correlation, and explicit dispatch/return lifecycle. | At least one real provider adapter completes an authorized test task; no ACK/EXECUTING/RETURNED statuses without transport receipts. | PARTIAL — 0.1.8 adds provider-neutral request/response contracts and an OpenAI Responses adapter behind the existing Runtime; no live external request has been made and provider connectivity is not verified. |
| 6 | Evidence & Permission | Unify caller identity, permission source, policy decision, adapter/provider identity, correlation IDs, retries, handoffs, and acceptance evidence. | Denied work creates evidence before any workspace/execution; all state transitions have unique IDs and parent links; regression suite passes. | PARTIAL — core permission gate and append-only task/AWPIC evidence exist; cross-adapter identity and lifecycle contract remain. |

## Dependency order
1. Capability Discovery establishes truthful availability states.
2. Tool Integration defines the common adapter boundary.
3. Python Runtime implements the trusted local execution adapter.
4. MCP Integration exposes the same task/tool contracts externally.
5. AI Provider Integration uses the same assignment and return contracts.
6. Evidence & Permission closes cross-cutting governance and acceptance across all adapters (while its baseline controls remain active throughout).

## Candidate 0.1.8 verification
- Local test suite: 49 passed.
- Candidate status: source candidate only; not installed or deployed.

## Tool Integration — adapter contract increment

- Existing `Runtime` remains the only dispatcher and existing `Registry` remains the only manifest registry.
- Added `ToolAdapter` protocol and `CallableToolAdapter` compatibility wrapper. Adapters must be explicitly instantiated and bound by trusted startup code; JSON manifests never import or execute code.
- Added `Runtime.register_adapter()` and adapter metadata (`adapter_type`, `binding_status`, `source`). Existing `Runtime.register()` remains available and routes through the same dispatcher.
- Capability discovery now reports each tool's actual adapter binding.
- Built-in `echo` uses `local_python`; `command_exec` uses `host_command`.
- No remote provider, MCP, plugin, or arbitrary submitted-code adapter is claimed as connected by this increment.


## Remaining implementation order

1. Python Runtime: add a separately permissioned, isolated execution adapter; do not run submitted Python inside the API process.
2. MCP Integration: implement authenticated MCP client/server transport using explicit tool schemas and preserve the existing controller permission/evidence path.
3. AI Provider Integration: add provider-neutral request/response contracts and explicit provider adapters; dispatch state must remain `NOT_SENT` until transport confirms send/acknowledgement.
4. Evidence & Permission: unify adapter call identity, permission decision, request/response provenance, timeout/retry outcomes, and verification links without weakening current auth.


## Python Runtime — allowlisted module increment

- Added `python_exec` Tool and `run_python_tool` Skill to the existing Registry.
- Added `iris.tools.python_runtime.execute_python_tool`, bound through the existing Runtime adapter contract.
- Executes only trusted `.py` modules installed under `iris/python_tools`, selected by a validated module ID and explicit `IRIS_PYTHON_MODULE_ALLOWLIST`.
- Requires `execute_python`; CoreController checks permission before workspace creation and subprocess execution.
- Uses Python isolated mode (`-I`), no shell, a minimal environment, task workspace, JSON input/output, input/output checks, and timeout.
- This is not a hardened OS/container sandbox. Do not run untrusted uploaded source or expose the service to untrusted callers without stronger isolation.


## MCP Integration — stdio server increment

- Added `iris-mcp` console entrypoint and `iris.mcp.server` JSON-RPC stdio server.
- Supports `initialize`, `notifications/initialized`, `ping`, `tools/list`, and `tools/call`.
- Exposes existing Registry Skills as MCP tools; all calls route through `CoreController.run_task()` with permissions supplied by the local process environment (`IRIS_MCP_PERMISSIONS`).
- Empty permission configuration fails closed. Use separate stdio processes for clients requiring different trust boundaries.
- No HTTP/SSE transport, remote authentication, or provider-side AI dispatch is included. Tests cover protocol message handling and CoreController mapping directly; no external MCP SDK interoperability run is claimed.


## AI Provider Integration — provider adapter increment

- Added provider-neutral `ProviderRequest`, `ProviderResponse`, and `AIProviderAdapter` contracts.
- Added an OpenAI Responses API adapter with fixed endpoint, environment-based credential/model configuration, bounded prompt/response size, timeout, normalized response, and local response artifact.
- Added `delegate_ai_task` Skill and `ai_provider_dispatch` Tool with the separate `dispatch_ai` permission.
- Adapter is bound at startup but discovery reports `CONFIGURED_NOT_VERIFIED` (not callable) until credentials/model are configured; configuration is not proof of live connectivity.
- Tests use injected offline transport and fake providers; no external API request was made.
- Provider prompts and normalized results flow through existing task evidence and workspace; avoid sending sensitive data unless authorized.
