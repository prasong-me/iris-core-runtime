# IRIS Core Runtime

A fail-closed two-tier dispatcher with concrete command, HTTPS JSON, and Python callable route adapters; path-jail enforcement; `fcntl.flock` serialization; and an append-only SHA-256 evidence chain.

## Safety contract
- `two_tier_mode` must be explicitly `True` and both primary and secondary routes must be configured.
- Each route is attempted no more than `max_attempts_on_route` times.
- Evidence IDs are reserved before route side effects; duplicate IDs are rejected under a file lock.
- Route adapters are real executors, not `ROUTE_1..3` mocks. Command execution does not use a shell; HTTP requires HTTPS.
- All runtime-owned paths are resolved inside the workspace jail.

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
- **Public Runtime API:** https://iris-core-runtime.vercel.app
- **Render Service:** `iris-core-runtime`
- **Render Service ID:** `srv-dcerqtetlv9c73bg6ik0`
- **Deployed branch:** `main`
- **Deploy ID:** `dep-dcerqu6tlv9c73bg6k20`
- **Deployed commit:** `e6f6acc73abdb7ceb99f0ea7b18a133c3790cbe3`
- **Runtime:** Python
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `python -m uvicorn iris_core_runtime.api:app --host 0.0.0.0 --port $PORT`
- **Health Check Path configured in Render:** Not configured in the service settings (the live `/health` endpoint itself responds successfully).
- **Secret configuration:** `IRIS_API_TOKEN` is configured in Render. Its value is intentionally not recorded in this repository.

### Live HTTP smoke tests

| Request | Result | Evidence |
|---|---|---|
| `GET /health` | **HTTP 200** — `{"status":"ok"}` | Executed against the public Render URL after deployment. |
| `POST /run` without an Authorization token | **Expected HTTP 401** — `Invalid or missing bearer token` | The API's `require_bearer` dependency enforces this response. A live POST request was not executed in this verification run because no available outbound HTTP POST test client could complete the request. |

The `POST /run` behavior is implemented in `iris_core_runtime/api.py`: the route depends on `require_bearer`, which raises HTTP 401 when the Bearer token is missing or invalid (provided `IRIS_API_TOKEN` is configured). The Render environment-variable key is present; the secret value is not exposed here.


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

Initial sources: Cloudflare Blog, The Register Data Centre, and arXiv feeds for data networks, distributed systems, and software engineering. Each item stores source, feed URL, title, original URL, publication date, summary, collection time, and a stable deduplication key in the append-only evidence ledger. Collection is invoked explicitly; no unattended schedule is claimed until a scheduler and its credentials are configured.

## Intelligence API authentication

All behavior and news endpoints require the existing operator Bearer token. Event payloads are treated as untrusted data. The collector only requests the fixed HTTPS feed allowlist; feed content is never executed.


## Autonomous execution

The repository includes a durable PostgreSQL-backed queue and a bounded worker:

- `iris_core_runtime/autonomous.py` creates recurring `news_collect` and `ledger_verify` jobs, claims work with `FOR UPDATE SKIP LOCKED`, processes up to five jobs per invocation, retries failures up to three times, and recovers stale worker leases after ten minutes.
- `.github/workflows/autonomous-worker.yml` invokes the worker every five minutes and supports manual dispatch.
- `public.iris_autonomous_jobs` is provisioned by the Supabase migration `iris_autonomous_jobs_queue`.
- The worker only executes built-in allowlisted job types; arbitrary shell commands or caller-supplied code are not accepted.

### Required one-time secret configuration

1. Add GitHub Actions repository secret `IRIS_DATABASE_URL` with the Supabase PostgreSQL connection string (use the project's connection string and password; never commit it).
2. Add the same connection string to Render service `iris-core-runtime` as environment variable `DATABASE_URL`.
3. Set Render `IRIS_STORAGE_BACKEND=postgres` so API reads/writes and the autonomous worker use the same durable ledger.
4. Confirm the GitHub Actions workflow run completes successfully, then verify new entries in `public.iris_evidence_ledger` and job states in `public.iris_autonomous_jobs`.

The scheduled worker is not considered operational until the secret is configured and a scheduled or manual workflow run is observed succeeding. GitHub scheduled workflows can be delayed by GitHub; they are periodic best-effort scheduling, not a hard real-time guarantee.
