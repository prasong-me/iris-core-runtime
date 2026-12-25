from hashlib import sha256
from pathlib import Path
import pytest
from iris_core_runtime.event_runtime.runner import Runner
from iris_core_runtime.event_runtime import gateway
from iris_core_runtime.event_runtime.nodes import artifact_write
from iris_core_runtime.event_runtime.contracts import sha
from iris_core_runtime.errors import RuntimeGuardError


def start(root):
    r=Runner(root,'default','report-job')
    return r,r.start('report-artifact.v1','Create a report','original-payload')

def receipt(step):
    out={'answer':'Hello <script>alert(1)</script>','evidence_refs':['<img src=x>','fixture']}
    req=step['host_request']
    return {k:req[k] for k in ('request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256')}|{'output':out,'output_sha256':sha(out),'outcome':'ok'}

def test_real_workspace_file_readback_preview_and_manifest(tmp_path,monkeypatch):
    r,a=start(tmp_path); rec=receipt(a); b=r.receipt(rec)
    assert b['status']=='COMPLETE' and b['payload_id']=='original-payload' and b['ledger']['valid']
    art=b['result']['artifact']; target=r.book.directory/art['write_receipt']['name']; before=target.read_bytes()
    assert sha256(before).hexdigest()==art['artifact_sha256']==art['readback_receipt']['version_sha256']
    assert b'&lt;script&gt;' in before and b'<script>' not in before and b'<img' not in before
    assert art['record_status']=='RECORD_PREPARED' and art['readback_receipt']['status']=='PERSISTED_READBACK_VERIFIED'
    assert b['result']['manifest']['final_checkpoint_ref']==b['checkpoint'] and b['result']['manifest']['payload_id']=='original-payload' and b['result']['manifest']['target_id']==art['target_id']
    assert art['delivery_status']=='DELIVERY_READY' and art['publish_status']=='NOT_AUTHORIZED' and art['preview_receipt']['visual_verified'] is False
    assert Runner(tmp_path,'default','report-job').receipt(rec)==b
    assert target.read_bytes()==before and len(list(r.book.directory.glob('report-*.html')))==1
    monkeypatch.setenv('IRIS_EVENT_RUNTIME_ENABLED','true');monkeypatch.setenv('IRIS_EVENT_ALLOWED_SCOPES','default')
    class Context:
        def resolve_scope(self,scope): assert scope=='default';return tmp_path
    p=gateway.preview(Context(),{'job_id':'report-job','scope_id':'default'})
    assert p['html']==before.decode() and p['target_id']==art['target_id']
    target.write_text('tampered')
    with pytest.raises(RuntimeGuardError,match='READBACK_MISMATCH'):
        gateway.preview(Context(),{'job_id':'report-job'})

@pytest.mark.parametrize('damage',['missing','wrong','wrong_receipt','symlink'])
def test_bad_readback_never_delivers(tmp_path,monkeypatch,damage):
    r,a=start(tmp_path); original=artifact_write.run
    def damaged(data,directory):
        out=original(data,directory); path=directory/out['write_receipt']['name']
        if damage=='missing':path.unlink()
        if damage=='wrong':path.write_text('different')
        if damage=='wrong_receipt':out['write_receipt']['target_id']='wrong'
        if damage=='symlink':
            path.unlink();path.symlink_to(tmp_path/'unrelated')
        return out
    from iris_core_runtime.event_runtime.runner import WORKSPACE
    monkeypatch.setitem(WORKSPACE,'iris.artifact.write',damaged)
    b=r.receipt(receipt(a))
    assert b['status']=='RECOVERY_REQUIRED' and b['result'] is None and b['ledger']['valid']
    assert 'READBACK' in b['error'] or 'RECEIPT_MISMATCH' in b['error']
    assert r.advance()==b

def test_existing_conflicting_file_not_overwritten(tmp_path):
    r,a=start(tmp_path)
    from iris_core_runtime.event_runtime.nodes import artifact_build, artifact_prepare
    from iris_core_runtime.event_runtime.nodes import verify
    data=artifact_prepare.run(artifact_build.run(verify.run(receipt(a)['output'])))
    path=r.book.directory/artifact_write.target_name(data);path.write_text('existing')
    b=r.receipt(receipt(a));assert b['status']=='RECOVERY_REQUIRED' and path.read_text()=='existing'

def test_mcp_workspace_preview_auth_and_persistence_gate(tmp_path,monkeypatch):
    import json
    from fastapi.testclient import TestClient
    from iris_core_runtime.api import create_app
    for key,val in {'IRIS_EVENT_RUNTIME_ENABLED':'true','IRIS_EVENT_ALLOWED_SCOPES':'default','IRIS_API_TOKEN':'fixture-secret','IRIS_EVENT_STATIC_OPERATOR_ENABLED':'true','IRIS_STORAGE_BACKEND':'file','IRIS_EVENT_LEDGER_WRITE_ENABLED':'true'}.items():monkeypatch.setenv(key,val)
    client=TestClient(create_app(tmp_path))
    def rpc(name,args):
        body=client.post('/mcp',headers={'Authorization':'Bearer fixture-secret'},json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}}).json()
        return json.loads(body['result']['content'][0]['text']) if 'result' in body else body
    args={'job_id':'api-artifact','scope_id':'default'}
    a=rpc('iris_event_start',{**args,'workflow_id':'report-artifact.v1','command':'Create report'})
    assert 'NOT_DELIVERABLE' in rpc('iris_event_preview',args)['error']['message']
    b=rpc('iris_event_receipt',{**args,'receipt':receipt(a)});assert b['status']=='COMPLETE'
    assert 'fixture' in rpc('iris_event_preview',args)['html']
    assert 'EVENT_SCOPE_DENIED' in rpc('iris_event_preview',{**args,'scope_id':'other'})['error']['message']
    assert rpc('iris_event_persist',args)['evidence']['payload']['artifact_readback']['status']=='PERSISTED_READBACK_VERIFIED'
    target=next(tmp_path.rglob('report-*.html'));target.write_text('bad')
    assert 'READBACK_MISMATCH' in rpc('iris_event_persist',args)['error']['message']
    assert 'READBACK_MISMATCH' in rpc('iris_event_preview',args)['error']['message']
