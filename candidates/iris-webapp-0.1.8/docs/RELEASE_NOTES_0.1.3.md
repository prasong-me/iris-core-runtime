# IRIS Web App Candidate 0.1.3

## Delivery

- AWPIC work-package creation, listing, detail retrieval, assignment metadata, and checklist update API.
- AWPIC screen added to responsive desktop/mobile navigation.
- Append-only package revision snapshots with Work Package ID, Instance ID, Composition ID/fingerprint, Snapshot ID, parent snapshot reference, and checklist item IDs.
- AWPIC lifecycle evidence recorded in the existing EvidenceStore.
- EvidenceStore now reserves system-generated `evidence_id` and `created_at` against caller override.

## Verification

- Python test suite: 31 passed.
- Browser JavaScript syntax: passed.
- ZIP integrity: verified during packaging.

## Boundaries

- Assignment is not external dispatch: status is `ASSIGNED`, dispatch status is `NOT_SENT`.
- No external AI injection, acknowledgement, provider execution, or returned artifact is claimed.
- No second Core Controller was created. Existing `CoreController.run_task()` remains the only execution entry point.
- Local JSONL persistence only; production database integration, multi-user isolation, and deployment remain unverified.
