# IRIS Persistent User Context MCP

Persistent, user-scoped context memory exposed as an authenticated MCP Streamable HTTP server.

## Capabilities

- `context_read`: read saved context grouped into stable facts, preferences, active projects, decisions and dislikes. Call when a new chat starts.
- `context_upsert`: create/update a user-confirmed context item with source, source evidence and update timestamp.
- `context_search`: search only the authenticated user's records.
- `context_delete`: permanently delete one item after explicit confirmation; deletion metadata remains in the append-only audit table.
- `task_create/read/list/claim/complete/fail/cancel/recover_expired/events`: durable dependency-aware task execution with idempotency, capability/scope declarations, leases, bounded retries, timeout recovery, cancellation and append-only task lineage.
- `GET /healthz`: health and storage persistence check.

## Storage and migrations

Production storage is PostgreSQL. The service refuses to start its context store without a PostgreSQL `DATABASE_URL`; local SQLite is enabled only by tests through an explicit constructor flag. No primary data is stored in process memory or deployment filesystem.

Schema migrations: `migrations/001_user_context.sql`, `migrations/002_workflow_runtime.sql`, and `migrations/003_task_runtime.sql`. The stores also apply idempotent schema initialization at startup/first tool call.

Required environment variables (configure in Render Dashboard → Service → Environment):
- `DATABASE_URL`: PostgreSQL connection string (secret; never commit it).
- `IRIS_CONTEXT_USER_ID`: stable owner scope for this single-user service.
- `IRIS_CONTEXT_MCP_TOKEN`: random bearer token, at least 32 characters. Store as a Render secret.
Optional:
- `IRIS_MCP_HOST` (default `0.0.0.0`).
- `PORT` (provided by Render; local default 8001).

## Run locally

```bash
python -m pip install -r requirements.txt
export DATABASE_URL='postgresql://…'
export IRIS_CONTEXT_USER_ID='primary-user'
export IRIS_CONTEXT_MCP_TOKEN='use-a-random-secret-of-at-least-32-characters'
python -m iris_core_runtime.context_mcp_server
```

MCP endpoint: `https://YOUR-SERVICE.onrender.com/mcp` (Streamable HTTP). Health: `/healthz`.

## Connect ChatGPT

In ChatGPT, open Settings → Connectors (or Apps, depending on the client UI) → Create/Add custom connector, choose MCP / Streamable HTTP, and enter the deployed `/mcp` URL. Configure the bearer token as the connector's authorization credential. The exact availability of custom MCP connectors depends on the ChatGPT workspace/plan and client. Do not paste the token into a chat or repository.

After connection, call `context_read` at the beginning of each new conversation. Save only facts the user explicitly confirms should be remembered. Never store passwords, tokens, API keys, private keys or other credentials. The server rejects common secret patterns (credentials are never stored). For other sensitive material, the caller must set both `sensitive_data=true` and `sensitive_storage_confirmed=true`; otherwise the write is rejected.

## Data model

Categories: `stable_fact`, `preference`, `active_project`, `decision`, `dislike`.

Every item stores `created_at`, `updated_at`, `source`, `source_evidence`, and `version`. User records are isolated by server-configured `IRIS_CONTEXT_USER_ID`. An append-only `context_audit` table records create/update/delete events. Task state is stored in `runtime_tasks`; dependencies are stored separately in `runtime_task_dependencies`; `runtime_task_events` preserves execution lineage and state transitions. Pending tasks survive process restart; expired worker leases are recovered through `task_recover_expired`.


### ChatGPT plan and invocation limitation

OpenAI's current custom MCP connection documentation lists Business and Enterprise/Edu workspaces on ChatGPT web; it does not list Free accounts, and custom MCP connections are not supported in the mobile app. A custom MCP app is selected for a message in a chat, so the app must be invoked in each new conversation and `context_read` called at the start; this server cannot silently inject context into every new chat. See the current [OpenAI setup guide](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).


## Backup and restore

The database is the durable source of truth; the service filesystem is not. Use the supplied scripts from an operator environment with PostgreSQL client tools installed:

```bash
export DATABASE_URL='(managed PostgreSQL connection string from the secret manager)'
export IRIS_BACKUP_DIR='./backups'
bash scripts/backup_postgres.sh
```

The backup script creates a restricted-permission custom-format dump and a SHA-256 sidecar. Copy both files to a separate protected backup location; keeping the only copy on the same machine is not a backup.

Restore is deliberately staging-only and refuses a target resolving to the same database identity as `DATABASE_URL`:

```bash
export DATABASE_URL='(source database connection string)'
export IRIS_RESTORE_DATABASE_URL='(separate empty staging database connection string)'
export IRIS_BACKUP_FILE='./backups/iris-postgres-YYYYMMDDTHHMMSSZ.dump'
bash scripts/restore_postgres.sh
```

The restore script verifies the checksum before restoring. It does not overwrite the source database. Production backup scheduling, retention, and external object-storage replication are not enabled by repository code alone.
