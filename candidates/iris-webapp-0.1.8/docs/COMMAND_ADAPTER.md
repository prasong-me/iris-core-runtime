# IRIS Restricted Command Adapter

The `command_exec` tool is registered through the existing `Runtime` dispatcher and
`Registry`; it does not add a second controller or registry.

## Policy

- The caller must pass the existing Core permission gate with `execute_command`.
- The executable must be a basename explicitly listed in `IRIS_COMMAND_ALLOWLIST`
  (comma-separated). The default is an empty allowlist (deny by default).
- Arguments are an array of strings; raw shell command strings are not accepted.
- Execution uses `subprocess.run([...], shell=False)` in the per-task workspace.
- Timeout is limited to 30 seconds; stdout/stderr are capped at 16,384 characters.
- The subprocess receives a minimal environment and no stdin.
- The existing Core Controller records task acceptance, discovery, route selection,
  permission check, workspace creation, execution start, success/failure and delivery.

## Example

Set `IRIS_COMMAND_ALLOWLIST=git,python` in the trusted runtime environment, then
call the existing `/v1/tasks` endpoint with skill `run_command`, input such as
`{"executable":"git","args":["--version"]}`, and permission
`["execute_command"]`.

## Security boundary

This adapter is a constrained host-command bridge, **not** a hardened sandbox.
Allowlisted commands and their subprocesses still run with the IRIS process OS
identity and may access resources available to that identity. Do not allowlist
interpreters, shells, package managers, or general-purpose scripting tools for
untrusted callers. Production use requires OS/container isolation, filesystem
and network policy, identity separation, resource quotas, and deployment-level
authorization. Never treat this local adapter as a remote/hosted execution proof.
