# IRIS Web App Candidate 0.1.7

## Included
- Capability Discovery and live Web App readiness display.
- Tool Adapter contract behind the existing Runtime dispatcher.
- Allowlisted trusted Python module subprocess runtime.
- Local MCP stdio JSON-RPC server (`iris-mcp`) exposing existing IRIS Skills.
- MCP calls route through `CoreController.run_task()` and its existing permission/evidence path.
- `IRIS_MCP_PERMISSIONS` is fail-closed when empty.

## Verification
- Python test suite: 43 passed.
- Live local stdio smoke test: initialize, tools/list, and hello tools/call returned valid JSON-RPC results.
- Python source compilation: passed.
- Inline Web App JavaScript syntax: validated separately with `node --check`.
- ZIP integrity: validated after packaging.

## Boundaries
- MCP stdio only; no HTTP/SSE or remote authentication.
- No external MCP SDK interoperability run.
- No AI provider dispatch.
- Python runner executes trusted allowlisted modules only and is not a hardened OS/container sandbox.
- Not installed or deployed.
