# IRIS Web App Candidate 0.1.8

## Included
- Capability Discovery, Tool Adapter Contract, allowlisted Python module runtime, and MCP stdio server.
- Provider-neutral `ProviderRequest`, `ProviderResponse`, and `AIProviderAdapter` contract.
- OpenAI Responses API adapter, `ai_provider_dispatch` Tool, and `delegate_ai_task` Skill.
- Separate `dispatch_ai` permission and environment-based `IRIS_OPENAI_API_KEY` / `IRIS_OPENAI_MODEL` configuration.
- Provider connectivity remains `NOT_CHECKED`; configuration alone does not imply a live provider connection.

## Verification
- Python test suite: 49 passed.
- Provider adapter tests use injected fake transports/providers; no external API request was made.
- MCP local stdio smoke test passed in Candidate 0.1.7.

## Boundaries
- Live OpenAI API request, account/model availability, and external provider dispatch are not verified.
- No other provider-specific adapter is implemented yet.
- Prompt and response data are recorded in existing task evidence/workspace; do not send sensitive data unless authorized.
- Not installed or deployed.
