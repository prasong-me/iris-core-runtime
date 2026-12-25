"""Verify the returned model artifact format, never claim semantic truth."""
from ...errors import RuntimeGuardError

def run(data):
    if set(data) != {'answer','evidence_refs'} or not isinstance(data.get('answer'),str) or not data['answer'].strip() or not isinstance(data.get('evidence_refs'),list) or not all(isinstance(x,str) and x for x in data['evidence_refs']):
        raise RuntimeGuardError('EVENT_MODEL_OUTPUT_INVALID')
    return {'answer':data['answer'],'evidence_refs':data['evidence_refs'],'verification':'FORMAT_AND_RECEIPT_ONLY','semantic_verified':False}
