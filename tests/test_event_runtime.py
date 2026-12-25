import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
import pytest
from iris_core_runtime.api import create_app
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.event_runtime.contracts import sha
from iris_core_runtime.event_runtime.runner import Runner
from iris_core_runtime.event_runtime.registry import definition


def make_receipt(request,output,outcome='ok'):
    receipt={k:request[k] for k in ('request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256')}
    return receipt|{'output':output,'output_sha256':sha(output),'outcome':outcome}


def run(tmp_path,job='job-1',workflow='command-analysis.v1'):
    return Runner(tmp_path,'default',job)


def test_command_flow_resume_receipt_and_loopback(tmp_path):
    runner=run(tmp_path); start=runner.start('command-analysis.v1','Analyze this')
    assert start['status']=='WAITING_HOST'; assert start['host_request']['request']['context']=={'command':'Analyze this'}
    rebuilt=run(tmp_path)
    assert rebuilt.advance()==start
    assert rebuilt.start('command-analysis.v1','Analyze this')==start
    receipt=make_receipt(start['host_request'],{'answer':'result','evidence_refs':[]})
    final=rebuilt.receipt(receipt)
    assert final['status']=='COMPLETE' and final['next_action']=='RETURN_TO_EXISTING_QUEUE'
    assert final['result']['artifact']['semantic_verified'] is False
    assert rebuilt.receipt(receipt)==final and rebuilt.advance()==final
    assert final['payload_id']==start['payload_id'] and final['ledger']['valid']


def test_state_then_model_specific_context(tmp_path):
    runner=run(tmp_path); start=runner.start('runtime-state-analysis.v1','Read state')
    assert start['host_request']['request']=={'kind':'tool','tool_name':'iris_state','arguments':{'scope_id':'default','limit':10}}
    state={'scope_id':'default','ledger':{'valid':True},'entries':[]}
    step=runner.receipt(make_receipt(start['host_request'],state))
    assert step['host_request']['request']['kind']=='model'
    assert step['host_request']['request']['context']=={'command':'Read state','source_result':state}
    final=runner.receipt(make_receipt(step['host_request'],{'answer':'Fixture','evidence_refs':[]}))
    assert final['status']=='COMPLETE'


def test_reject_changed_duplicate_and_correlation(tmp_path):
    runner=run(tmp_path); first=runner.start('command-analysis.v1','a')
    with pytest.raises(RuntimeGuardError,match='IDEMPOTENCY_CONFLICT'): runner.start('command-analysis.v1','b')
    r=make_receipt(first['host_request'],{'answer':'a','evidence_refs':[]})
    with pytest.raises(RuntimeGuardError,match='CORRELATION_FAILED'): runner.receipt({**r,'scope_id':'other'})
    with pytest.raises(RuntimeGuardError,match='HASH_OR_OUTCOME'): runner.receipt({**r,'output_sha256':'x'})
    assert runner.status()==first
    final=runner.receipt(r)
    with pytest.raises(RuntimeGuardError,match='IDEMPOTENCY_CONFLICT'): runner.receipt({**r,'output':{'answer':'different'}})
    assert runner.status()==final


def test_invalid_model_and_host_error_recovery(tmp_path):
    runner=run(tmp_path); waiting=runner.start('command-analysis.v1','a')
    final=runner.receipt(make_receipt(waiting['host_request'],{'answer':''}))
    assert final['status']=='RECOVERY_REQUIRED' and final['result'] is None
    assert runner.advance()==final
    second=run(tmp_path,'job-2'); waiting=second.start('command-analysis.v1','a')
    final=second.receipt(make_receipt(waiting['host_request'],{'error':'unavailable'},'error'))
    assert final['error']=='EVENT_HOST_REPORTED_ERROR'


def test_wrong_source_scope_recovery(tmp_path):
    runner=run(tmp_path); waiting=runner.start('runtime-state-analysis.v1','a')
    result=runner.receipt(make_receipt(waiting['host_request'],{'scope_id':'other','ledger':{'valid':True}}))
    assert result['status']=='RECOVERY_REQUIRED'


