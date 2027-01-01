# Changelog

## IRIS Unified Foundation v0.1.0
- Established a new unified package from the verified command-adapter integration baseline.
- Added a single-file Web App served from FastAPI `/`.
- Preserved the existing v0.2 task API and `CoreController.run_task` boundary.
- Added legacy compatibility matrix, architecture note, and API contract snapshot.
- Local verification: 16 tests passed.

## Web App candidate 0.1.1 (2026-11-10)

### Added
- Responsive IRIS Control Center with Overview, Tasks, Capabilities, and Evidence views.
- Client-side view navigation for SPA-style transitions without full page reloads.
- PWA manifest, service worker, and 192/512 application icons.
- Offline shell caching; live API and evidence responses are intentionally not cached.
- API tests for the web shell, manifest, service worker, and icons.

### Changed
- Expanded the existing `web/index.html` while keeping the single-file frontend approach.
- Added FastAPI routes for the PWA manifest, service worker, and icons.

### Fixed
- Replaced the basic static form layout with a responsive mobile navigation and registry-driven Skill selector.
- Added clear online/offline and task-result states in the UI.

### Compatibility
- `iris-runtime` package version remains 0.2.0.
- Existing `/health`, `/v1/capabilities`, `/v1/tasks`, and `/v1/evidence` contracts are unchanged.
- `CoreController.run_task()` remains the sole execution path.

### Not included / not verified
- Authentication, tenant isolation, production hosting, external provider invocation, mobile-device acceptance, and MCP transport.

## 0.2.1 — Web App authentication and server-side permission authority

- Added signed, expiring HttpOnly session cookies and login/session/logout endpoints.
- Protected operational `/v1/*` APIs; requests fail closed when authentication is not configured.
- Moved effective task permissions to server-issued session claims (`IRIS_ADMIN_PERMISSIONS`). Client-supplied `requested_permissions` can no longer grant privileges.
- Added a login gate and logout control to the Web App.
- Preserved the existing CoreController and `run_task` execution path.


## Web App candidate 0.1.3 — AWPIC work-package workflow (2026-11-10)

### Added
- Added append-only AWPIC work-package snapshots with stable Work Package, Instance, Composition, checklist-item, and snapshot IDs; composition fingerprints are deterministic for matching structure.
- Added create/list/detail/assign/checklist API endpoints under `/v1/awpic/packages`.
- Added recipient-specific instructions, scope/exclusions, prerequisites, context references, permissions, expected outputs, acceptance criteria, and uniquely identified checklist items.
- Added AWPIC view to the responsive single-page Web App, including package creation and checklist updates.
- Added lifecycle evidence for generation, assignment, and checklist changes.

### Changed
- Updated the service-worker shell cache version so clients fetch the new Web App shell.
- AWPIC work-package mutations preserve previous snapshot IDs and append a new revision rather than overwriting prior snapshots.

### Fixed
- EvidenceStore now prevents caller payloads from overriding system-generated `evidence_id` and `created_at`.

### Dispatch boundary
- Assignment is recorded as `ASSIGNED` with `dispatch_status=NOT_SENT`. No external AI injection, acknowledgement, execution, or return is claimed because no provider dispatch adapter is connected.

### Verification
- Local test suite: 29 passed.
- Browser JavaScript syntax check: passed.
- ZIP integrity: pending packaging verification.

## Candidate 0.1.4 — capability discovery readiness
- Added separate declaration, handler-binding, configuration, and callable states for each Tool.
- Added safe reporting of missing environment configuration names without exposing secret values.
- Added aggregate callable/unbound tool lists and explicit NOT_IMPLEMENTED integration readiness for MCP transport, AI-provider dispatch, and arbitrary Python-source execution.
- Marked `command_exec` as requiring `IRIS_COMMAND_ALLOWLIST`; it remains non-callable when the allowlist is empty.
- Preserved the single CoreController, existing Registry/Runtime, `run_task()` signature, and HTTP routes.

## 0.1.5 — Tool Adapter Contract

- Added a minimal adapter protocol behind the existing Runtime dispatcher.
- Preserved `Runtime.register()` and the existing Registry/CoreController architecture.
- Bound built-in echo and restricted host-command tools through explicit adapter objects.
- Capability discovery reports adapter type, binding state, and registration source.
- Adapter code is registered by trusted startup code; manifests cannot dynamically import code.


## 0.1.6 — Allowlisted Python Runtime

- Added `python_exec` Tool and `run_python_tool` Skill.
- Added trusted-module subprocess execution with module allowlist, permission gate, timeout, minimal environment, JSON contract, and per-task workspace.
- No arbitrary client-submitted Python source or caller-selected module paths.
- Execution uses the existing adapter and CoreController path.


## 0.1.7 — MCP stdio Server

- Added a local MCP JSON-RPC stdio server exposing existing IRIS Skills.
- Added initialize, initialized notification, ping, tools/list, and tools/call handling.
- Routed tool calls through the existing CoreController with fail-closed process-configured permissions.
- Added MCP readiness status to capability discovery and Web App.
- No HTTP transport, remote authentication, or external AI provider dispatch.


## 0.1.8 — AI Provider Adapter

- Added provider-neutral request/response and adapter contracts.
- Added OpenAI Responses API adapter, `ai_provider_dispatch` Tool, and `delegate_ai_task` Skill.
- Added separate `dispatch_ai` permission and fail-closed configuration checks.
- Capability discovery distinguishes configured from live-verified provider connectivity.
- Tests use offline fake transports; no external provider call was made.
