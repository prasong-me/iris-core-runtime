# IRIS Core Runtime

A fail-closed two-tier dispatcher with concrete command, HTTPS JSON, and Python callable route adapters; path-jail enforcement; `fcntl.flock` serialization; and an append-only SHA-256 evidence chain.

## Safety contract
- `two_tier_mode` must be explicitly `True` and both primary and secondary routes must be configured.
- Each route is attempted no more than `max_attempts_on_route` times.
- Evidence IDs are reserved before route side effects; duplicate IDs are rejected under a file lock.
- Route adapters are real executors, not `ROUTE_1..3` mocks. Command execution does not use a shell; HTTP requires HTTPS.
- All runtime-owned paths are resolved inside the workspace jail.

## Tests

Run `pytest -q tests`.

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