def test_job_isolation_and_unknown_workflow(tmp_path):
    runner=run(tmp_path)
    with pytest.raises(RuntimeGuardError,match='NOT_REGISTERED'): runner.start('caller-route','a')
    with pytest.raises(RuntimeGuardError,match='NOT_FOUND'): runner.status()
    with pytest.raises(RuntimeGuardError,match='ID_INVALID'): run(tmp_path,'../escape')
    first=runner.start('command-analysis.v1','a')
    second=run(tmp_path,'job-2').start('command-analysis.v1','b')
    assert first['host_request']['request_id']!=second['host_request']['request_id']


def test_concurrent_start_and_receipt_dedup(tmp_path):
    def start(_): return run(tmp_path).start('command-analysis.v1','same')
    with ThreadPoolExecutor(max_workers=4) as e:
        values=list(e.map(start,range(4)))
    assert all(v==values[0] for v in values)
    receipt=make_receipt(values[0]['host_request'],{'answer':'result','evidence_refs':[]})
    with ThreadPoolExecutor(max_workers=4) as e:
        values=list(e.map(lambda _:run(tmp_path).receipt(receipt),range(4)))
    assert all(v==values[0] for v in values)


def test_state_and_receipt_tampering_detected(tmp_path):
    runner=run(tmp_path); waiting=runner.start('command-analysis.v1','a')
    receipt=make_receipt(waiting['host_request'],{'answer':'x','evidence_refs':[]})
    runner.receipt(receipt)
    with sqlite3.connect(runner.book.path) as c:
        c.execute('UPDATE receipts SET body=?',(json.dumps({**receipt,'outcome':'error'}),))
    with pytest.raises(RuntimeGuardError,match='RECEIPT_INVALID'): runner.status()


def test_registry_node_script_hash(tmp_path):
    reg=definition('runtime-state-analysis.v1')
    assert len(reg['nodes'])==7 and all(len(n['script_sha256'])==64 for n in reg['nodes'])
    assert len({n['node_id'] for n in reg['nodes']})==7


def test_gateway_mcp_roundtrip_and_role_gate(monkeypatch,tmp_path):
    monkeypatch.setenv('IRIS_EVENT_RUNTIME_ENABLED','true')
    monkeypatch.setenv('IRIS_EVENT_ALLOWED_SCOPES','default')
    monkeypatch.setenv('IRIS_API_TOKEN','fixture-secret')
    app=create_app(tmp_path); client=TestClient(app)
    def rpc(name,args,token='fixture-secret'):
        r=client.post('/mcp',headers={'Authorization':'Bearer '+token},json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}})
        body=r.json(); return json.loads(body['result']['content'][0]['text']) if 'result' in body else body
    args={'workflow_id':'command-analysis.v1','command':'task','job_id':'api-job'}
    assert 'EVENT_OPERATOR_ROLE_DENIED' in rpc('iris_event_start',args)['error']['message']
    monkeypatch.setenv('IRIS_EVENT_STATIC_OPERATOR_ENABLED','true')
    assert 'EVENT_SCOPE_DENIED' in rpc('iris_event_start',{**args,'scope_id':'other'})['error']['message']
    first=rpc('iris_event_start',args); assert first['status']=='WAITING_HOST'
    receipt=make_receipt(first['host_request'],{'answer':'fixture','evidence_refs':[]})
    final=rpc('iris_event_receipt',{'job_id':'api-job','receipt':receipt})
    assert final['status']=='COMPLETE'
    assert rpc('iris_event_status',{'job_id':'api-job'})==final
    assert 'iris_event_start' in [t['name'] for t in client.get('/tools').json()['tools']]
    denied=app.state.oauth_store.issue_token('unknown','iris:mcp')['access_token']
    assert 'EVENT_OPERATOR_ROLE_DENIED' in rpc('iris_event_status',{'job_id':'api-job'},denied)['error']['message']


