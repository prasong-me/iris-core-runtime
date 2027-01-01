# Authentication and Permission Boundary — 0.2.1

## Implemented
- One administrator identity configured by `IRIS_AUTH_PASSWORD`.
- HMAC-SHA256 signed session token in an HttpOnly, SameSite=Strict cookie.
- Eight-hour expiry; tampered, expired, or malformed tokens are rejected.
- `/v1/*` routes require a valid session; missing auth configuration fails closed with HTTP 503.
- Effective permissions are copied into the signed session from `IRIS_ADMIN_PERMISSIONS` at login. Browser-supplied `requested_permissions` are not trusted.
- Login/logout/session endpoints and Web App login gate.

## Required deployment configuration
- `IRIS_AUTH_PASSWORD`: unique password, minimum 12 characters.
- `IRIS_AUTH_SECRET`: unique random signing secret, minimum 32 characters.
- `IRIS_ADMIN_PERMISSIONS`: comma-separated server-side permissions, e.g. `execute`.
- `IRIS_COOKIE_SECURE=1` behind HTTPS.

## Not implemented / not verified
- Multi-user accounts, user provisioning, password hashing/database rotation, MFA, password recovery, role administration, revocation of already-issued stateless sessions, distributed session storage, and built-in distributed rate limiting.
- The current single-admin model is a bootstrap boundary, not a production identity platform. Put the app behind HTTPS and a reverse proxy with login rate limiting before any public exposure.
- `IRIS_ADMIN_PERMISSIONS` is captured when a session is issued. Remove/rotate `IRIS_AUTH_SECRET` to invalidate all existing sessions.

## Compatibility
- The single CoreController and `run_task` API remain the only execution path.
- Existing request field `requested_permissions` remains accepted for wire compatibility but is ignored as an authority source.
