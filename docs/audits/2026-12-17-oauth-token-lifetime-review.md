# IRIS OAuth Token Lifetime Review
Audit timestamp: 2026-12-17 UTC
Source: `iris_core_runtime/oauth.py` on `main`
Review type: source inspection; no token values or live bearer tokens accessed.

## Observed implementation

- `REFRESH_TTL_SECONDS = 30 * 24 * 3600`: refresh tokens are issued with a 30-day expiry claim.
- Authorization codes expire after 300 seconds.
- Access token responses advertise `expires_in: 3600` (one hour).
- Access token expiry is initially held in the process-local `self.tokens` map.
- `verify_bearer` first checks the in-memory expiry, but then accepts a correctly signed `iris_mcp_...` token through a stateless fallback that does not validate an embedded expiry claim.
- Because the access token payload itself contains no expiry claim, a token that is no longer in the process-local map can pass the stateless signature check after a process restart, even beyond the advertised one-hour lifetime.
- Refresh-token payloads do carry an `exp` claim and are checked against it. Single-use replay tracking is process-local, so replay protection is not durable across restarts.

## Security finding

**OBSERVED — expiry inconsistency:** the API advertises a one-hour access-token lifetime, but the stateless verification fallback can accept a correctly signed token without checking expiry after the in-memory record is absent. This is not a reliable, explicitly configured non-expiring token policy; it is a mismatch between advertised and enforced expiry.

## Handling decision

- Do not lengthen OAuth access or refresh token lifetimes to bypass the OAuth contract.
- Preserve the current one-hour access-token and 30-day refresh-token policy until a tested migration is implemented.
- Before changing token validation, add an explicit signed `exp` claim and tests for expiration, process restart, refresh rotation, and replay behavior. This requires a compatibility plan for already-issued tokens.
- Static IRIS API, Gateway, and Worker secrets are separate from OAuth bearer tokens. The current Gateway and Worker validator functions compare against Vault values and contain no TTL check; those secrets remain valid until rotated or revoked.
- OpenAI API key creation can request no expiration by omitting `expires_in_seconds`, subject to the selected OpenAI organization/project policy. The secure setup flow was opened, but no key creation was verified in this audit.

No source code, token value, OAuth setting, or database record was changed by this review.
