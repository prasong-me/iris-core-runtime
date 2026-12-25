# IRIS event runtime extension v1

This extends the existing `iris-core-runtime` repository rather than creating a second service. The existing 14-tool catalog, `/command`, Controller dispatch, Supabase worker, evidence ledger, OAuth transport and prior jobs remain unchanged when `IRIS_EVENT_RUNTIME_ENABLED` is not `true`. No live deployment or production acceptance is asserted.

## Two execution structures, one event/receipt contract

- Native ChatGPT / authenticated client: discover `iris_event_*`; submit the user command with a stable job ID; consume only each pending host request; return real output correlated to the request; receive the final artifact.
- Backend: the server-owned registry binds events to identified node versions and source SHA-256; one local module per node; one job-scoped `LOGBOOK.sqlite3` contains transactional state, chained events and host receipts. A restart reopens the same job; a duplicate receipt is idempotent and conflicting reuse fails.
- Host bridge: the request contains scope, job, payload, node, version, request ID and input hash. `iris_event_digest` computes the actual output hash; submit all fields in `iris_event_receipt`. Authenticated host attestation and output formatting do not independently prove the model's factual claims or external action.
- State / loopback: completed artifact includes only the validated format and receipt trail, and returns `RETURN_TO_EXISTING_QUEUE`. This is a handoff response to the existing queue consumer, not proof that the deployed Supabase worker automatically consumes this result. No new production queue is created. `iris_event_persist` can append the verified-format result into the existing configured scope ledger after explicit `IRIS_EVENT_LEDGER_WRITE_ENABLED=true`. It verifies exact readback and rejects ambiguous receipts or duplicates that cannot be reconciled. It does not itself change the existing queue status. `iris_event_enqueue` optionally uses the same existing `iris_autonomous_jobs` table and existing Python `AutonomousWorker`. The candidate migration restricts the existing Edge RPC to the two types it currently supports, preventing it from claiming event jobs. The worker parks WAITING_HOST as recovery_pending with infinite run_at, without completing or retrying the external action. A correlated terminal receipt wakes only that existing held job; the worker verifies persistence and marks it succeeded. Recovery requires explicit reconciliation. Queue enable is gated on real migration readback, existing database access, matching durable workspace and allowed scope. The migration has not been applied or live-tested.

## Enable only in an authorized durable workspace

The extension is disabled by default. Explicitly authorize the selected scopes via `IRIS_EVENT_ALLOWED_SCOPES` (comma-separated) and `IRIS_EVENT_RUNTIME_ENABLED=true`. The operator must present the existing API token with `IRIS_EVENT_STATIC_OPERATOR_ENABLED=true`, or be an explicitly approved OAuth client ID in `IRIS_EVENT_OAUTH_CLIENT_IDS`; older signed tokens lacking client identity must reauthorize. No new token is generated. An ephemeral Vercel filesystem is rejected; Render requires an explicitly verified persistent workspace and `IRIS_EVENT_DURABLE_WORKSPACE=true`. Set the existing `IRIS_RUNTIME_WORKSPACE` to the durable path before enabling. Do not enable with an ephemeral mount. SQLite is local to this workspace and not a replacement for the existing Supabase evidence ledger. Cross-instance durable storage, the real ChatGPT installed Skill/Plugin binding, and the existing autonomous queue consumer need live acceptance before saying the whole network is operational.

The web console `event.html` calls the same `/mcp` catalog and endpoints; it does not call a paid model API or store credentials. The host may perform the registered read-only runtime-state action and submit actual result. For model requests, only the returned stage context is submitted to a model in the authorized host. Submit the actual answer JSON, not an assumed result. `semantic_verified=false` remains explicit.

### Registered starting workflows
`command-analysis.v1`: intake → model host request → verify format/correlation → record → deliver → loopback.
`runtime-state-analysis.v1`: intake → registered read-only `iris_state` host request → model host request → verify → record → deliver → loopback.
`runtime-state-analysis.v2`: source-ready fans out into the independent provenance node and the host model request. Provenance finishes without waiting for model and the join opens only after both registered events; then verification receives the joint input. Each stage has its own module and identity; routing uses event type, not a model-generated path. Separate jobs can advance without sharing a filesystem lock. The fan-out/join is explicitly registered; unrestricted arbitrary or nested subnetworks are not claimed.

### Recovery
On an invalid result or reported host error, the job remains in `RECOVERY_REQUIRED` with a durable checkpoint; no automatic retry that could repeat an external action. Re-reading or advancing a waiting job never resubmits a host call. Exact receipt replay returns the current state, conflicting replay is rejected. Registered `iris_event_recover` requires the exact RECOVERY_REQUIRED checkpoint and permits only the registered read-only source/model node recoveries; external ambiguous writes are not retried. The original stage input, job and payload ID remain fixed and each retry receives a new request ID. The original receipt is retained. No invented transition is applied. Optional explicit `payload_id` is preserved throughout.

Native CLI compatibility: `python3 scripts/run.py --describe-workflow command-analysis.v1` emits the actual registry with script paths and SHA. Invoke `python3 scripts/run.py --registry REGISTRY.json --job JOB.json --state-dir <scope>/event-jobs/<job_id>` with the exact registered workflow and authorized job fields (`job_id`, `scope_id`, `workflow_id`, `command`, optional `payload_id`); add `--host-receipt RECEIPT.json` only for an actual receipt. Exact checkpoint recovery uses `--recover-checkpoint`. The CLI and MCP path share the same per-job Logbook and reject mismatched paths/registry. This adapter does not silently reinterpret a legacy executable registry or modify the installed native Skill.

