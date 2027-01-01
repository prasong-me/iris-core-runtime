# IRIS Unified Foundation Architecture

Status: initial integration foundation; not production-ready.

## System shape

```text
Web App (single-file HTML/CSS/JS)
        | HTTP / JSON
        v
FastAPI API compatibility boundary
        |
        v
ONE CoreController (run_task)
        |-- Capability / Skill / Tool Registry
        |-- Permission Gate
        |-- Runtime Dispatcher (explicit registered handlers)
        |-- Per-task Workspace
        `-- Append-only Evidence + Lifecycle Events

Future adapters: legacy MCP / provider / external runtime / persistence
                must call the same Core/API contracts.
```

## Component responsibilities

- Web App: user interface, navigation, task submission, capability and evidence views. No execution authority.
- API: stable HTTP boundary, validation, response mapping, web asset delivery.
- Core Controller: single orchestration authority.
- Registry: capability declarations and skill-to-tool references.
- Runtime: invokes only explicitly registered Python callables.
- Workspace: per-task working directory.
- Evidence: append-only task results and lifecycle events.
- Compatibility adapters: translate legacy inputs/outputs without bypassing Core permission checks.

## Deliberately not claimed

No hosted deployment, authenticated MCP transport, production database, external provider invocation, arbitrary Python execution, or hardened sandbox is delivered by this foundation. These require separately verified adapters and deployment controls.
