# AWPIC Contract v1

## Purpose

AWPIC (AI Work Package & Instruction Checklist) packages one bounded assignment for a named AI/worker/module. It is a contract and evidence-bearing work artifact, not merely a prompt string.

## Package identity

- `work_package_id`: unique work-package instance.
- `instance_id`: unique package instance identity.
- `composition_id`: deterministic identity for the same component structure, recipient role, and checklist multiplicity.
- `composition_fingerprint`: SHA-256 fingerprint of the normalized composition shape.
- `snapshot_id`: unique immutable package revision snapshot.
- `parent_snapshot_id`: previous snapshot for append-only revision lineage.
- `checklist_item_id`: unique identity for each checklist item.

## Required content

A package carries parent task reference when known, recipient identity/role, objective, scope, exclusions, permissions, prerequisites, context references, complete recipient-specific instructions, expected outputs, acceptance criteria, and uniquely identified checklist items.

## Lifecycle and truthfulness

- `GENERATED`: package exists in the local AWPIC store.
- `ASSIGNED`: recipient identity is set; this is not proof that a message was sent.
- `dispatch_status=NOT_SENT`: no transport is connected or no send event is confirmed.
- `INJECTED`, `ACKNOWLEDGED`, `EXECUTING`, `RETURNED`, `INGESTED`, `VERIFIED`, and `ACCEPTED` require separate real-channel evidence and are not set by this candidate.

## Persistence and evidence

Package snapshots are appended to `data/awpic_packages.jsonl`. Each package mutation creates a new snapshot and retains the previous snapshot ID. Lifecycle evidence is appended to the existing EvidenceStore and references the package and snapshot IDs. EvidenceStore owns `evidence_id` and `created_at`; caller payload cannot override them.

## Execution authority

AWPIC does not create another controller or runtime. Any actual execution continues to pass through the existing `CoreController.run_task()` and its permission gate. This candidate does not implement external AI dispatch or provider execution.