def test_existing_ledger_persist_readback(monkeypatch,tmp_path):
    from iris_core_runtime.event_runtime import gateway
    from iris_core_runtime.tools import ToolContext
    from iris_core_runtime.storage import get_ledger
    monkeypatch.setenv('IRIS_EVENT_RUNTIME_ENABLED','true')
    monkeypatch.setenv('IRIS_EVENT_ALLOWED_SCOPES','default')
    monkeypatch.setenv('IRIS_STORAGE_BACKEND','file')
    ctx=ToolContext(lambda scope:tmp_path/scope)
    args={'job_id':'job-ledger','scope_id':'default'}
    first=gateway.start(ctx,{**args,'workflow_id':'command-analysis.v1','command':'x'})
    with pytest.raises(RuntimeGuardError,match='WRITE_NOT_ENABLED'):gateway.persist(ctx,args)
    monkeypatch.setenv('IRIS_EVENT_LEDGER_WRITE_ENABLED','true')
    with pytest.raises(RuntimeGuardError,match='NOT_DELIVERABLE'):gateway.persist(ctx,args)
    gateway.receipt(ctx,{**args,'receipt':make_receipt(first['host_request'],{'answer':'fixture','evidence_refs':[]})})
    one=gateway.persist(ctx,args);two=gateway.persist(ctx,args)
    assert one==two and one['status']=='PERSISTED_READBACK_VERIFIED'
    assert get_ledger(tmp_path/'default','default').verify()['entries']==1
    assert one['evidence']['payload']['semantic_verified'] is False


def test_registered_fanout_join_provenance_before_model(tmp_path):
    runner=run(tmp_path); start=runner.start('runtime-state-analysis.v2','Read state')
    state={'scope_id':'default','ledger':{'valid':True,'head':'abc'},'entries':[]}
    model=runner.receipt(make_receipt(start['host_request'],state))
    assert model['status']=='WAITING_HOST' and model['host_request']['node_id']=='iris.model.analyze'
    with sqlite3.connect(runner.book.path) as c:
        events=[json.loads(row[0]) for row in c.execute('SELECT body FROM events ORDER BY seq')]
    assert any(e['detail'].get('output_event')=='iris.provenance.recorded' for e in events)
    assert not any(e['type']=='EVENT_JOIN_READY' for e in events)
    resumed=run(tmp_path)
    final=resumed.receipt(make_receipt(model['host_request'],{'answer':'fixture','evidence_refs':[]}))
    assert final['status']=='COMPLETE'
    assert final['result']['artifact']['source_provenance']['source_sha256']==sha(state)
    with sqlite3.connect(runner.book.path) as c:
        events=[json.loads(row[0]) for row in c.execute('SELECT body FROM events ORDER BY seq')]
    assert sum(e['type']=='EVENT_JOIN_READY' for e in events)==1
    assert final['result']['artifact']['semantic_verified'] is False


def test_queue_worker_waiting_host_not_success(monkeypatch):
    from iris_core_runtime.autonomous import AutonomousWorker
    from iris_core_runtime.event_runtime import queue_bridge
    worker=AutonomousWorker('fixture-not-used')
    job={'id':1,'job_type':queue_bridge.JOB_TYPE,'attempts':1,'max_attempts':3,'scope_id':'default'}
    monkeypatch.setattr(worker,'initialize',lambda:None);monkeypatch.setattr(worker,'schedule_recurring',lambda:0)
    monkeypatch.setattr(worker,'claim',lambda:job);monkeypatch.setattr(worker,'execute',lambda _: {'status':'WAITING_HOST'})
    calls=[];monkeypatch.setattr(worker,'hold_event',lambda j,reason:calls.append((j['id'],reason)))
    monkeypatch.setattr(queue_bridge,'reconcile_hold',lambda _:None)
    monkeypatch.setattr(worker,'finish',lambda *_:pytest.fail('Waiting host must not be marked succeeded'))
    result=worker.tick(max_jobs=1); assert calls==[(1,'WAITING_HOST')] and result['jobs'][0]['status']=='WAITING_HOST'


def test_queue_bridge_migration_isolation_and_job_key():
    from pathlib import Path
    from iris_core_runtime.event_runtime import queue_bridge
    migration=Path('supabase/migrations/20261225094600_iris_event_queue_isolation.sql').read_text()
    assert queue_bridge.GATE_MARKER in migration and "job_type in ('news_collect','ledger_verify')" in migration
    assert queue_bridge.job_key('default','job') != queue_bridge.job_key('other','job')
    assert queue_bridge.job_key('default','job') == queue_bridge.job_key('default','job')


