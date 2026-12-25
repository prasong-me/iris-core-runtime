"""Assemble a manifest only from verified readback and preview evidence."""
from ...errors import RuntimeGuardError

def run(data):
    for key,status in [('readback_receipt','PERSISTED_READBACK_VERIFIED'),('preview_receipt','STATIC_PREVIEW_CHECKED')]:
        receipt=data.get(key,{})
        if receipt.get('status')!=status or receipt.get('target_id')!=data['target_id'] or receipt.get('version_sha256')!=data['version_sha256']:
            raise RuntimeGuardError('EVENT_DELIVERY_ACCEPTANCE_MISSING')
    return {'artifact':{**data,'delivery_status':'DELIVERY_READY','publish_status':'NOT_AUTHORIZED'},'delivery_status':'READY_FOR_HOST'}
