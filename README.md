# IRIS Core Runtime

A fail-closed two-tier dispatcher with concrete command, HTTPS JSON, and Python callable route adapters; path-jail enforcement; `fcntl.flock` serialization; and an append-only SHA-256 evidence chain.

## Safety contract
- `two_tier_mode` must be explicitly `True` and both primary and secondary routes must be configured.
- Each route is attempted no more than `max_attempts_on_route` times.
- Evidence IDs are reserved before route side effects; duplicate IDs are rejected under a file lock.
- Route adapters are real executors, not `ROUTE_1..3` mocks. Command execution does not use a shell; HTTP requires HTTPS.
- All runtime-owned paths are resolved inside the workspace jail.

## Tests

Run `pytest -q src` for API tests and `pytest -q tests` for core runtime tests. The API tests use the canonical root-level `iris_core_runtime` package.

## Web console

The static operator console lives in `web/` and is published through GitHub Pages by `.github/workflows/pages.yml` after compile and test gates pass.

- Expected URL: https://prasong-me.github.io/iris-core-runtime/
- Runtime API URL: enter the deployed HTTPS API origin in the console.
- The Bearer token is entered at runtime and is never stored in browser storage or committed to GitHub.
- The API allows the GitHub Pages origin by default. Set `IRIS_CORS_ORIGINS` for a custom domain.

## Render deployment

Render deployment is **pending Blueprint connection/synchronization** from the repository's root-level `render.yaml`.

- Blueprint configuration: `render.yaml`
- Service name: `iris-core-runtime`
- Runtime: Python
- Branch: `main`
- Build Command: `pip install -r requirements.txt`
- Start Command: `python -m uvicorn iris_core_runtime.api:app --host 0.0.0.0 --port $PORT`
- Health Check Path: `/health`
- Environment Variable: `IRIS_API_TOKEN` (`sync: false`; configure the secret directly in Render)

A public Render URL has **not yet been confirmed**. No production API deployment or live HTTP smoke-test result is asserted until the Blueprint is connected, the service is deployed, and the live endpoint is checked.


## Persistent user context MCP

See [docs/PERSISTENT_USER_CONTEXT_MCP.md](docs/PERSISTENT_USER_CONTEXT_MCP.md) for the PostgreSQL-backed context service and [docs/IRIS_KNOWLEDGE_WORKFLOW_RUNTIME.md](docs/IRIS_KNOWLEDGE_WORKFLOW_RUNTIME.md) for the recovered five-layer architecture, sourced FLOW_2 eight-step workflow, versioned workflow engine, environment variables, and ChatGPT connection limits.

PostgreSQL restart persistence is exercised in CI using an ephemeral PostgreSQL service; production uses the configured managed `DATABASE_URL`.
