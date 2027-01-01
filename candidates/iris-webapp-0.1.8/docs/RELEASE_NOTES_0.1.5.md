# IRIS Web App Candidate 0.1.5

## Included
- Capability discovery distinguishes declaration, runtime handler binding, configuration readiness, and callable status.
- Tool integration now has a minimal `ToolAdapter` contract behind the existing Runtime dispatcher.
- Built-in `echo` and restricted `command_exec` tools use explicit adapters.
- Runtime capability metadata is surfaced in the Web App, including adapter type, binding state, configuration state, and missing configuration names.
- Legacy `Runtime.register()` remains backward compatible.

## Verification
- Python test suite: 34 passed.
- Inline Web App JavaScript syntax: `node --check` passed.
- Python source compilation: `python -m compileall -q iris tests` passed.

## Not included / not claimed
- Python source execution sandbox, MCP transport, external AI-provider dispatch, production database integration, installation, or deployment.
- `command_exec` remains an allowlisted host command adapter and is not a hardened sandbox. Do not expose it to untrusted callers without OS/container isolation and stronger policy controls.

Status: local candidate only; not installed or deployed.
