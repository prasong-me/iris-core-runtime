# IRIS Conversation Archive Ingestion — Access Boundary

**Recorded:** 2026-12-13  
**Status:** `BLOCKED_PARTIAL_SOURCE_ACCESS`  
**Purpose:** Record what the current connected tools can and cannot enumerate before any conversation-derived knowledge is imported.

## Source inventory

| Source | Access observed | Coverage | Import decision |
|---|---|---|---|
| Current conversation | Full messages visible in the active thread | Current thread only | Available as `USER-SOURCE` with message position in this thread |
| Recoverable personal context | Search tool returns selected saved facts and prior-conversation summaries | Not a complete transcript archive; no stable chat IDs/message offsets for every source | Use only as `RECOVERED_SUMMARY`; never represent as verbatim |
| Conversation/Library file search | Search can retrieve indexed files and selected conversation/library artifacts | Search results are not a complete inventory of all chat rooms | Import only with exact file citation and source metadata |
| ChatGPT chat history enumeration/export | No connected tool exposed a complete list of all conversations, message counts, raw message bodies, or stable per-message offsets in this task | `UNKNOWN` / inaccessible through current connectors | Do not claim complete archive ingestion |
| EKAR | Available as an indexed Library artifact | Working reference with explicit source limits; prior windows 1–15 are summaries, not full transcripts; window 9 detail is UNKNOWN | Use as a seed index, not a substitute for source transcripts |

## Source classification

- `USER-SOURCE`: text directly supplied by the user in an accessible message or source file.
- `OBSERVED-GITHUB`: repository facts read from the connected GitHub API.
- `ASSISTANT-ENGINEERING-NOTE`: implementation interpretation; not user policy.
- `UNKNOWN`: source or coverage cannot be verified.
- `RECOVERED_SUMMARY`: a summary of earlier conversations; never label as verbatim user text.

## Ingestion rules

1. Preserve raw transcript files as immutable source artifacts before extracting facts.
2. Attach source conversation ID, title, timestamp, speaker, and message offset when those fields are actually available.
3. If any of those fields are unavailable, store the missing field as `UNKNOWN`; do not synthesize identifiers or positions.
4. Preserve conflicting user statements as separate source records; do not silently select a winner.
5. Keep assistant interpretations separate from user-authored statements.
6. A search result or memory summary does not establish complete archive coverage.
7. Do not mark ingestion complete until a complete source inventory is reconciled against per-conversation processing outcomes.

## Current result

- Complete conversation inventory: `BLOCKED` — no chat-history enumeration/export connector is available in the current tool set.
- Raw transcript preservation: `NOT_RUN` — no complete raw transcript export is available to preserve.
- Recoverable summaries and Library sources: `PARTIALLY_SEARCHED` — selected EKAR, architecture register, structural atlas, and cleanup records were retrieved.
- General-purpose eight-step workflow: `UNKNOWN_BLOCKED` — no source-backed ordered eight-step workflow was established.
- FLOW_2: `DECLARED / DOCUMENT-LEVEL MAPPING` — eight entries mapped to ADAPTER_02–ADAPTER_09 in the Library's *IRIS Component & Adapter Register.md*, Section 3. This is not proof of live execution and is not the general user workflow.
- Workflow activation: `DISABLED` by default.

## Required source to continue full archive ingestion

A ChatGPT data export containing the original conversation records is required. Import must preserve the original export files and create a separate extracted index. Until then, this record must remain partial and no completeness claim is permitted.
