# IRIS event runtime extension v1

This extends the existing `iris-core-runtime` repository rather than creating a second service. The existing 14-tool catalog, `/command`, Controller dispatch, Supabase worker, evidence ledger, OAuth transport and prior jobs remain unchanged when `IRIS_EVENT_RUNTIME_ENABLED` is not `true`. No live deployment or production acceptance is asserted.

## Two execution structures, one event/receipt contract

- Native ChatGPT / authenticated client: discover `iris_event_*`; submit the user command with a stable job ID; consume only each pending host request; return real output correlated to the request; receive the final artifact.
- Backend: the server-owned registry binds events to identified node versions and source SHA-256; one local module per node; one job-scoped `LOGBOOK.sqlite3` contains transactional state, chained events and host receipts. A restart reopens the same job; a duplicate receipt is idempotent and conflicting reuse fails.
- Host bridge: the request contains scope, job, payload, node, version, request ID and input hash. `iris_event_digest` computes the actual output hash; submit all fields in `iris_event_receipt`. Authenticated host attestation and output formatting do not independently prove the model's factual claims or external action.
- State / loopback: completed artifact includes only the validated format and receipt trail, and returns `RETURN_TO_EXISTING_QUEUE`. This is a handoff response to the existing queue consumer, not proof that the deployed Supabase worker automatically consumes this result. No new production queue is created. `iris_event_persist` can append the verified-format result into the existing configured scope ledger after explicit `IRIS_EVENT_LEDGER_WRITE_ENABLED=true`. It verifies exact readback and rejects ambiguous receipts or duplicates that cannot be reconciled. It does not change the existing queue status.

## Enable only in an authorized durable workspace

The extension is disabled by default. Explicitly authorize the selected scopes via `IRIS_EVENT_ALLOWED_SCOPES` (comma-separated) and `IRIS_EVENT_RUNTIME_ENABLED=true`. The operator must present the existing API token with `IRIS_EVENT_STATIC_OPERATOR_ENABLED=true`, or be an explicitly approved OAuth client ID in `IRIS_EVENT_OAUTH_CLIENT_IDS`; older signed tokens lacking client identity must reauthorize. No new token is generated. An ephemeral Vercel filesystem is rejected; Render requires an explicitly verified persistent workspace and `IRIS_EVENT_DURABLE_WORKSPACE=true`. Set the existing `IRIS_RUNTIME_WORKSPACE` to the durable path before enabling. Do not enable with an ephemeral mount. SQLite is local to this workspace and not a replacement for the existing Supabase evidence ledger. Cross-instance durable storage, the real ChatGPT installed Skill/Plugin binding, and the existing autonomous queue consumer need live acceptance before saying the whole network is operational.

The web console `event.html` calls the same `/mcp` catalog and endpoints; it does not call a paid model API or store credentials. The host may perform the registered read-only runtime-state action and submit actual result. For model requests, only the returned stage context is submitted to a model in the authorized host. Submit the actual answer JSON, not an assumed result. `semantic_verified=false` remains explicit.

### Registered starting workflows
`command-analysis.v1`: intake → model host request → verify format/correlation → record → deliver → loopback.
`runtime-state-analysis.v1`: intake → registered read-only `iris_state` host request → model host request → verify → record → deliver → loopback.
Each stage has its own module and identity; routing uses event type, not a model-generated path. Separate jobs can advance without sharing a filesystem lock. The initial registered workflows have one recipient per event; unrestricted graph fan-out, joins and nested subnetworks are not yet claimed.

### Recovery
On an invalid result or reported host error, the job remains in `RECOVERY_REQUIRED` with a durable checkpoint; no automatic retry that could repeat an external action. Re-reading or advancing a waiting job never resubmits a host call. Exact receipt replay returns the current state, conflicting replay is rejected. New recovery routes require registered authority; no invented transition is applied.

### Existing Resume and Gateway fixes
The Resume reader pins one immutable source commit, verifies Git blob identity, performs GET-only requests, classifies rate-limit and permission errors, reuses cache only after 304, and passes the reconstructed context bundle and commit to explicitly authorized dispatch. Gateway config fails closed if only one half is present, and upstream errors do not emit URL/token content. These are new changes on the current baseline, not imported copies of earlier missing patch files.