### Existing Resume and Gateway fixes
The Resume reader pins one immutable source commit, verifies Git blob identity, performs GET-only requests, classifies rate-limit and permission errors, reuses cache only after 304, and passes the reconstructed context bundle and commit to explicitly authorized dispatch. Gateway config fails closed if only one half is present, and upstream errors do not emit URL/token content. These are new changes on the current baseline, not imported copies of earlier missing patch files.

### Knowledge source analysis (candidate binding)

`knowledge-source-analysis.v1` binds three distinct responsibilities to the existing canonical Resume tools:
* `iris.knowledge.search` → `resume_locate` (query up to 500 characters).
* `iris.knowledge.read` → `resume_reconstruct` with exact indexed paths, pinned commit and `sources_only=true`.
* `iris.knowledge.resume` → local stage-context projection. No unrelated index, ledger or previous conversation is injected into the model.

Path selection is deterministic: only explicit indexed paths on matching lines, maximum two. Empty or ambiguous selection requires recovery input rather than reading every file. The receipt validates the pinned index blob and exact selected paths, and reports truncated source content explicitly. The existing broad reconstruction operation and previously registered workflow definitions remain unchanged. Each node has its own source identity and script hash; model output remains host-attested and format-verified only. These are runtime candidate bindings for search/read/resume, not evidence that the installed ChatGPT Skills invoke them or that production is deployed.

### Scoped report artifact workflow (candidate)

Choose `report-artifact.v1` or `knowledge-artifact.v1` explicitly. The latter retains the bounded, pinned knowledge source stages. After model receipt and format verification, separate Build, Record Prepare, Write, Readback, Static Preview Check and Deliver nodes create a single escaped HTML report under the same job directory. This build is deliberately a report artifact, not an arbitrary code executor, repository editor or deployment tool. Record preparation is not persistence. The writer creates a content-addressed target, refuses to overwrite, and returns a write-attempt receipt. A different readback node independently opens the recorded target and verifies version, size and bytes before delivery. Missing, changed or mismatched readback keeps the job in recovery; no fabricated success. Delivery includes original job/scope/payload IDs, actual final checkpoint and shared Logbook reference.

The authenticated `iris_event_preview` tool only retrieves the exact completed report after another readback. The Event Workspace renders it in a sandboxed iframe; static preview checking is not independent visual verification. No publishing route is registered or enabled; semantic and production acceptance remain unverified. No user-specified arbitrary paths, scripts, remote service calls, additional logbooks or secret fields are accepted.

### Optional PostgreSQL continuity candidate (not activated)

The existing PostgreSQL backend can be used for the same authoritative job Logbook by setting `IRIS_EVENT_LOGBOOK_BACKEND=postgres` after explicit deployment approval. The default remains SQLite; the hosted SQLite gate still requires a verified durable workspace. This mode requires the existing configured `DATABASE_URL` and separately reviewed/applied candidate DDL in `docs/sql/event-logbook-postgres-candidate.sql`. It is intentionally not a migration in the automatic migration directory. No Data API exposure or client grants are needed (see [Supabase API security](https://supabase.com/docs/guides/api/securing-your-api)). A backend connection must be separately authorized; do not create credentials or expose the non-public schema. A PostgreSQL transport failure, missing table/config, bad snapshot SHA or version mismatch fails closed. An existing local SQLite job without a corresponding PostgreSQL row requires an explicit migration; it is never silently restarted.

One PostgreSQL row per scope/job holds a bounded, hash-verified transactional SQLite snapshot including the event chain, receipts, checkpoint, and exact immutable report bytes. An advisory transaction lock plus row/revision check serializes operations. SQLite runs in memory; an exclusive temporary staging directory contains only hash-verified artifact bytes during a transaction and is removed after completion. The fresh instance restores the exact bytes from the authoritative database, not a previous local directory. Database write/readback occurs before acknowledgement. The existing evidence Ledger remains separate and must be a durable backend when PostgreSQL mode is enabled; a Ledger metadata append alone is not proof of artifact survival.

The test suite uses a transactional transport fixture and an isolated real PostgreSQL single-user SQL test that stores the exact snapshot, exits, restarts an isolated process, reads the exact snapshot back, and reconstructs the same job/payload and HTML report bytes through a fresh runner. This does not demonstrate a production database/psycopg network connection. No production restart, migration, permission, deployment or paid resource was performed.

### Installed role mapping (candidate, not an installed-Skill binding)

| Installed role | Runtime candidate and acceptance boundary |
|---|---|
| iris-project-intake | `iris.intake`; validated command, same identifiers |
| iris-queue | Existing queue adapter, explicit registered workflow; isolated SQL gate, production unverified |
| iris-search | `iris.knowledge.search`; canonical index only |
| iris-read | `iris.knowledge.read`, `iris.artifact.readback`; pinned paths / actual report bytes |
| iris-resume | `iris.knowledge.resume`, runner same-checkpoint recovery; staged context |
| iris-build | `iris.artifact.build`; scoped safe report only, not general code execution |
| iris-verify | `iris.verify` / join verifier and artifact readback checks; semantic acceptance not implied |
| iris-record | `iris.record` and `iris.artifact.prepare`; central Logbook records events |
| iris-write | `iris.artifact.write`; immutable target, independent read-back, no overwrite |
| iris-loopback | `iris.loopback`; return to existing queue, not a new job |
| iris-web-render | `iris.artifact.render` and scoped preview tool; static/sandbox fixture, no independent visual acceptance |
| iris-web-publish | NOT AUTHORIZED; no execution route or deployment enabled |
| iris-project-deliver | `iris.artifact.deliver`; exact report manifest, previous role evidence and job IDs |

Role mapping does not claim every installed Skill can call these candidates in ChatGPT Native. Live MCP discovery, existing queue/worker integration, actual durable transport, and explicit publishing authority remain necessary before declaring production acceptance.
