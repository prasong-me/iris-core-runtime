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


## 10. Latest full-system audit — 2026-12-17 13:55 UTC

This section supersedes older point-in-time counts and deployment snapshots above. Earlier entries remain as append-only history.

### Live database and autonomous processing

- Supabase project `IRIS-Continuity-Store` (`jxpqkaevlqhddovpvjib`) remains `ACTIVE_HEALTHY`.
- `iris-autonomous-worker`: ACTIVE v3. `iris-runtime-gateway`: ACTIVE v1.
- Cron `iris-autonomous-worker-every-five-minutes`: ACTIVE, `*/5 * * * *`.
- Current counts: **86/86 autonomous jobs succeeded; 47/47 autonomous runs succeeded**.
- Global `public.iris_evidence_ledger`: **146 rows / 146 unique evidence IDs**.
- Scope `default`: Gateway read-back HTTP 200, **144 entries**, `verification.valid=true`, head `382912a52bfbdc96570c46c522d048858dad9101ac41bc515c56bd38c0787ac1`.
- Latest Worker run: `030ceb42-99b1-4630-a6b0-97ab0b5778ee`, succeeded, processed 2 jobs. `news_collect` read 5 feeds without errors and returned 0 new items; `ledger_verify` verified 143 entries before the Worker result itself was appended. Gateway read-back then verified 144 entries.
- Summary store currently contains 1 row.

### Database security and performance findings

- `public`: 13 tables; RLS enabled on all 13. Eight tables have RLS enabled with no policies; default access is denied unless a privileged service role is used.
- `iris_continuity`: 23 legacy tables, RLS disabled. The schema is not exposed to `anon`, `authenticated`, or `service_role`; all three roles have no schema USAGE and zero selectable tables. The inspected tables currently report zero live rows.
- Supabase performance advisor: 49 unindexed foreign keys and 21 unused indexes, all informational findings in the legacy `iris_continuity` schema. No index drops or schema deletion were performed because the schema's ownership and migration history must be reconciled first.
- These findings supersede the earlier checklist statement that all security/performance checks had no findings.

### Current Runtime and deployment boundary

