# Continuity Agent Runtime

The existing OpenAI Agents SDK owns the model/tool loop. The Shell Runtime records observable lifecycle events and never interrupts private model reasoning.

1. The IRIS Tool Catalog supplies explicitly allowlisted read-only function tools.
2. The existing IRIS Dispatch is exposed only when `allow_dispatch=true`. Each call gets a unique evidence ID and is bounded by `max_dispatch_calls` (0-8).
3. Each tool result is returned to the same Agents SDK run. The model can call the same tool again, choose another tool, dispatch another work unit, or finish.
4. RunHooks observe model request/response boundaries, agent lifecycle, handoffs, and tool start/end. Only hashes, names, token counts, and lengths are recorded, not raw prompts, arguments, outputs, or private reasoning.
5. Shell event logs are isolated by scope workspace and session ID. The existing IRIS evidence ledger receives lifecycle records and final run evidence.
6. Tool errors are returned as tool results so independent work may continue where possible. Event logging failures are reported as warnings and do not abort the agent loop.

Mutating Catalog tools are not directly exposed to the model. Dispatch remains opt-in and bounded. This integration does not claim independent verification of the user's task.
