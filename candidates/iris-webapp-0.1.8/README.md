# IRIS Unified Foundation

A new unified Web App + Python Core Runtime foundation built from the existing command-adapter integration source, preserving the v0.2 HTTP and `run_task` compatibility boundary.

## Local run

```bash
python -m venv .venv
# activate the environment
pip install -e ".[dev]"
uvicorn iris.api:app --reload
```

Open `http://127.0.0.1:8000/` for the Web App. The existing API remains available at `/health`, `/v1/capabilities`, `/v1/tasks`, and `/v1/evidence`. The AWPIC workflow is exposed at `/v1/awpic/packages` (create/list/detail/assign/checklist).

## AWPIC work packages

The Web App includes an AWPIC view for recipient-specific instructions, scope, exclusions, expected outputs, acceptance criteria, and uniquely identified checklist items. Package revisions are append-only. Assignment is recorded as `ASSIGNED` / `NOT_SENT`; no external AI dispatch is claimed until a real adapter is connected. See `docs/AWPIC_CONTRACT.md`.

## Task terminal and saved log

The existing task page includes a command terminal backed by the `run_command` skill and a task log read from `/v1/evidence`. The terminal runs one executable with a JSON array of arguments in a per-task workspace. It displays stdout, stderr, exit code, Task ID, and Evidence ID. It is a command runner, not an interactive shell or PTY.

To enable the command runner on a trusted host, configure both server-side values before starting the existing API:

```bash
export IRIS_ADMIN_PERMISSIONS='execute,execute_command'
export IRIS_COMMAND_ALLOWLIST='pwd,printf'
```

Choose the executable names for that host. The browser cannot grant itself command permission. Command output and the task lifecycle are recorded in the existing Evidence Store. A nonzero exit code or timeout is recorded as `failed` while retaining stdout and stderr. The UI reloads the saved task log after a new session.

## Test

```bash
python -m pytest -q
```

## Current status

This is a local foundation package, not an installed or deployed service. See `docs/compatibility/LEGACY_COMPATIBILITY_MATRIX.md` for the exact legacy support boundary and remaining gaps.

## Authentication configuration (required outside tests)

Set these environment variables before starting the API:

```bash
export IRIS_AUTH_PASSWORD='use-a-long-unique-password-at-least-12-characters'
export IRIS_AUTH_SECRET='use-a-unique-random-secret-at-least-32-characters-long'
export IRIS_ADMIN_PERMISSIONS='execute'
export IRIS_COOKIE_SECURE='0'  # local HTTP only; set to 1 behind HTTPS
uvicorn iris.api:app --host 127.0.0.1 --port 8000
```

Generate a signing secret with `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
Use HTTPS and `IRIS_COOKIE_SECURE=1` in hosted environments. The default is fail-closed: `/v1/*` returns HTTP 503 until the password and signing secret are configured. `IRIS_ADMIN_PERMISSIONS` is the server-side permission grant; values supplied by the browser are ignored for authorization. Do not expose the service directly to the public internet without a TLS-terminating reverse proxy, login rate limiting, and operational monitoring. This release provides a single administrator identity, not multi-user account management or password recovery.
