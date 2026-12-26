# Continuity Kernel integration

## Current implementation boundary

Continuity Kernel is integrated into the existing IRIS Core Runtime host as a separately namespaced application. The existing `iris_core_runtime/` package, IRIS HTTP paths, IRIS MCP endpoint, IRIS tool catalog, dispatch, OAuth store, and evidence ledger remain the owners of their existing behavior.

- IRIS API and MCP remain at their existing paths, including `/mcp`.
- CK HTTP and MCP surfaces are mounted below `/continuity`, including `/continuity/mcp`.
- CK has its own seven-layer orchestration package under `continuity_kernel/`.
- CK discovers and invokes the existing server-owned IRIS ToolSpec handlers through explicit host adapters. It does not create a second copy of IRIS dispatch. Only an explicit read-only allowlist is treated as non-mutating; new or unknown IRIS tools default to mutating.
- Mutating IRIS tools are blocked unless the request contains the explicit boolean `authorized: true` **and** the server-side `CK_MUTATIONS_ENABLED=true` policy is enabled. The server policy defaults to disabled, so a caller cannot enable writes merely by setting a request field.
- CK checkpoints are stored separately under `IRIS_RUNTIME_WORKSPACE/continuity-kernel/checkpoints.jsonl`; they are not written to IRIS evidence tables or summary tables.
- The CK checkpoint ledger is append-only and hash chained.
- CK intentionally reports `EXECUTED_UNVERIFIED` until a separate independent verifier is connected. It does not treat its own execution result as independent proof.

## Current limitations

1. The checkpoint file uses the host's local filesystem. Durability across Render restarts depends on a persistent disk or a future dedicated CK state adapter.
2. The existing IRIS OAuth bearer verification is reused for this first integrated host surface. A separate CK audience/scope policy is not yet implemented.
3. The local mutation gate is a deployment policy, not a human-approval identity system. Production writes must remain disabled until a trustworthy approval adapter is connected.
4. The independent verification service is deliberately unconfigured. Successful handler execution is not reported as verified completion.
5. This branch contains source changes only. It has not been merged, deployed, or tested against the live Render service.

## Verification

Run:

```sh
python -m compileall -q iris_core_runtime continuity_kernel
pytest -q tests
```
