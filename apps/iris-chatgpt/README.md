# IRIS ChatGPT App

This app is delivered to ChatGPT through the existing IRIS Core Runtime MCP endpoint. It is one user-facing IRIS app with separate responsibilities:

- ChatGPT renders the app UI resource.
- MCP exposes capability-scoped tools and the UI resource.
- `iris-core-runtime` owns execution, credentials, route configuration, and evidence.
- LoopController and individual nodes remain separate runtime capabilities.

## MCP Apps contract

- MCP endpoint: `https://iris-core-runtime.onrender.com/mcp`
- UI resource: `ui://iris/control-center-v1.html`
- UI resource MIME type: `text/html;profile=mcp-app`
- UI entry tool: `iris_ping`
- Read-only tools: `iris_ping`, `iris_state`, `iris_summaries`
- Dispatch tool: `iris_dispatch`
- Summary write tool: `iris_summary_save`

The server advertises the UI resource using `_meta.ui.resourceUri`. The UI is optional: every MCP tool remains callable without rendering the component.

## Important boundary

The widget is a presentation layer. It does not own system state, hold execution credentials, or replace the runtime/LoopController. Dispatch remains fail-closed unless deployment-owned route configuration exists. Only runtime read-back is evidence of completion.

## Connect to ChatGPT

1. Enable Developer Mode in ChatGPT settings where available.
2. Add a custom app using the HTTPS MCP URL above.
3. Complete the server's OAuth authorization flow.
4. Refresh the app after server tool metadata or UI resource changes.
5. In a new chat, select IRIS and ask it to verify the connection or read evidence.

A successful app connection does not prove dispatch routes are configured. Verify with `iris_ping` and `iris_state`; dispatch remains blocked until the runtime has real server-owned routes.
