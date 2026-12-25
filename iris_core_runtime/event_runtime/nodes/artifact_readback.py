"""Independently read the registered exact target and verify bytes and version."""
import os
import stat
from hashlib import sha256
from ...errors import RuntimeGuardError
from .artifact_write import target_name

def read(data,directory):
    receipt=data.get('write_receipt',{})
    name=target_name(data)
    if receipt.get('target_id')!=data['target_id'] or receipt.get('version_sha256')!=data['version_sha256'] or receipt.get('name')!=name:
        raise RuntimeGuardError('EVENT_ARTIFACT_RECEIPT_MISMATCH')
    try:
        fd=os.open(directory/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size>100000:
                raise RuntimeGuardError('EVENT_ARTIFACT_READBACK_INVALID')
            raw=stream.read(100001)
    except OSError as exc:
        raise RuntimeGuardError('EVENT_ARTIFACT_READBACK_MISSING:'+type(exc).__name__) from None
    digest=sha256(raw).hexdigest()
    if digest!=data['artifact_sha256'] or digest!=data['version_sha256'] or len(raw)!=data['bytes']:
        raise RuntimeGuardError('EVENT_ARTIFACT_READBACK_MISMATCH')
    return raw

def run(data,directory):
    raw=read(data,directory)
    return {**data,'readback_receipt':{'target_id':data['target_id'],'version_sha256':sha256(raw).hexdigest(),'bytes':len(raw),'status':'PERSISTED_READBACK_VERIFIED'}}
