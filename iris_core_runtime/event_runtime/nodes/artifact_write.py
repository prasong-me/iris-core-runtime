"""One immutable scoped workspace write. Never replace an existing target."""
import os
import tempfile
from hashlib import sha256
from ...errors import RuntimeGuardError

def target_name(data):
    digest=data['artifact_sha256']
    if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest) or data.get('target_id')!='report-'+digest:
        raise RuntimeGuardError('EVENT_ARTIFACT_ID_INVALID')
    return 'report-'+digest+'.html'

def run(data,directory):
    if data.get('record_status')!='RECORD_PREPARED':
        raise RuntimeGuardError('EVENT_ARTIFACT_NOT_PREPARED')
    name=target_name(data)
    raw=data['html'].encode('utf-8')
    if sha256(raw).hexdigest()!=data['artifact_sha256'] or len(raw)!=data['bytes'] or data['version_sha256']!=data['artifact_sha256']:
        raise RuntimeGuardError('EVENT_ARTIFACT_BUILD_HASH_MISMATCH')
    # The already-jail-checked job directory is the sole target; no caller path.
    # Use a no-follow source, exclusive atomic link, and never overwrite.
    try:
        fd,tmp=tempfile.mkstemp(prefix='.report-',dir=directory)
        try:
            with os.fdopen(fd,'wb') as stream:
                stream.write(raw);stream.flush();os.fsync(stream.fileno())
            try:
                os.link(tmp,directory/name,follow_symlinks=False)
                disposition='CREATED'
            except FileExistsError:
                disposition='EXISTING_REQUIRES_READBACK'
            parent_fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try: os.fsync(parent_fd)
            finally: os.close(parent_fd)
        finally:
            os.unlink(tmp)
    except OSError as exc:
        raise RuntimeGuardError('EVENT_ARTIFACT_WRITE_FAILED:'+type(exc).__name__) from None
    return {k:v for k,v in data.items() if k!='html'} | {'write_receipt':{'target_id':data['target_id'],'version_sha256':data['version_sha256'],'name':name,'disposition':disposition,'status':'WRITE_ATTEMPT_RECORDED'}}