- GitHub `main` HEAD: `11a65d776ee92858b6f2f76251ac76be302d745c`; Intelligence Tests run 52 succeeded.
- Render `iris-core-runtime`: deployment of `11a65d7` is LIVE.
- Vercel `iris-core-runtime`: deployment of `11a65d7` is READY.
- Render and Vercel both have explicit `supabase_http` backend and Gateway URL, but `IRIS_SUPABASE_GATEWAY_TOKEN` is MISSING on both. Therefore deployment state is VERIFIED, but Runtime-to-Gateway-to-DB on those two platforms remains BLOCKED.
- `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, and `IRIS_SECONDARY_ROUTE` are not yet confirmed configured on Render/Vercel; the dispatch tool must remain fail-closed until server-owned routes are present.
- OpenAI Agents SDK is not present on `main` at this audit. `OPENAI_API_KEY` and `IRIS_OPENAI_MODEL` are not yet configured on Render/Vercel. The OpenAI integration changes are proposed separately on branch `integration/openai-fastapi-runtime-alignment`; they are not deployed or verified yet.

### Repository and project inventory

GitHub exposes 9 repositories in the connected account. Relevant source roles:
- `iris-core-runtime`: deployed FastAPI Runtime and Supabase Gateway adapter.
- `Portable-Memory-Ledger`: knowledge/specification source; no deployable `apps/api` exists.
- `iris-board`: operator board with its own FastAPI + SQLite backend and direct OpenAI Chat Completions proxy.
- `-Configuration-`, `LoopController`, and `Network-Configuration`: separate network/configuration engineering products; keep as peer modules/repositories, not merged into the Runtime.
- `iris-board` backend is NOT production-ready: write routes and `/api/chat` have no authentication; CORS defaults to `*`; SQLite requires a persistent volume; Chat request roles are not constrained. Do not expose this service publicly until these issues are fixed. Its OpenAI integration uses Chat Completions directly, not the Agents SDK.
- Historical Dropbox source/patch documents include the Step 2/3/4 `pairing`, `nodes`, and `convergence` components. Their presence in Dropbox does not prove they are merged into the current GitHub Runtime; reconcile them against the canonical module registry before porting.

Vercel has 13 projects. The Git-linked project set currently contains only:
- `iris-core-runtime` → `prasong-me/iris-core-runtime`.
- `iris-knowledge-api` → `prasong-me/Portable-Memory-Ledger` (deployment ERROR because Root Directory `apps/api` is absent).
- `configuration-web` → `prasong-me/-Configuration-`.

Other Vercel projects do not have an evidenced Git binding in the current Git context: `iris-operator-console`, `iris-v3-runtime-baseline`, `iris-unified-foundation`, `iris-coordination-workspace`, `iris-capability-bridge-mobile`, `iris-runtime`, `chatgpt-control-api`, `chatgpt-project-control`, `gpt-project-controller`, and `project-controller-work-completion`. Do not infer their source repositories from project names.

Replit has two IRIS Control Center apps; both source bindings remain UNKNOWN after unsuccessful agent inspection.

AppDeploy:
- `IRIS 50-Window Workbench`: deployment READY; latest QA snapshot reported no frontend or network errors. Source repository and durable DB binding remain UNKNOWN.
- `Project Control API`: deployment READY, but backend logs contain repeated 401/invalid-integration-key responses and 404s; integration is not verified.

Database inventory:
- Supabase: one connected project, `IRIS-Continuity-Store`.
- Neon: no projects returned for the connected organization.
- No additional connected PostgreSQL project was observed in this audit.

### Plugin and architecture inventory

- Plugin Creator lists **36 private user-owned plugins**. These are not the same as installed/connected ChatGPT app plugins.
- Plugin Management returned **10 installed/connected app plugins** in the broad inventory query; the connected tool namespaces include GitHub, Supabase, Render, Vercel, Replit, Dropbox, Notion, OpenAI Platform, AppDeploy, Plugin Creator/Management, and other work tools.
- Current user-facing `independent-systems-engineer` v0.2.0 is a workflow/skills plugin with 8 specialist units plus Knowledge & Memory; it does not itself prove external infrastructure is connected.
- `iris-chatgpt-connector` v1.0.0 and `iris-control-center` v1.3.0 share substantial connector/skill content; `iris-control` v1.1.0 overlaps them. Treat as overlapping host adapters, not three independent Runtime backends.
- `iris-modular-root` v1.0.7 declares Root as registry/identity-reference/contract-reference/version-reference/relationship layer. Its manifest explicitly keeps Step One, Python Core Runtime, and Modular Backend as peer modules with module-owned APIs/runtimes/storage/evidence. Root is not a shared module API gateway.
- `fsua-foundational-architecture` v1.7.4 contains multi-instance Runtime/Backend/MCP fabric, module-owned identities, DAG scheduling, and local SQLite/thread-pool implementation. Its package documents that it does not itself deploy a persistent host runtime.
- `iris-unified-backend` v1.0.0 is another local SQLite MCP backend with its own controller, permission service, provenance graph, and append-only ledger. It must not be deployed as a second source of truth alongside the Supabase ledger without a migration/ownership contract.
- Preserve all private plugins and source history. Do not delete or repoint them as part of this integration pass.

### Five project-consolidation options and selected approach

1. Merge all repositories and runtime variants into one monorepo. Rejected for now: it would mix separate product domains, module-owned APIs, and legacy data stores.
2. Keep domain repositories independent, use `iris-modular-root` as the registry/contract index, retain `iris-core-runtime` as the deployed Python Core Runtime peer, and integrate through versioned module APIs plus a narrow Root evidence/continuity interface. **Selected.** This preserves module ownership while enabling parallel processing and cross-module evidence.
3. Use the Root plugin package as a monorepo-like bundle of source snapshots. Rejected as the live deployment model because it does not establish deployed API base URLs and includes preserved/legacy source copies.
4. Use Git submodules/subtrees for code and knowledge repositories. Deferred: useful for version pinning but adds deployment and synchronization complexity.
5. Deploy a separate backend per plugin/module behind a new API gateway. Deferred: creates duplicate identity, queue, and evidence ownership before current contracts are reconciled.

Selected consolidation boundaries:
- Keep `iris-core-runtime` as the Python Core Runtime peer; keep the Root manifest as the registry/contract source.
- Keep `Portable-Memory-Ledger` as the knowledge source and define a versioned ingestion contract before any migration.
- Keep `iris-board` as an operator UI candidate only; retire its unauthenticated local backend from production use and connect its UI to module APIs after security work.
- Keep `LoopController`, `-Configuration-`, and `Network-Configuration` as separate network/configuration peers.
- Use OpenAI Agents SDK as the AI execution layer; FastAPI provides the HTTP application boundary; IRIS Controller/Tool Registry/Storage retain policy, dispatch, and evidence boundaries.
- Keep the 36 private plugins as source/history; designate one active host-facing plugin and one connector after a release/ownership reconciliation. No plugin deletions performed.

### Current execution checklist

- [x] Re-read current GitHub main HEAD and CI.
- [x] Re-read Render and Vercel deployments and source bindings.
- [x] Re-read Supabase Worker, Gateway, Cron, job/run counts, and ledger hash chain.
- [x] Inspect Supabase RLS, grants, legacy tables, and performance findings.
- [x] Inventory GitHub repositories, Vercel projects, Replit apps, AppDeploy apps, Neon projects, Dropbox source docs, and private plugins.
- [x] Select project consolidation option 2.
- [ ] Configure `IRIS_SUPABASE_GATEWAY_TOKEN` in Render from Vault and verify Runtime → Gateway → DB write/read-back.
- [ ] Configure `IRIS_SUPABASE_GATEWAY_TOKEN` in Vercel Production and verify Runtime → Gateway → DB write/read-back.
- [ ] Configure server-owned `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, and `IRIS_SECONDARY_ROUTE` where autonomous dispatch is required.
- [ ] Add OpenAI API key and explicit model identifier to the intended runtime environment; never copy the key into source or chat.
- [ ] Merge and deploy the OpenAI Agents SDK adapter only after GitHub CI and read-back tests pass.
- [ ] Reconcile historical Step 2/3/4 Dropbox patches against the Root registry and current Runtime source.
- [ ] Fix `iris-board` authentication, CORS, SQLite persistence, and Chat request validation before any public backend deployment.
- [ ] Resolve Vercel unlinked project source identities or archive them only after owner-approved evidence.
- [ ] Resolve Replit and AppDeploy source/DB bindings.
- [ ] Review 23 empty legacy `iris_continuity` tables and 49/21 performance findings before any schema/index migration.
- [ ] Reconcile plugin release ownership; preserve existing plugin IDs and source history.

