# IRIS Persistent Knowledge and Workflow Runtime

This repository provides a PostgreSQL-backed, user-scoped context MCP service and a versioned sequential workflow store.

## Current evidence boundary

The history search found two declared five-layer architecture variants:
1. Central Control / AI Processing / Data Network / AI–Network Boundary / Independent Node Execution (user-authored discussion, 2026-11-27).
2. Locked Core / Data Network identity and gates / Step1 Queue and Workers / Connectors and Tools / Lifecycle Envelope and non-core lanes (user-provided IRIS Blueprint v3, 2026-11-29; DECLARED_NOT_VERIFIED).

The history also found eight architecture components: Locked Core, IRIS Call Layer, Lifecycle Envelope, Execution, Data Network, Queue, Connector, Parallel Lane. They are not an ordered eight-step workflow.

**No direct user-authored ordered eight-step workflow definition was found in accessible history.** Therefore the default IRIS workflow remains blocked and cannot be started. The runtime does not infer steps from the component list or L0-L5 sweep.

## Persistent storage

Production requires PostgreSQL via `DATABASE_URL`. The service refuses to use SQLite outside explicit test mode. The Render filesystem is not the primary store. Schema files:
- `migrations/001_user_context.sql`
- `migrations/002_workflow_runtime.sql`

Environment variables:
- `DATABASE_URL` — PostgreSQL connection string; configure as a secret in the hosting provider.
- `IRIS_CONTEXT_USER_ID` — stable single-user namespace.
- `IRIS_CONTEXT_MCP_TOKEN` — bearer token, minimum 32 characters; configure as a secret.
- `IRIS_MCP_HOST` — optional, defaults to `0.0.0.0`.
- `PORT` — hosting-provider port.

Never commit secrets.

## MCP tools

Context tools:
- `context_read` — read user context by category.
- `context_upsert` — write only user-confirmed knowledge with source and evidence.
- `context_search` — search user's context.
- `context_delete` — delete one item after explicit confirmation; append audit record.

Workflow tools:
- `workflow_read` — read latest version and evidence state.
- `workflow_upsert` — create a new version from exactly eight fully specified, user-confirmed steps.
- `workflow_activate` — explicitly activate a complete eight-step version.
- `workflow_start` — start only an active workflow.
- `workflow_advance` — advance only the current step, with prerequisite evidence; skipping requires an explicit reason and is recorded.

Each workflow version retains its source and source evidence. Workflow events are append-only. Runs and definitions are scoped to `IRIS_CONTEXT_USER_ID`.

## Run locally

```bash
python -m pip install -r requirements.txt
export DATABASE_URL='postgresql://…'
export IRIS_CONTEXT_USER_ID='primary-user'
export IRIS_CONTEXT_MCP_TOKEN='use-a-random-secret-of-at-least-32-characters'
python -m iris_core_runtime.context_mcp_server
```

MCP endpoint: `https://YOUR-SERVICE.onrender.com/mcp`; health: `/healthz`.

## ChatGPT connection

Add a custom MCP connector using the deployed HTTPS `/mcp` endpoint and bearer authentication, if the account/workspace/client supports custom MCP connectors. Invoke the connector and call `context_read` at the start of each new chat. This service cannot silently inject context into chats. Current repository documentation records that custom MCP connectors are not listed for Free accounts and are not supported in the ChatGPT mobile app; verify current product availability before relying on this integration.

## Tests

```bash
pytest -q tests
```

SQLite is used only by tests through an explicit constructor flag. PostgreSQL persistence after process restart is covered when `TEST_POSTGRES_URL` is configured in CI.
