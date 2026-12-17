# IRIS Platform Integration Checklist

Audit date: 2026-12-17 (UTC+07)
Evidence vocabulary: OBSERVED / DECLARED / UNKNOWN / BLOCKED.
Execution states: PLANNED / DISPATCHED / EXECUTED / VERIFIED.
Rule: EXECUTED is not VERIFIED; a successful read-back is required.

## 1. OBSERVED — source and platform bindings

| Platform resource | Source repository | Branch / revision | Observed state |
|---|---|---|---|
| Render `iris-core-runtime` | `prasong-me/iris-core-runtime` | `main` | Service config confirms repository and branch; latest observed live deploy at audit time was `c54758889e861fdb638536c220d65d9a4e2b602a`. |
| Vercel `iris-core-runtime` | `prasong-me/iris-core-runtime` | `main` | Production deployment for `c54758889e861fdb638536c220d65d9a4e2b602a` was READY. |
| Vercel `iris-knowledge-api` | `prasong-me/Portable-Memory-Ledger` | `main` | Latest deployment ERROR: configured Root Directory `apps/api` does not exist. |
| Vercel `configuration-web` | `prasong-me/-Configuration-` | `main` | Production deployment READY at commit `d877f368adcd3e8fb17663ce0edd772a37bcdd1f`. |
| Vercel `iris-operator-console` | UNKNOWN | UNKNOWN | Latest deployment READY, but deployment metadata did not include Git source; it was not in the returned Git-linked project list. |
| Replit `IRIS Multi-Agent Control Center` | UNKNOWN | UNKNOWN | Replit Agent returned no reply on two inspection attempts. |
| Replit `IRIS Multi-Agent Control Center (1)` | UNKNOWN | UNKNOWN | Replit Agent returned no reply on two inspection attempts. |

Additional repository observations:
- `prasong-me/iris-core-runtime` contains the FastAPI runtime, storage adapters, autonomous Worker, Runtime Gateway, migrations, and tests.
- `prasong-me/Portable-Memory-Ledger` contains Markdown knowledge, execution-route, and handoff documents. Its current tree has no `apps/api` directory or deployable API source. GitHub Actions returned zero workflow runs for this repository.
- `prasong-me/-Configuration-` contains Android, Apple/Swift runtime, web application, and CI workflow sources; it is a separate product surface from the Python IRIS Core Runtime.

## 2. OBSERVED — database and autonomous Worker

- Supabase project: `IRIS-Continuity-Store`, ref `jxpqkaevlqhddovpvjib`, status `ACTIVE_HEALTHY`.
- Edge Functions: `iris-autonomous-worker` ACTIVE v3; `iris-runtime-gateway` ACTIVE v1.
- Cron job `iris-autonomous-worker-every-five-minutes`: active, schedule `*/5 * * * *`.
- Latest SQL read-back: 72 autonomous jobs, 72 succeeded, 0 pending, 0 failed; 40 runs, 40 succeeded, 0 failed.
- Evidence ledger: 130 rows; 130 non-null evidence IDs; 130 unique evidence IDs; latest row id 130; latest observed head `d3456f65b446c8a7163b80b22077d9672037249b4277f91683eafac9dbae4`.
- Supabase issue checks returned no findings; security, performance, and health checks were complete.
- Earlier authenticated Gateway tests in the same work session returned HTTP 200 for valid token health/ledger/summary operations, HTTP 403 for invalid token, and valid hash-chain verification. These are prior read-back results, not proof that Render currently has the credential.

## 3. OBSERVED — Runtime and Gateway contract

- Runtime source revision deployed before this checklist: `c54758889e861fdb638536c220d65d9a4e2b602a`.
- Runtime CI run 188 and Intelligence Tests run 47 completed successfully for that revision; Vercel status check succeeded.
- Gateway routes: health, append/read ledger, write/read summaries.
- Runtime HTTP adapter sends `x-iris-runtime-token`; the Gateway validates it through `public.iris_validate_runtime_token`.
- Runtime storage adapter supports `file`, `postgres`, `supabase_http`, and `auto`.
- When `supabase_http` is selected without a token, the adapter fails closed with `SUPABASE_HTTP_GATEWAY_CONFIG_REQUIRED`; it does not silently use local files.
- News collection and behavior analysis both use the shared `get_ledger` adapter, so they use the Gateway once configured.

## 4. OBSERVED — Render credential state and fail-closed correction

- Render service id: `srv-dcerqtetlv9c73bg6ik0`.
- Service source: `https://github.com/prasong-me/iris-core-runtime`, branch `main`, auto-deploy on commit.
- Runtime environment key names observed: `IRIS_API_TOKEN`, `IRIS_STORAGE_BACKEND`, `IRIS_SUPABASE_GATEWAY_URL`.
- `IRIS_SUPABASE_GATEWAY_TOKEN` is MISSING. `DATABASE_URL` is also absent.
- Non-secret setting `IRIS_STORAGE_BACKEND` was changed from `auto` to `supabase_http`; deployment `dep-dchu542vcj2c73d8gsk0` reached LIVE on revision `c54758889e861fdb638536c220d65d9a4e2b602a`.
- This is an intentional fail-closed state: DB-backed runtime operations must fail visibly until the token is configured. Do not mark Render-to-Supabase VERIFIED yet.
- Connector transfer of the Vault credential was blocked by the platform safety gate. Do not attempt to bypass that gate or expose the secret in logs/chat. The owner must enter the Vault value directly in Render Dashboard as `IRIS_SUPABASE_GATEWAY_TOKEN`.

## 5. CONFIGURATION CHANGE IN FLIGHT