### Process log — latest audit

- 2026-12-17 13:55 UTC: Supabase Worker run `030ceb42-99b1-4630-a6b0-97ab0b5778ee` succeeded, processed two jobs; ledger verification passed at 143 entries.
- 2026-12-17 13:55 UTC: Authenticated Supabase Gateway read-back returned HTTP 200, `valid=true`, 144 entries in `default` scope.
- 2026-12-17: Re-read current counts: 86 jobs, 47 runs, 146 global ledger entries, 146 unique evidence IDs.
- 2026-12-17: Inspected 36 private plugin manifests and source inventories for the active engineering plugin, connector, modular root, FSUA fabric, and overlapping backend variants.
- 2026-12-17: Inspected IRIS Board FastAPI source; identified unauthenticated write/chat routes, wildcard CORS default, and ephemeral SQLite persistence risk.
- 2026-12-17: Identified current Supabase legacy schema access boundary: 23 RLS-disabled tables have no schema usage/select grants to anon/authenticated/service_role and currently contain zero live rows.


## 11. Post-merge verification — 2026-12-17 14:05 UTC

This section supersedes the proposed-branch status in section 10. Historical counts and prior states remain as dated evidence.

### OpenAI + FastAPI Runtime change

- PR [#15](https://github.com/prasong-me/iris-core-runtime/pull/15) merged successfully.
- Merge commit: `c3214a7613e0f871b09ae4ee40292099815e28da`.
- GitHub Runtime CI run 195: SUCCESS.
- GitHub Intelligence Tests run 54: SUCCESS.
- Vercel Production deployment `dpl_9M7NYypjsjFFPJX7ST6dMd6iMsot`: READY on merge commit `c3214a`.
- The OpenAI Agents SDK adapter is now present on `main`; this verifies code integration and build, not a live OpenAI model call.
- The adapter requires `OPENAI_API_KEY` and `IRIS_OPENAI_MODEL`; neither is present in Render or Vercel production.
- Two OpenAI Platform accounts are connected; no API key was created because the target account has not been selected.

### Latest autonomous Worker / Gateway read-back

- Supabase Cron remains ACTIVE on `*/5 * * * *`.
- Latest read-back: **90/90 jobs succeeded; 49/49 runs succeeded; 150/150 evidence IDs are unique**.
- Latest Worker run: `54f5fab5-9c70-4507-b9b8-4d960132b7d9`, succeeded at 14:05 UTC, processed 2 jobs.
- `news_collect`: 5 feeds read, 0 new items, 0 feed errors.
- `ledger_verify`: hash chain valid at 147 entries before the Worker result append.
- Authenticated Gateway read-back: HTTP 200, `verification.valid=true`, **148 entries** in `default` scope, head `30ba4ecee80ec467d036036c92af8ee25246703ebb8b660c30e0156fb6a04739`.
- Global ledger count is 150 because the other scope contains 2 entries.

### Production deployment boundary

- Vercel production is now READY on `c3214a`.
- Render service `srv-dcerqtetlv9c73bg6ik0` still reports auto-deploy enabled, but the latest observed LIVE deployment remains `dep-dchu84s0916s73ej0cq0` on `11a65d7`. No deployment for `c3214a` was observed after merge; Render deployment is therefore BLOCKED/PENDING, not VERIFIED.
- Render environment keys observed: `IRIS_API_TOKEN`, `IRIS_STORAGE_BACKEND`, `IRIS_SUPABASE_GATEWAY_URL`. Missing: `IRIS_SUPABASE_GATEWAY_TOKEN`, `OPENAI_API_KEY`, `IRIS_OPENAI_MODEL`, `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, `IRIS_SECONDARY_ROUTE`.
- Vercel Production keys observed: `IRIS_OAUTH_SECRET`, `IRIS_STORAGE_BACKEND`, `IRIS_SUPABASE_GATEWAY_URL`. Missing: `IRIS_SUPABASE_GATEWAY_TOKEN`, `OPENAI_API_KEY`, `IRIS_OPENAI_MODEL`, `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, `IRIS_SECONDARY_ROUTE`.
- Therefore Vercel code deployment is VERIFIED, but Vercel Runtime → Gateway → DB and OpenAI execution remain BLOCKED. Render is still running the previous commit.
- Do not copy Vault or OpenAI key values into chat, logs, or source control.

### Replit and AppDeploy

- Replit `IRIS Multi-Agent Control Center`: published successfully at https://iris-multi-agent-control-center--prasong5843.replit.app.
- Replit `IRIS Multi-Agent Control Center (1)`: no published deployment found.
- Replit Agent returned no reply on the latest read-only inspection attempt for either app. Repository and database bindings remain UNKNOWN.
- AppDeploy `IRIS 50-Window Workbench`: READY; latest QA snapshot showed no frontend or network errors, but source repository and durable DB binding remain UNKNOWN.
- AppDeploy `Project Control API`: READY, but backend errors include 401/invalid integration key and 404 responses; integration remains BLOCKED.

### ChatGPT / plugin / workspace inventory

- Plugin Creator lists 36 private user-owned plugins. Several are versioned duplicates: `iris-runtime`, `iris-modular-backend`, `iris-controller`, `iris-step1`, and `nexus-project-control`.
- Plugin Management search returned 6 installed plugins among 19 matching results (`OpenAI Developers`, `GitHub`, `Figma`, `Neon`, `Notion`, `Data`). This is a search result, not a complete account-wide installed-plugin inventory.
- The current ChatGPT tool surface exposes 64 namespaces; this is not equivalent to 64 installed plugins.
- Notion search for `IRIS` returned 0 pages. Dropbox contains historical IRIS source captures, architecture notes, and patch bundles.
- Exact term `Red-Olly` has no prior definition, repository, runtime, or execution evidence in the retrieved history. It remains UNKNOWN and has not been treated as a separate executable system.

### Final consolidation decision

- Selected option remains **Option 2: independent domain repositories with a shared Root registry/contract index and a narrow evidence/continuity boundary**.
- `iris-core-runtime` remains the deployed Python Core Runtime peer.
- `iris-modular-root` remains the logical registry/contract source; its module-owned API/runtime/storage boundaries are preserved.
- `Portable-Memory-Ledger` remains the knowledge source; do not create a fictitious API or point Vercel at a missing `apps/api`.
- `iris-board` remains an operator UI candidate only until its unauthenticated write/chat routes, wildcard CORS, request-role validation, and persistent storage are fixed.
- `LoopController`, `-Configuration-`, and `Network-Configuration` remain separate peer products.
- Private plugins and historical Dropbox patches are preserved; no duplicate plugin or repository was deleted.

### Remaining blocking checklist

- [ ] Configure Gateway token directly in Render and confirm the Runtime can write/read back through Supabase.
- [ ] Confirm Render deploys merge commit `c3214a` (or a later checklist commit) and run `/ready` with operator authentication.
- [ ] Configure Gateway token in Vercel Production and run authenticated `/ready` plus evidence write/read-back.
- [ ] Select the intended OpenAI Platform account, create the key through the secure setup flow, and configure `OPENAI_API_KEY` + `IRIS_OPENAI_MODEL` on the intended runtime.
- [ ] Run one authenticated `POST /ai/run` on Vercel and Render; verify the model trace correlation and IRIS ledger read-back.
- [ ] Configure server-owned route definitions before enabling `allow_dispatch=true`.
- [ ] Reconcile Step 2/3/4 Dropbox modules against the current Root registry before porting; do not copy the older API patch because it accepts caller-supplied routes and is incompatible with current security contracts.
- [ ] Resolve Replit repository/database bindings and AppDeploy Project Control API integration errors.
- [ ] Reconcile private plugin ownership/releases without deleting source history.
- [ ] Define the exact meaning and source binding of `Red-Olly` before treating it as a runtime or worker.

### Process log — post-merge

- 2026-12-17 14:02 UTC: Merged PR #15; merge commit `c3214a7613e0f871b09ae4ee40292099815e28da`.
- 2026-12-17: GitHub Runtime CI 195 and Intelligence Tests 54 completed SUCCESS.
- 2026-12-17: Vercel production deployment `dpl_9M7NYypjsjFFPJX7ST6dMd6iMsot` reached READY on `c3214a`.
- 2026-12-17 14:05 UTC: Worker run `54f5fab5-9c70-4507-b9b8-4d960132b7d9` succeeded and Gateway read-back verified the 148-entry default ledger.
- 2026-12-17: Render auto-deploy remains enabled but no new deployment for `c3214a` was observed; latest LIVE deployment remains `11a65d7`.
