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
- Latest SQL read-back: 74 autonomous jobs, 74 succeeded; 41 runs, 41 succeeded.
- Global evidence ledger: 133 rows and 133 unique evidence IDs across scopes. Scope `default`: 131 entries, verified by the Gateway; scope `iris-control`: 2 entries.
- Latest `default` scope head: `b62154c2e04830c9f08583351a948c64afcd509564da3b1fe027ab95f67fa7a5`.
- Supabase issue checks returned no findings; security, performance, and health checks were complete.
- Current authenticated Gateway read-back through Supabase `pg_net`: HTTP 200, `verification.valid=true`, 131 entries in scope `default`, head `b62154c2e04830c9f08583351a948c64afcd509564da3b1fe027ab95f67fa7a5`. Earlier valid-token health/ledger/summary tests returned HTTP 200; invalid token returned HTTP 403. This verifies Gateway-to-database access from inside Supabase, not Render-to-Gateway access.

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

## 5. Vercel Runtime storage configuration

- Vercel project `iris-core-runtime` now has production environment keys `IRIS_STORAGE_BACKEND=supabase_http` and `IRIS_SUPABASE_GATEWAY_URL`.
- Environment key audit confirms `IRIS_SUPABASE_GATEWAY_TOKEN` is MISSING. The encrypted `IRIS_OAUTH_SECRET` remains configured; its value was not read.
- A new production deployment `dpl_HwDoFA68Kf4aKpet6i2h8ZgMPf6o` reached READY on commit `4576b45a2bcc34ea30e2b659a599d921e2afdab6` using the updated production environment.
- As on Render, explicit `supabase_http` prevents silent file fallback; protected storage operations cannot pass the Gateway authentication step until the token is entered in Vercel's production environment.
- The same Vault credential must be added as `IRIS_SUPABASE_GATEWAY_TOKEN` in Vercel if this deployment is expected to write to the shared database.

## 6. CONFIGURATION CHANGE IN FLIGHT

Commit `6140218af1b6d5424fd5ca4ef73c2509dc24e68d` updates `render.yaml` to declare:
- `IRIS_STORAGE_BACKEND=supabase_http`
- Gateway URL
- `IRIS_SUPABASE_GATEWAY_TOKEN` as a manually supplied secret
- `IRIS_API_TOKEN` as a manually supplied secret

Read-back after the change:
- Commit `6140218` Vercel production deployment reached READY; GitHub Intelligence Tests run 48 completed SUCCESS.
- Checklist commit `0aceca9` Vercel production deployment reached READY; GitHub Intelligence Tests run 49 completed SUCCESS.
- Render's latest deployment list still shows `c547588` as LIVE; no Render deployment for `6140218` or `0aceca9` was observed. Render's service setting reports auto-deploy enabled, but the latest Git commits are not yet proven deployed there.

## 7. Five consolidation approaches

1. **Single monorepo:** move Portable Memory Ledger knowledge and handoff documents into a `knowledge/` area in IRIS Core Runtime, implement the knowledge API in the same FastAPI application, and use one CI/deployment path. This is feasible but requires a controlled migration and preserving document provenance/history.
2. **Separate repositories with one runtime API contract:** keep IRIS Core Runtime as the only executable API/Worker and Portable Memory Ledger as the knowledge/specification source; integrate through versioned schemas and ingestion jobs. This is the lowest-risk current architecture.
3. **Git submodule:** embed Portable Memory Ledger as a pinned submodule in the Runtime repository. Preserves history but adds checkout/deploy complexity.
4. **Git subtree:** vendor the knowledge repository into Runtime while retaining upstream synchronization. Simpler deploy, but synchronization and history management need care.
5. **Two independent deployable APIs:** implement a real API in Portable Memory Ledger, correct its Vercel root directory, and keep the two services communicating over an explicit API contract. This is not currently deployable because the API source does not exist in that repository.

**Selected current approach: option 2.** Keep the runtime executable boundary in `iris-core-runtime`; keep Portable Memory Ledger as a separately versioned knowledge/evidence source; connect them through a versioned ingestion/API contract. Consolidate the two Vercel runtime/knowledge deployment responsibilities into the single Runtime service only after knowledge ingestion and read-back tests pass. Do not delete or repoint the existing Knowledge API project before migration evidence exists.

