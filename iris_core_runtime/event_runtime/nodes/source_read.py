"""Read node: request only the registry-authorized read-only runtime tool."""
def request(data, scope_id):
    return {'kind':'tool','tool_name':'iris_state','arguments':{'scope_id':scope_id,'limit':10}}


def result(data, output):
    from ...errors import RuntimeGuardError
    if output.get('scope_id') != data['scope_id'] or not isinstance(output.get('ledger'),dict) or output['ledger'].get('valid') is not True:
        raise RuntimeGuardError('EVENT_SOURCE_RECEIPT_INVALID')
    return {'command':data['command'],'source_result':output,'source_evidence_status':'HOST_ATTESTED'}
