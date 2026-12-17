# IRIS Security and Runtime Integration Read-back
Audit timestamp: 2026-12-17 14:30 UTC
Repository: prasong-me/iris-core-runtime
Branch: main
Evidence policy: OBSERVED / DECLARED / UNKNOWN / BLOCKED. EXECUTED is not VERIFIED without read-back.

## Verified changes in this pass

- Added `IRIS_OPENAI_MODEL=gpt-6.2-sol` to Render service `srv-dcerqtetlv9c73bg6ik0`; Render environment key read-back confirmed the key is present.
- Added `IRIS_OPENAI_MODEL=gpt-6.2-sol` to Vercel Production project `iris-core-runtime`; environment read-back confirmed the value and production target.
- Render deployment `dep-dchv3eavcj2c73db9pd0` reached LIVE on commit `90c7a358ba256c6a8594be3935b58639bc46d2cd`.
- Vercel deployment `dpl_HVL3VBr4w3c4BcXCHGBH2WAkLTYe` reached READY on the same commit.
- Changed Vercel `IRIS_OAUTH_SECRET` environment variable type from `encrypted` to `sensitive`; read-back confirms type `sensitive` and no reported security issues. The secret value was not read.
- Supabase project `jxpqkaevlqhddovpvjib` remains ACTIVE_HEALTHY.
- Authenticated internal Supabase-to-Gateway health request returned HTTP 200 and `database=connected`.
- Authenticated Gateway ledger read returned HTTP 200; `default` scope verification valid with 156 entries and head `cfea7c4823462474feaa10a549fc568abbe0e0d9f276a06895226b8aff8c9e55`.
- Current global ledger count: 158 rows, 158 unique evidence IDs, 0 duplicates.
- Current autonomous job/run read-back: 98 succeeded jobs, 53 succeeded runs.
- Latest run `33143092-aa26-40a3-b05d-79deda427453` succeeded, processed 2 jobs; ledger verification inside that run was valid at 155 entries before its result append.
- Cron `iris-autonomous-worker-every-five-minutes` remains active at `*/5 * * * *`.

## Token lifetime findings

- Supabase Gateway validator `public.iris_validate_runtime_token(text)` checks equality against Vault secret `iris_runtime_gateway_token`; it has no expiry/TTL check.
- Supabase Worker validator `public.iris_validate_worker_token(text)` checks equality against Vault secret `iris_worker_token`; it has no expiry/TTL check.
- Therefore these application-level tokens do not expire automatically under the current validator implementation. They remain valid until the Vault value is replaced or access is otherwise revoked.
- OpenAI Platform key creation supports a non-expiring key request by omitting `expires_in_seconds`, subject to organization/project policy. The secure key-setup widget for the first connected account was opened, but this audit has no evidence that a key was created.
- OAuth access/refresh token lifetimes remain governed by the OAuth implementation/provider and must not be changed to bypass the provider's expiry controls.

## Remaining BLOCKED items

- Render is missing `IRIS_SUPABASE_GATEWAY_TOKEN` and `OPENAI_API_KEY`.
- Vercel Production is missing `IRIS_SUPABASE_GATEWAY_TOKEN` and `OPENAI_API_KEY`.
- No OpenAI API key creation was verified; therefore no live model call was performed.
- `IRIS_ROUTES`, `IRIS_PRIMARY_ROUTE`, and `IRIS_SECONDARY_ROUTE` remain unset. No authoritative production route endpoints were found in the current Runtime repository. Do not invent routes or enable dispatch.
- Render service `healthCheckPath` remains blank although `render.yaml` declares `/health`; this service-vs-source configuration mismatch is unresolved.
- Runtime-to-Gateway external read/write, authenticated `/ready`, and `POST /ai/run` remain unverified until the required secrets are configured.
- The internal Gateway read-back verifies Supabase-to-Gateway connectivity only; it does not prove Render/Vercel-to-Gateway connectivity.

## Security boundary preserved

- No Secret value was copied into this file, GitHub, chat, or logs.
- No token value was retrieved or disclosed.
- No route dispatch was enabled.
- No auth, RLS, Vault, or fail-closed control was bypassed.
- No database schema, legacy table, repository history, or plugin was deleted or merged.
- No attempt was made to force OAuth tokens to outlive provider policy.

## Final state

Overall: PARTIAL_BLOCKED.

Code deployment is VERIFIED on both Render and Vercel at commit `90c7a35`. The OpenAI model identifier is configured in both production environments. The Supabase Worker/Gateway and ledger are healthy and verified internally. Runtime credential injection and route configuration remain BLOCKED, so the end-to-end autonomous dispatch loop is not yet VERIFIED.
