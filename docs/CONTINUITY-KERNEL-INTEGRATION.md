# Continuity Kernel integration

## Current implementation boundary

Continuity Kernel is integrated into the existing IRIS Core Runtime host as a separately namespaced application. The existing `iris_core_runtime/` package, IRIS HTTP paths, IRIS MCP endpoint, IRIS tool catalog, dispatch, OAuth store, and evidence ledger remain the owners of their existing behavior.

- IRIS API and MCP remain at their existing paths, including `/mcp`.
- CK HTTP and MCP surfaces are mounted below `/continuity`, including `/continuity/mcp`.
- CK has its own seven-layer orchestration package under `continuity_kernel/`.
- CK discovers and invokes the existing server-owned IRIS ToolSpec handlers through explicit host adapters. It does not create a second copy of IRIS dispatch. Only an explicit read-only allowlist is treated as non-mutating; new or unknown IRIS tools default to mutating.
- Mutating IRIS tools are blocked unless the request contains the explicit boolean `authorized: true` **and** the server-side `CK_MUTATIONS_ENABLED=true` policy is enabled. The server policy defaults to disabled, so a caller cannot enable writes merely by setting a request field.
- CK checkpoints are stored independently from IRIS evidence and summary data. `CK_STORAGE_BACKEND=local_jsonl` keeps the existing `IRIS_RUNTIME_WORKSPACE/continuity-kernel/checkpoints.jsonl` file for development and persistent Vercel Drive; `CK_STORAGE_BACKEND=supabase_http` uses the existing Runtime Gateway and the dedicated `ck_checkpoints` table for Production Render. This selector is independent of `IRIS_STORAGE_BACKEND`.
- The CK checkpoint ledger is append-only and hash chained.
- CK intentionally reports `EXECUTED_UNVERIFIED` until a separate independent verifier is connected. It does not treat its own execution result as independent proof.

## Current limitations

1. The existing Production CK Gateway and dedicated checkpoint table/RPC are the durability owners. Do not recreate the migration or substitute another ledger. Deployment and authenticated read-back are separate acceptance evidence.
2. The existing IRIS OAuth bearer verification is reused for this first integrated host surface. A separate CK audience/scope policy is not yet implemented.
3. The local mutation gate is a deployment policy, not a human-approval identity system. Production writes must remain disabled until a trustworthy approval adapter is connected.
4. The independent verification service is deliberately unconfigured. Successful handler execution is not reported as verified completion.
5. Native iOS interoperability, independent verification, and production deployment/read-back must be established through their own runtime evidence, not inferred from CI.

## Verification

Run:

```sh
python -m compileall -q iris_core_runtime continuity_kernel
pytest -q tests
node tests/test_gateway_pagination.mjs
```


## CK durability implementation (review package)

- The existing `iris-runtime-gateway` function now has a separate `/ck-checkpoints/{scope}` resource. It reuses the existing `x-iris-runtime-token` validation and does not route CK writes through `/ledger` or `/summary`.
- `ck_checkpoints` stores `scope_id`, `sequence`, `created_at`, `previous_hash`, `checkpoint`, and `entry_hash`. The existing `public.iris_canonical_json` and SHA-256 implementation are reused; `ck_append_checkpoint` serializes appends per scope.
- Gateway reads verify the complete sequence and SHA-256 hash chain inside PostgreSQL using the same canonical JSON function as the atomic append RPC. The Python adapter validates the returned full sequence, previous-hash linkage, count, and head after every read, including after a process restart.
- `CK_STORAGE_BACKEND` defaults to `local_jsonl`; Render source configuration selects `supabase_http`. Missing Gateway credentials fail closed via the existing `SupabaseHttpClient`. No secret value is stored in source or emitted in logs.
- A handoff references the owner receipt (Work ID, scope, sequence, hash). A subsequent read resolves that exact record from a complete verified CK chain; latest-window lookup and an AI-generated result alone are not evidence. The action result recorded by Storage must match the handoff.
- The IRIS Gateway verifies an anchored scoped count/head with keyset pagination and fails closed when records are missing, out of scope, or exceed the existing verification bound. Each read declares returned count and completeness; a bounded recent window is not interchangeable with the full chain.
- The existing OAuth and mutation policy are retained; nested IRIS tool arguments cannot substitute a different scope. A separate CK audience/scope authority and independent verifier remain unproven.
