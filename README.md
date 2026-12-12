# IRIS Core Runtime

A fail-closed two-tier dispatcher with concrete command, HTTPS JSON, and Python callable route adapters; path-jail enforcement; `fcntl.flock` serialization; and an append-only SHA-256 evidence chain.

## Safety contract
- `two_tier_mode` must be explicitly `True` and both primary and secondary routes must be configured.
- Each route is attempted no more than `max_attempts_on_route` times.
- Evidence IDs are reserved before route side effects; duplicate IDs are rejected under a file lock.
- Route adapters are real executors, not `ROUTE_1..3` mocks. Command execution does not use a shell; HTTP requires HTTPS.
- All runtime-owned paths are resolved inside the workspace jail.

## Tests
Run `pytest -q src` from the workspace root. No archive or bundle operation is implemented.

## Render deployment and connection checks

Declared Render service URL for `prasong-me/iris-core-runtime`:

```sh
export RENDER_URL="https://<your-service>.onrender.com"
```

The value above is recorded exactly as supplied by the service owner. If `<your-service>` is still a placeholder in the actual deployment, replace it with the assigned Render service hostname before running the checks.

Render service settings:

- Build Command: `pip install -r requirements.txt`
- Start Command: `PYTHONPATH=src uvicorn iris_core_runtime.api:app --host 0.0.0.0 --port $PORT`
- Environment Variable: `IRIS_API_TOKEN` (set the secret directly in the Render dashboard; do not commit its value)

Set `IRIS_API_TOKEN` in the local shell without putting the secret in this repository, then run:

```sh
# 1) Health endpoint: expected HTTP 200
curl -i "$RENDER_URL/health"

# 2) Fail-closed: authenticated request with no runtime config.
# Expected HTTP 400 or 422.
curl -i -X POST "$RENDER_URL/run" \
  -H "Authorization: Bearer $IRIS_API_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{}'

# 3) Authentication: request without a bearer token.
# Expected HTTP 401 or 403.
curl -i -X POST "$RENDER_URL/run" \
  -H "Content-Type: application/json" \
  -d '{}'
```

Reported deployment smoke-test results (user-provided; not independently re-run from this repository update):

- `GET /health`: HTTP 200
- `POST /run` with a bearer token and empty JSON body: HTTP 400/422
- `POST /run` without a bearer token: HTTP 401/403
