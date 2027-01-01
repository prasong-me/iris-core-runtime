# IRIS MCP Integration

Candidate 0.1.7 implements a local MCP stdio server in `iris.mcp.server`.

## Supported methods
- `initialize`
- `notifications/initialized`
- `ping`
- `tools/list`
- `tools/call`

Registered IRIS Skills are exposed as MCP tools. Each call routes to the existing
`CoreController.run_task()` path, so the existing permission gate, workspace,
Runtime adapter, and append-only evidence flow remain authoritative.

## Launch
After installing the package, run `iris-mcp` (or `python -m iris.mcp.server`).
The process communicates only over stdin/stdout using newline-delimited
JSON-RPC. Diagnostics must not be printed to stdout.

Configure `IRIS_MCP_PERMISSIONS` for the trusted local client process, for example
`execute` or `execute,execute_python`. An empty value fails closed. Each MCP
process shares the permissions in its own environment; run separate processes
for clients that require different trust boundaries.

## Boundaries
- This is stdio transport only. No HTTP/SSE transport or remote authentication
  is implemented.
- No external MCP SDK client interoperability test has been run in this
  environment. Direct JSON-RPC unit tests and a live local stdio process smoke
  test cover initialize, tool discovery, and tool invocation.
- Only Skills in the existing Registry are exposed. No second registry is
  introduced.
- MCP calls do not bypass IRIS permission checks or invoke Runtime handlers
  directly.