def test_existing_queue_requires_real_migration_marker():
    from iris_core_runtime.event_runtime.queue_bridge import require_gate,GATE_MARKER
    class Fake:
        def __init__(self,definition):self.definition=definition
        def execute(self,*args):return self
        def fetchone(self):return {'definition':self.definition}
    with pytest.raises(RuntimeGuardError,match='EDGE_ISOLATION'):require_gate(Fake('unmodified'))
    require_gate(Fake(GATE_MARKER+' job_type'))


def test_registered_recovery_preserves_payload_and_checkpoint(tmp_path):
    runner=run(tmp_path);first=runner.start('command-analysis.v1','task','original-payload-001')
    failed=runner.receipt(make_receipt(first['host_request'],{'answer':''}))
    assert failed['status']=='RECOVERY_REQUIRED' and failed['payload_id']=='original-payload-001'
    with pytest.raises(RuntimeGuardError,match='CHECKPOINT_MISMATCH'):runner.recover('wrong')
    recovered=runner.recover(failed['checkpoint'])
    assert recovered['status']=='WAITING_HOST' and recovered['payload_id']==first['payload_id']
    assert recovered['host_request']['request_id']!=first['host_request']['request_id']
    assert recovered['host_request']['request']==first['host_request']['request']
    final=runner.receipt(make_receipt(recovered['host_request'],{'answer':'fixture valid','evidence_refs':[]}))
    assert final['status']=='COMPLETE' and final['ledger']['entries']>failed['ledger']['entries']


def test_cli_actual_entry_preserves_same_logbook(tmp_path):
    from pathlib import Path
    import subprocess,sys
    cli=Path(__file__).resolve().parents[1]/'scripts/run.py'
    scope=tmp_path/'scopes'/'default'; state=scope/'event-jobs'/'cli-job'
    reg=tmp_path/'registry.json';job=tmp_path/'job.json';receipt=tmp_path/'receipt.json'
    def execute(*args):return subprocess.run([sys.executable,str(cli),*map(str,args)],capture_output=True,text=True,check=True)
    reg.write_text(execute('--describe-workflow','command-analysis.v1').stdout)
    job.write_text(json.dumps({'job_id':'cli-job','scope_id':'default','workflow_id':'command-analysis.v1','command':'demo','payload_id':'original-cli-payload'}))
    common=('--registry',reg,'--job',job,'--state-dir',state)
    first=json.loads(execute(*common).stdout);assert first['status']=='WAITING_HOST'
    receipt.write_text(json.dumps(make_receipt(first['host_request'],{'answer':'fixture','evidence_refs':[]})))
    done=json.loads(execute(*common,'--host-receipt',receipt).stdout)
    assert done['status']=='COMPLETE' and done['payload_id']=='original-cli-payload'
    assert list(scope.rglob('LOGBOOK.sqlite3'))==[state/'LOGBOOK.sqlite3']
    assert done==json.loads(execute(*common,'--host-receipt',receipt).stdout)


def test_fanout_recovery_reuses_provenance_branch(tmp_path):
    runner=run(tmp_path);first=runner.start('runtime-state-analysis.v2','read')
    state={'scope_id':'default','ledger':{'valid':True,'head':'x'},'entries':[]}
    model=runner.receipt(make_receipt(first['host_request'],state))
    failed=runner.receipt(make_receipt(model['host_request'],{'answer':''}))
    retry=runner.recover(failed['checkpoint'])
    assert retry['status']=='WAITING_HOST' and retry['host_request']['request']==model['host_request']['request']
    final=runner.receipt(make_receipt(retry['host_request'],{'answer':'fixture','evidence_refs':[]}))
    assert final['status']=='COMPLETE'
    with sqlite3.connect(runner.book.path) as c:
        events=[json.loads(row[0]) for row in c.execute('SELECT body FROM events ORDER BY seq')]
    assert sum(e['detail'].get('output_event')=='iris.provenance.recorded' for e in events)==1


def test_existing_fastapi_serves_event_workspace_assets(tmp_path):
    client=TestClient(create_app(tmp_path))
    response=client.get('/event.html');assert response.status_code==200
    assert 'IRIS Event Workspace' in response.text and 'event.js' in response.text
    assert client.get('/event.js').status_code==200
    assert client.get('/event.css').status_code==200
    assert 'event.html' in client.get('/command.html').text
