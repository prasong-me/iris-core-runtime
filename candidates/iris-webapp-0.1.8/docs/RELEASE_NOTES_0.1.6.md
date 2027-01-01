# IRIS Web App Candidate 0.1.6

## Included
- Capability Discovery: declared, handler, configuration, callable, and adapter states.
- Tool Integration: explicit adapter contract on the existing Runtime dispatcher.
- Python Runtime: `python_exec` Tool and `run_python_tool` Skill execute pre-installed trusted modules from `iris/python_tools` using a validated module ID and `IRIS_PYTHON_MODULE_ALLOWLIST`.
- Python execution requires `execute_python` permission and remains behind `CoreController.run_task()` and its evidence lifecycle.
- Caller-supplied source code and caller-selected filesystem paths are not accepted.

## Verification
- Python test suite: 39 passed.
- Python source compilation: passed.
- Inline Web App JavaScript syntax: passed in Candidate 0.1.5; no JS runtime code changes in 0.1.6.

## Security boundary
- The Python subprocess is not a hardened OS/container sandbox. The allowlist must contain only reviewed trusted modules. Do not execute untrusted uploaded `.py` files or expose this runner to untrusted callers without stronger isolation and resource controls.
- No MCP transport, external AI-provider dispatch, production persistence, installation, or deployment is claimed.

Status: local candidate only; not installed or deployed.
