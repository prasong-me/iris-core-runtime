"""Join-specific verification contract; retains the original v1 verifier unchanged."""
from .verify import run
from ...errors import RuntimeGuardError


def run_join(data):
    if set(data) != {'candidate','provenance'} or not isinstance(data['provenance'],dict):
        raise RuntimeGuardError('EVENT_JOIN_INPUT_INVALID')
    evidence=data['provenance']
    if evidence.get('source_verification')!='HOST_ATTESTED' or not isinstance(evidence.get('source_sha256'),str):
        raise RuntimeGuardError('EVENT_PROVENANCE_UNVERIFIED')
    return {**run(data['candidate']),'source_provenance':evidence}
