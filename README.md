# IRIS Core Runtime

**[IRIS system navigation and operational handoffs](https://github.com/prasong-me/chatgpt-knowledge/blob/main/knowledge/iris-research/IRIS-SYSTEM-NAVIGATION.md)**

A FastAPI application runtime with a fail-closed two-tier dispatcher, concrete command/HTTPS/Python route adapters, OpenAI Agents SDK execution, Supabase HTTP storage, and an append-only SHA-256 evidence chain.

## Safety contract
- `two_tier_mode` must be explicitly `True` and both primary and secondary routes must be configured.
- Each route is attempted no more than `max_attempts_on_route` times.
- Evidence IDs are reserved before route side effects; duplicate IDs are rejected under a file lock.
- Route adapters are real executors, not `ROUTE_1..3` mocks. Command execution does not use a shell; HTTP requires HTTPS.
- All runtime-owned paths are resolved inside the workspace jail.

## Runtime endpoints

- `GET /health` is a liveness check only; it does not prove database connectivity.
- `GET /ready` requires operator Bearer authentication and verifies the configured ledger backend and hash chain.
- `POST /ai/run` invokes the OpenAI Agents SDK through IRIS-owned tools and records a run-evidence hash, then reads that evidence back.
- Blocking database, file, and feed handlers use synchronous FastAPI path operations so FastAPI can execute them in its external thread pool.


## Tool catalog

`iris_core_runtime/tools.py` is the single source of truth for what a caller can run. The server serves it at `GET /tools`, the MCP endpoint uses it for `tools/list` and `tools/call`, and `web/tools.json` is the published copy the console renders. A test fails if that copy drifts from the registry.

| Tool | Purpose |
|---|---|
| `iris_ping` | Verify the MCP connection |
| `iris_state` | Read the verified evidence ledger for a scope |
| `iris_dispatch` | Run the deployment's configured two-tier dispatch |
| `iris_summaries` | List rolling window summaries for a scope |
| `iris_summary_save` | Persist a rolling window summary |

Callers name a tool, a scope, and a payload. They never supply a command, a callable, or a key: `iris_dispatch` reads its routes from the deployment, so an AI client holding an MCP token cannot choose what executes.

### MCP dispatch configuration

`iris_dispatch` fails closed unless the deployment supplies its routes:

- `IRIS_ROUTES` — JSON object of route definitions, e.g. `{"primary": {"kind": "http_json", "config": {"url": "https://..."}}}`.
- `IRIS_PRIMARY_ROUTE` and `IRIS_SECONDARY_ROUTE` — route ids inside that object.
- `IRIS_MAX_ATTEMPTS` — attempts per route, capped at 10.

`IRIS_API_TOKEN` stays server-side. MCP clients authorize through OAuth consent and never receive it.

## Tests

Run `pytest -q tests`.

## Mobile command console

The operator-facing natural-language console is published at:

- https://prasong-me.github.io/iris-core-runtime/command.html

It supports read-only commands (`ตรวจสถานะ`, `อ่านหลักฐาน`, `ดูเครื่องมือ`, `ช่วยเหลือ`) and forwards other operator text to the deployment-owned dispatch route. The API token is held only in the page's memory and is not written to browser storage.

Execution routes are configured only on the server using `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, `IRIS_SECONDARY_ROUTE`, and optional `IRIS_MAX_ATTEMPTS`. The `/run` and `/command` APIs reject caller-supplied route definitions. Dispatch fails closed until both server-owned routes are configured.

## Web console

The static operator console lives in `web/` and is published through GitHub Pages by `.github/workflows/pages.yml` after compile and test gates pass.

- Expected URL: https://prasong-me.github.io/iris-core-runtime/
- Runtime API URL: enter the deployed HTTPS API origin in the console.
- The Bearer token is entered at runtime and is never stored in browser storage or committed to GitHub.
- The API allows the GitHub Pages origin by default. Set `IRIS_CORS_ORIGINS` for a custom domain.

## Render deployment

- **Status:** Render deployment is live.
- **Public Runtime API:** https://iris-core-runtime.onrender.com
- **Render Service:** `iris-core-runtime`
- **Render Service ID:** `srv-dcerqtetlv9c73bg6ik0`
- **Deployed branch:** `main`
- **Runtime:** Python
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python -m uvicorn iris_core_runtime.api:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`
- **Secret configuration:** `IRIS_API_TOKEN` is configured in Render. Its value is intentionally not recorded in this repository.

### Live HTTP smoke tests

| Request | Result | Evidence |
|---|---|---|
| `GET /health` | **HTTP 200** — `{"status":"ok"}` | Historical smoke-test result; recheck after each deploy. |
| `POST /run` without an Authorization token | **Expected HTTP 401** — `Invalid or missing bearer token` | Route policy is implemented; live request must be tested separately. |

## OpenAI Agents SDK execution

The optional AI execution path uses `openai-agents==0.27.0` with `Agent`, `Runner`, and `RunConfig`. The SDK uses the OpenAI Responses model path by default.

- `OPENAI_API_KEY` and `IRIS_OPENAI_MODEL` must be configured on the server; the endpoint fails closed when either is missing.
- `POST /ai/run` is protected by the existing operator Bearer authentication.
- The default tool surface is read-only (`iris_state`). A caller must explicitly set `allow_dispatch=true` to expose the single-dispatch tool for that run.
- Dispatch still uses `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, and `IRIS_SECONDARY_ROUTE` from the deployment. The model cannot supply route definitions, commands, credentials, or a second dispatch.
- OpenAI tracing records a trace ID and non-sensitive correlation metadata; `trace_include_sensitive_data=False` prevents prompt/tool content from being included in traces.
- The final response content is returned to the caller; the ledger stores only its SHA-256 hash and length. The run is reported as evidence-verified only after ledger read-back succeeds. Task execution status remains separate and is not inferred from model completion.
- IRIS Ledger remains the durable source of truth. No local SQLite session is treated as authoritative memory.

## AI behavior and data integrity intelligence

The runtime includes a read-only-by-default evidence inspection unit:
- `POST /behavior/{scope_id}/events` records a raw AI activity observation and a separate deterministic analysis entry.
- `GET /behavior/{scope_id}/report` verifies the hash chain and summarizes findings.
- MCP tools: `iris_behavior_record`, `iris_behavior_report`.

Checks include success claims without execution proof, executed-but-unverified actions, unauthorized mutations/data access, missing input/output provenance, stale context, handoffs without receipts, excessive loops, output mismatches, and tool errors. An AI's declaration is not treated as proof.

## Engineering news collection

- `POST /news/{scope_id}/collect` fetches allowlisted RSS/Atom sources.
- `GET /news/{scope_id}` reads source-attributed items and verifies the evidence ledger.
- MCP tools: `iris_news_collect`, `iris_news_read`.

Initial sources: Cloudflare Blog, The Register On-Prem, and arXiv feeds for data networks, distributed systems, and software engineering. Each item stores source, feed URL, title, original URL, publication date, summary, collection time, and a stable deduplication key in the append-only evidence ledger. The deployed Supabase autonomous Worker schedules collection every five minutes; the HTTP/MCP collection tools remain available for explicit runs.

## Intelligence API authentication

All behavior and news endpoints require the existing operator Bearer token. Event payloads are treated as untrusted data. The collector only requests the fixed HTTPS feed allowlist; feed content is never executed.

## Autonomous execution and recovery

The live autonomous Worker is deployed as Supabase Edge Function `iris-autonomous-worker` (active version 3), invoked by the active Cron job `iris-autonomous-worker-every-five-minutes` on `*/5 * * * *`.

- The deployed Edge Worker processes allowlisted `news_collect` and `ledger_verify` jobs.
- Job claims, run records, results, and append-only evidence are stored in Supabase.
- Recovery uses bounded attempts and worker leases; expired or retryable work is returned to recovery states rather than silently discarded.
- The live Runtime Gateway is Supabase Edge Function `iris-runtime-gateway` (active version 1). It exposes authenticated health, ledger append/read, and summary write/read operations.
- Render and Vercel use `IRIS_STORAGE_BACKEND=supabase_http` and the Gateway URL. Both must also have `IRIS_SUPABASE_GATEWAY_TOKEN` configured; without it, the adapter fails closed and never falls back to local files.
- `iris_core_runtime/autonomous.py` remains an optional PostgreSQL-backed worker implementation in this repository. It is not the currently deployed Supabase Edge Worker.

### Deployment environment

Required for the deployed Runtime:
- `IRIS_API_TOKEN` — operator API authentication.
- `IRIS_STORAGE_BACKEND=supabase_http`.
- `CK_STORAGE_BACKEND=supabase_http` for Production Render CK checkpoints; development and Vercel Drive retain `local_jsonl`. This setting is independent from the IRIS evidence/summary backend.
- `IRIS_SUPABASE_GATEWAY_URL`.
- `IRIS_SUPABASE_GATEWAY_TOKEN` — manually supplied secret from Supabase Vault.

Optional OpenAI execution:
- `OPENAI_API_KEY` — manually supplied secret.
- `IRIS_OPENAI_MODEL` — explicit model identifier supported by the OpenAI API.

Optional autonomous dispatch:
- `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, and `IRIS_SECONDARY_ROUTE` — server-owned route definitions. Dispatch remains blocked until both routes are configured.

Never place secret values in source control, deployment manifests, logs, or chat. The current platform-specific presence/absence of these keys is tracked in `docs/PLATFORM-INTEGRATION-CHECKLIST.md`.

## Continuity Kernel integration

The seven-layer Continuity Kernel is integrated as a namespaced application in the same FastAPI host:

- CK status and tool catalog: `/continuity/health` and `/continuity/tools`.
- CK MCP endpoint: `/continuity/mcp`.
- Existing `ck_checkpoints` can recover an owner checkpoint by exact receipt or a known `work_id` (for example an original GitHub Actions work identity) within the selected authorized scope. This uses one complete verified owner snapshot, returns a unique recorded result or an explicit missing/ambiguous outcome, and never dispatches or authorizes retry. An absent record does not establish that an operation never executed. Existing receipt and recent-window behavior are unchanged.
- Existing IRIS routes, `/mcp`, and the IRIS tool catalog remain unchanged.
- CK uses the existing IRIS server-owned tool handlers through explicit adapters and keeps its own append-only checkpoint chain under the runtime workspace.
- Mutating capabilities are disabled by default (`CK_MUTATIONS_ENABLED=false`) and also require per-request authorization. The current independent-verifier adapter is intentionally unconfigured, so CK does not claim `COMPLETED_VERIFIED`.

See [docs/CONTINUITY-KERNEL-INTEGRATION.md](docs/CONTINUITY-KERNEL-INTEGRATION.md) for the integration boundary and current limitations.

