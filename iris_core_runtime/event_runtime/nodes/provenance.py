"""Independent provenance node for a specific source snapshot, not a model decision."""
from ..contracts import sha
from ...errors import RuntimeGuardError

def run(data):
    source=data.get('source_result')
    if not isinstance(source,dict) or source.get('ledger',{}).get('valid') is not True:
        raise RuntimeGuardError('EVENT_PROVENANCE_SOURCE_INVALID')
    return {'scope_id':source['scope_id'],'source_sha256':sha(source),'ledger_head':source['ledger'].get('head'),'source_verification':'HOST_ATTESTED'}
