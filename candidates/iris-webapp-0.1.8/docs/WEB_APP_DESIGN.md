# IRIS Web App — Design and Verification

**Candidate:** Unified Foundation Web App shell  
**Runtime package:** `iris-runtime` 0.2.0 (unchanged)  
**Web UI revision:** 0.1.1-candidate  
**Status:** Local candidate only; not installed, deployed, or mobile-device accepted.

## Decision

Extend the existing single-file HTML/CSS/JavaScript UI rather than introducing a second frontend application or build pipeline. The current Foundation already serves `web/index.html` from FastAPI and exposes the central `CoreController` through `/v1` routes. A small client-side view router provides SPA-style navigation without page reloads while preserving the existing Python runtime and public task API.

React/React Router remain viable future options if the UI grows enough to justify a component build system. They are not required for the current four-view control center; introducing them now would add a second toolchain without improving the existing Core integration.

## Current views

- **Overview:** API health, registry counts, runtime status, recent evidence.
- **Tasks:** select a registered Skill, submit JSON input and explicitly requested permissions to `POST /v1/tasks`, display the returned result.
- **Capabilities:** display Skills, Tools, required permissions, handler bindings, and unbound tools from `/v1/capabilities`.
- **Evidence:** display records from `/v1/evidence`.

Desktop navigation uses a persistent sidebar. Narrow screens use a compact bottom navigation and responsive single-column cards. Views change in the client; the browser does not reload the document when navigating between them.

## PWA and offline behavior

- `manifest.webmanifest` declares an installable standalone app and 192/512 PNG icons.
- `sw.js` caches the application shell and icons only.
- API paths (`/health`, `/v1/*`) are deliberately excluded from service-worker caching to avoid stale or private task/evidence data.
- If the network is unavailable, the cached shell may open, but live API actions remain unavailable. No task is silently queued or replayed offline.
- Service-worker installation requires a secure context (HTTPS) or localhost.

## Compatibility preserved

- `GET /`, `/health`, `/v1/capabilities`, `POST /v1/tasks`, and `/v1/evidence` remain available.
- `CoreController.run_task()` remains the only task execution path.
- Existing skill and tool definitions are discovered dynamically; the UI does not hardcode a separate capability registry.
- No new frontend package manager or runtime dependency was introduced.

## Security and production gates

This candidate is not safe to expose as a public multi-user service yet. The current API has no authentication/authorization session layer, no user/tenant isolation, and no production deployment hardening. The permission list submitted by the browser is a request to the Core, not proof of a trusted user grant. Before external exposure, add authenticated identity, server-side permission grants, tenant/workspace isolation, secret management, HTTPS, rate limiting, audit controls, and a threat-reviewed command execution boundary. Never put provider secrets in browser code.

## Verification

- `python -m pytest -q`: 20 passed in the local candidate workspace.
- `node --check` on the inline application script: passed.
- API route and PWA asset tests: passed.
- Android/iOS physical-device installation, offline behavior, accessibility audit, authentication, production deployment, and external host integration: not tested.