## 8. Execution checklist

### Database and Worker
- [x] Supabase project ACTIVE_HEALTHY.
- [x] Autonomous Worker Edge Function ACTIVE v3.
- [x] Five-minute Cron active.
- [x] Job claim/process/finish/read-back evidenced: 74/74 succeeded.
- [x] Run history evidenced: 41/41 succeeded.
- [x] Append-only ledger has 133 unique evidence IDs across scopes.
- [x] Gateway read-back returned HTTP 200 and verified the 131-entry `default` scope hash chain.
- [x] Appended audit evidence `platform-audit-20261217T132756Z` and read it back through the authenticated Gateway.
- [x] Supabase security/performance/health checks complete with no findings.
- [ ] Continue observing subsequent scheduled cycles and preserve append-only evidence.

### Runtime and Render
- [x] Runtime source commit `c547588` deployed LIVE to Render.
- [x] Runtime CI and Intelligence Tests passed for `c547588`.
- [x] Gateway URL present in Render environment.
- [x] Storage backend changed to explicit `supabase_http` to prevent silent local-file fallback.
- [x] Fail-closed behavior is enforced by the adapter when the token is absent.
- [ ] Add `IRIS_SUPABASE_GATEWAY_TOKEN` directly in Render Dashboard from Supabase Vault.
- [ ] Add the same `IRIS_SUPABASE_GATEWAY_TOKEN` directly in Vercel Runtime production environment from Supabase Vault.
- [ ] Read back environment key presence (keys only).
- [ ] Verify Render Runtime Gateway health using the configured token.
- [ ] Execute one uniquely identified Runtime evidence write through Render.
- [ ] Read the same evidence back from Supabase through Render.
- [ ] Verify ledger hash chain and summary write/read through Render.
- [ ] Mark Render-to-Supabase VERIFIED only after all read-backs pass.

### Latest commit and platform deployments
- [x] `render.yaml` aligned with the Gateway-only Runtime storage path in commit `6140218`.
- [x] GitHub Intelligence Tests on `6140218` completed SUCCESS (run 48).
- [x] Vercel Runtime production deployment for `6140218` reached READY.
- [x] GitHub Intelligence Tests on `0aceca9` completed SUCCESS (run 49).
- [x] Vercel Runtime production deployment for `0aceca9` reached READY.
- [x] Vercel production deployment for `4576b45` reached READY after the storage environment update.
- [ ] Verify Render deployment for `6140218` / `0aceca9` / `4576b45` reaches LIVE; latest Render deployment still points to `c547588`.
- [ ] Add the Vault Gateway token to Vercel production environment; current key audit shows it missing.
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

## 9. Process log

- 2026-12-17: Read platform bindings from Render, Vercel, Replit search, GitHub, and Supabase.
- 2026-12-17: Confirmed Replit Agent returned no reply on two attempts for each IRIS app; source binding remains UNKNOWN.
- 2026-12-17: Confirmed Render Gateway token key is absent; secret transfer was blocked by the platform safety gate.
- 2026-12-17: Changed Render storage mode to explicit `supabase_http`; deployment `dep-dchu542vcj2c73d8gsk0` read back LIVE.
- 2026-12-17: Updated `render.yaml` in commit `6140218af1b6d5424fd5ca4ef73c2509dc24e68d`; Vercel READY and Intelligence Tests run 48 SUCCESS; Render deployment for this commit not observed.
- 2026-12-17: Added this checklist in commit `0aceca92c86ab99f3ebff1593162730795666cc4`; Vercel READY and Intelligence Tests run 49 SUCCESS; Render deployment for this commit not observed.
- 2026-12-17: Re-read Supabase counts: 74/74 jobs, 41/41 runs, 133 unique ledger IDs; Gateway read-back HTTP 200 with valid 131-entry `default` chain.
- 2026-12-17: Appended and read back `platform-audit-20261217T132756Z`; resulting Gateway verification head `b62154c2e04830c9f08583351a948c64afcd509564da3b1fe027ab95f67fa7a5`.
- 2026-12-17: Added fail-closed storage mode and Gateway URL to Vercel Runtime production; token remains absent; redeployment `dpl_HwDoFA68Kf4aKpet6i2h8ZgMPf6o` reached READY.
