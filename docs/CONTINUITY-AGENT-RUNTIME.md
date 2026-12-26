# Continuity Agent Runtime

The existing OpenAI Agents SDK owns the model/tool loop. The Shell Runtime records observable lifecycle events and provides a small, bounded command runner. It never inspects or controls private model reasoning.

## Agent and IRIS integration

1. The IRIS Tool Catalog supplies explicitly allowlisted read-only function tools.
2. Existing IRIS Dispatch is exposed only when `allow_dispatch=true`. Each call gets a unique evidence ID and is bounded by `max_dispatch_calls` (0-8).
3. Each tool result is returned to the same Agents SDK run. The model can call the same tool again, choose another tool, dispatch another work unit, or finish.
4. RunHooks observe model request/response boundaries, agent lifecycle, handoffs, and tool start/end. Only hashes, names, token counts, and lengths are recorded, not raw prompts, arguments, outputs, or private reasoning.
5. Shell event logs are isolated by scope workspace and session ID. The existing IRIS evidence ledger receives lifecycle records and final run evidence.
6. Tool errors are returned as tool results so independent work may continue where possible. Event logging failures are reported as warnings and do not abort the agent loop.

## Shell command runner

`continuity-agent-runtime.sh` now exposes `run COMMAND_ID [RUN_ID]` and `commands` in addition to event recording. The runner executes only fixed command IDs with fixed argument vectors. It does not accept arbitrary command strings, shell fragments, or user-provided argv.

Allowed command IDs:

- `tests`: `python -m pytest -q tests`
- `compile`: `python -m compileall -q iris_core_runtime continuity_kernel`
- `git-status`: `git status --short --branch`
- `git-diff-check`: `git diff --check`

Set `CK_WORKSPACE` to an absolute working directory. Output is stored under the isolated session's `runs/` directory; each invocation records `command_started` and `command_completed` with its exit code. A repeated run ID is rejected rather than overwriting evidence. Unknown command IDs fail closed. `CK_HOME` should point to durable storage if logs must survive host replacement; durability across deployment restart is not implied by the script itself.

Example:

```sh
CK_HOME=/var/lib/continuity CK_SESSION=scope-a/task-42 \
CK_WORKSPACE=/srv/iris-core-runtime \
sh continuity_kernel/runtime/continuity-agent-runtime.sh run git-status run-001
```

## Boundaries still open

Mutating Catalog tools are not directly exposed to the model. Dispatch remains opt-in and bounded. This runner is a deliberately small allowlist, not an unrestricted terminal, scheduler, or background worker. It does not yet provide API-level pause/resume, task restoration after process restart, durable remote storage, or independent verification of the user's task. A successful shell command is execution evidence only; it is not proof that the requested task outcome is correct.
