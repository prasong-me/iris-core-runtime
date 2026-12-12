# IRIS Persistent Knowledge and Workflow Runtime

This repository provides a PostgreSQL-backed, user-scoped context MCP service and a versioned sequential workflow store.

## Current evidence boundary

The recovered sources contain two five-layer architecture variants:
1. Central Control / AI Processing / Data Network / AI–Network Boundary / Independent Node Execution (user-authored discussion, 2026-11-27).
2. Locked Core / Data Network identity and gates / Step1 Queue and Workers / Connectors and Tools / Lifecycle Envelope and non-core lanes (user-provided IRIS Blueprint v3, 2026-11-29; DECLARED_NOT_VERIFIED).

The recovered Library source `IRIS Component & Adapter Register.md` (review date 2026-11-30, Section 3) defines `FLOW_2` as exactly eight global-controller dispatch/state-synchronization steps, mapped to `ADAPTER_02` through `ADAPTER_09` (source lines 152 and 210–217). These steps are stored as workflow `IRIS-FLOW-2-GLOBAL-CONTROLLER`, version 1, status `declared_unverified`. The source explicitly says this is a document-level mapping, not proof of live execution. Nine Phase 3 architect decisions remain open (Section 4); the workflow is not activated by default.

The eight architecture components (Locked Core, IRIS Call Layer, Lifecycle Envelope, Execution, Data Network, Queue, Connector, Parallel Lane) remain a separate taxonomy and are not substituted for FLOW_2.

The same Lifecycle & Contract Register (review date 2026-11-30) distinguishes other IRIS processes that must not be collapsed into FLOW_2:
- Fixed IRIS Work Cycle: 10 steps — Input Contract → Required Data Selection → Temporary Workspace → Current Work → Result → Gate → Stamp & Persist → Verified Output → Cleanup Workspace → Failed.
- Development / Assembly Cycle: 3 steps — Build Normal System → Modularize → Assembly.
- IRIS Controller v0.6.5: 5 steps — Concept → Design → Actual Work → Result → Verification; each uses Check → Do → Verify.
- Integrated workflow v0.1: 4 stages — Discover → Plan/Design → Build → Run/Connect; v0.2 adds a fifth verification stage.
- IRIS Step 1 plugin workflow: 7 stages — Perceive → Plan → Validate → Execute → Verify → Audit → Deliver.
- SMPE/IRIS Phase 3: FLOW_1 has 49 primary progression steps; FLOW_2 has the 8 global-controller dispatch/state-sync steps.
- Level 2 separately has 7 fixed internal cycles; Levels 3–7 are parameterized.

The default general-purpose `IRIS-USER-WORKFLOW` remains `blocked_missing_source`; FLOW_2 is available as a recovered, versioned reference workflow but cannot start until explicitly activated.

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
- `workflow_read` — read latest version and evidence state; defaults to the recovered FLOW_2 sequence.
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

Open ChatGPT on the web and add a custom MCP server from Plugins → Add custom MCP server; enter the deployed HTTPS `/mcp` endpoint and configure bearer authentication. OpenAI currently lists custom MCP server connections for Business and Enterprise/Edu workspaces on web; Free accounts are not eligible, and custom MCP connections are not supported on mobile. The user's current Free plan therefore blocks this direct connection until the account/workspace has an eligible plan. See the official [OpenAI custom MCP setup guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).

Invoke the connector and call `context_read` and `workflow_read` at the start of each new chat. This service cannot silently inject context into chats.

## Tests

```bash
pytest -q tests
```

SQLite is used only by tests through an explicit constructor flag. PostgreSQL persistence after process restart is covered when `TEST_POSTGRES_URL` is configured in CI.
