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
