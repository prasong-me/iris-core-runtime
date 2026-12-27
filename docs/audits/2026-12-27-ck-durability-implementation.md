# Continuity Kernel durability implementation audit

- Date: 2026-12-27 (UTC+07)
- Repository: `prasong-me/iris-core-runtime`
- Branch: `continuity-kernel/integrated-runtime`
- Base commit: `7c3ba3415181936df508bb485d06b6e0599e3e15`
- Scope: CK checkpoint durability only. No merge, Production deployment, Gateway deployment, migration application, secret change, or mutation-policy change performed.

## Source changes

- `continuity_kernel/state.py`: retains the existing `checkpoints.jsonl` implementation and selects `local_jsonl` or `supabase_http` using `CK_STORAGE_BACKEND`, independent of `IRIS_STORAGE_BACKEND`.
- `continuity_kernel/storage.py`: adds the CK-only Supabase HTTP checkpoint adapter, reusing `SupabaseHttpClient` from the existing IRIS storage module. It validates the complete returned sequence/hash chain on read.
- `continuity_kernel/host.py` and `continuity_kernel/api.py`: pass the scope to the CK store and use the selected backend for CK status/checkpoint reads.
- `supabase/functions/iris-runtime-gateway/index.ts`: adds `/ck-checkpoints/{scope}` GET/POST to the existing authenticated Gateway. Existing `/ledger`, `/summary`, and IRIS `/mcp` paths are not replaced.
- `supabase/migrations/20261227120000_ck_checkpoint_durability.sql`: adds isolated `ck_checkpoints` storage and a scope-serialized append RPC. It does not reference or write `iris_evidence_ledger` or `iris_window_summaries`.
- `continuity_kernel/runtime/backend_bridge.py`: preserves local JSONL for the Vercel Drive runtime. `render.yaml` selects `supabase_http` for Production Render source configuration.
- Tests and integration documentation updated.

## Verification evidence

- `python -m compileall -q iris_core_runtime continuity_kernel`: PASS.
- `pytest -q tests`: PASS (93 tests in the final full run after all source adjustments).
- `git diff --check`: PASS.
- CK restart simulation: append two checkpoints, construct a fresh adapter instance, read the full record set, verify sequence `1,2`, previous-hash linkage, entry hashes, count, and head. PASS against an in-memory Gateway transport.
- Local restart simulation: append two records to the existing `checkpoints.jsonl`, construct a fresh `CheckpointLedger`, read back and verify the complete local chain. PASS.
- CK/IRIS separation: static contract test confirms the new migration uses only `ck_checkpoints` and does not reference `iris_evidence_ledger` or `iris_window_summaries`. PASS.
- IRIS API contract: existing suite covers the unchanged IRIS `/tools` and `/mcp` surfaces and confirms CK tools remain namespaced under `/continuity`. Full suite PASS.
- Lifecycle event continuity: the existing Shell Runtime `events.tsv` implementation was not modified.

## Explicit limits

- The Vercel Sandbox `runtime.env` did not contain `IRIS_SUPABASE_GATEWAY_URL` or `IRIS_SUPABASE_GATEWAY_TOKEN` (only presence was checked; no secret values were read or printed). Therefore a live Supabase Gateway write/read-back could not be run from this sandbox. The remote restart test is a deterministic in-memory Gateway contract simulation, not proof of live Production durability. The production verifier is implemented as ck_verify_checkpoints in the migration so append and read verification use the same PostgreSQL canonicalization and avoid cross-language float serialization drift.
- Deno and Supabase CLI are not installed in this Sandbox, so the Edge Function and SQL migration were not deployed or executed against Supabase.
- Render and Supabase Production were not changed. The branch remains for owner review before any merge or deployment.
