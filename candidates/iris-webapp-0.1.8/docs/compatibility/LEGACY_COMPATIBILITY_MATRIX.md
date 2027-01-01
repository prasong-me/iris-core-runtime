# IRIS Unified — Legacy Compatibility Matrix

Status: FOUNDATION / LOCAL VALIDATION ONLY

| Legacy source | Preserved capability / contract | Integration disposition | Verification |
|---|---|---|---|
| Starter v0.1.0 | `CoreController.run_task`, skill/tool registry, API task flow, workspace and evidence concepts | Compatibility reference; not overwritten | Source archive tests: 4/4 passed |
| Python Core Runtime v0.2.0 | `TaskRequest`, `TaskResult`, `/health`, `/v1/capabilities`, `POST /v1/tasks`, `/v1/evidence`, `run_task` | Retained as the core runtime contract | Source archive tests: 9/9 passed |
| Command Adapter Integration v0.2.0 | Explicit registered handlers, `command_exec`, allowlist, `shell=False`, permission gate, per-task workspace, lifecycle evidence | Adopted as current foundation source | Source archive tests: 15/15 passed |
| Controller v0.6.x | Five-step execution contract, MCP tool surface, tool registry and routing concepts | Compatibility target; requires dependency and contract adapter review | Full suite not verified: `mcp` dependency missing in this environment |
| Web App | No prior Web App source archive was present in the inspected Library listing | New single-file HTML/CSS/JS client created; consumes legacy API | Root route + API tests added in this foundation |

## Non-breaking rules

1. Keep one central Core Controller; do not create a second orchestration path.
2. Preserve `CoreController.run_task(skill_id, payload, requested_permissions)`.
3. Preserve `/v1/tasks` request/response shape and existing endpoint names.
4. Keep permission checks before workspace creation and execution.
5. Keep task, evidence, and lifecycle-event identities distinct and traceable.
6. Legacy MCP/provider adapters must call the central Core/API contract; they must not own a competing controller or registry.
7. Unknown legacy contracts remain adapters marked pending until their source and behavior are verified.

## Known compatibility boundary

The v0.6.x controller archive is a separate architecture lineage. Its MCP tools and five-step execution contract are not yet proven to map one-to-one to the v0.2.x Python runtime. Do not claim full backward compatibility until contract mapping and integration tests pass.