Commit `6140218af1b6d5424fd5ca4ef73c2509dc24e68d` updates `render.yaml` to declare:
- `IRIS_STORAGE_BACKEND=supabase_http`
- Gateway URL
- `IRIS_SUPABASE_GATEWAY_TOKEN` as a manually supplied secret
- `IRIS_API_TOKEN` as a manually supplied secret

At the time of this audit read-back:
- Vercel Runtime production deployment for this commit was BUILDING.
- GitHub Intelligence Tests run 48 was IN_PROGRESS.
- Render had not yet returned a deployment record for this new commit.
These must be read back before marking the commit fully deployed.

## 6. Five consolidation approaches

1. **Single monorepo:** move Portable Memory Ledger knowledge and handoff documents into a `knowledge/` area in IRIS Core Runtime, implement the knowledge API in the same FastAPI application, and use one CI/deployment path. This is feasible but requires a controlled migration and preserving document provenance/history.
2. **Separate repositories with one runtime API contract:** keep IRIS Core Runtime as the only executable API/Worker and Portable Memory Ledger as the knowledge/specification source; integrate through versioned schemas and ingestion jobs. This is the lowest-risk current architecture.
3. **Git submodule:** embed Portable Memory Ledger as a pinned submodule in the Runtime repository. Preserves history but adds checkout/deploy complexity.
4. **Git subtree:** vendor the knowledge repository into Runtime while retaining upstream synchronization. Simpler deploy, but synchronization and history management need care.
5. **Two independent deployable APIs:** implement a real API in Portable Memory Ledger, correct its Vercel root directory, and keep the two services communicating over an explicit API contract. This is not currently deployable because the API source does not exist in that repository.

**Selected current approach: option 2.** Keep the runtime executable boundary in `iris-core-runtime`; keep Portable Memory Ledger as a separately versioned knowledge/evidence source; connect them through a versioned ingestion/API contract. Consolidate the two Vercel runtime/knowledge deployment responsibilities into the single Runtime service only after knowledge ingestion and read-back tests pass. Do not delete or repoint the existing Knowledge API project before migration evidence exists.

## 7. Execution checklist

### Database and Worker
- [x] Supabase project ACTIVE_HEALTHY.
- [x] Autonomous Worker Edge Function ACTIVE v3.
- [x] Five-minute Cron active.
- [x] Job claim/process/finish/read-back evidenced: 72/72 succeeded.
- [x] Run history evidenced: 40/40 succeeded.
- [x] Append-only ledger has 130 unique evidence IDs.
- [x] Supabase security/performance/health checks complete with no findings.
- [ ] Continue observing subsequent scheduled cycles and preserve append-only evidence.

### Runtime and Render
- [x] Runtime source commit `c547588` deployed LIVE to Render.
- [x] Runtime CI and Intelligence Tests passed for `c547588`.
- [x] Gateway URL present in Render environment.
- [x] Storage backend changed to explicit `supabase_http` to prevent silent local-file fallback.
- [x] Fail-closed behavior is enforced by the adapter when the token is absent.
- [ ] Add `IRIS_SUPABASE_GATEWAY_TOKEN` directly in Render Dashboard from Supabase Vault.
- [ ] Read back environment key presence (keys only).
- [ ] Verify Render Runtime Gateway health using the configured token.
- [ ] Execute one uniquely identified Runtime evidence write through Render.
- [ ] Read the same evidence back from Supabase through Render.
- [ ] Verify ledger hash chain and summary write/read through Render.
- [ ] Mark Render-to-Supabase VERIFIED only after all read-backs pass.

### Latest commit and platform deployments
- [x] `render.yaml` aligned with the Gateway-only Runtime storage path in commit `6140218`.
- [ ] Wait for GitHub tests on `6140218` to finish and read back their conclusion.
- [ ] Verify Vercel Runtime production deployment for `6140218` reaches READY.
- [ ] Verify Render auto-deploy for `6140218` reaches LIVE.
- [ ] Re-check Render `/health` and `/tools` after deploy.
- [ ] Confirm deployed commit SHA matches across GitHub, Render, and Vercel.

### Vercel and Replit bindings
- [x] Vercel Runtime linked to `prasong-me/iris-core-runtime`.
- [x] Vercel Knowledge API linked to `prasong-me/Portable-Memory-Ledger`; current deployment fails because `apps/api` is missing.
- [x] Vercel Configuration Web linked to `prasong-me/-Configuration-`.
- [ ] Resolve or document Git source for Vercel Operator Console.
- [ ] Re-run Replit source inspection when its Agent can return a response; both current app bindings remain UNKNOWN.
- [ ] Do not claim all platforms are connected until Replit and Operator Console source identities are evidenced.

### Consolidation and end-to-end verification
- [x] Compare Runtime and Portable Memory Ledger repository trees.
- [x] Determine that the two repositories have complementary roles, not duplicate deployable APIs.
- [x] Select separate repositories with one versioned Runtime API/ingestion contract as the lowest-risk current design.
- [ ] Define and implement the knowledge-ingestion schema/contract.
- [ ] Import a representative knowledge record from Portable Memory Ledger.
- [ ] Read it back through Runtime and verify provenance/hash.
- [ ] Only then decide whether a monorepo migration is justified.

## 8. Process log

- 2026-12-17: Read platform bindings from Render, Vercel, Replit search, GitHub, and Supabase.
- 2026-12-17: Confirmed Replit Agent returned no reply on two attempts for each IRIS app; source binding remains UNKNOWN.
- 2026-12-17: Confirmed Render Gateway token key is absent; secret transfer was blocked by the platform safety gate.
- 2026-12-17: Changed Render storage mode to explicit `supabase_http`; deployment `dep-dchu542vcj2c73d8gsk0` read back LIVE.
- 2026-12-17: Updated `render.yaml` in commit `6140218af1b6d5424fd5ca4ef73c2509dc24e68d`; follow-up CI and deployments remain pending read-back.
