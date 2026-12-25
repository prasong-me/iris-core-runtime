from pathlib import Path
import pytest
from iris_core_runtime import resume
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.event_runtime.contracts import sha
from iris_core_runtime.event_runtime.registry import definition
from iris_core_runtime.event_runtime.runner import Runner

COMMIT='a'*40
BLOB='b'*40
PATH='knowledge/topic.md'

def receipt(step,output,outcome='ok'):
    req=step['host_request']
    return {k:req[k] for k in ('request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256')}|{'output':output,'output_sha256':sha(output),'outcome':outcome}

def locate(query='topic',paths=None):
    paths=paths if paths is not None else [PATH]
    return {'operation':'resume.locate','query':query,'index_source':{'path':resume.INDEX_PATH,'source_commit_sha':COMMIT,'blob_sha':BLOB},'matches':[{'text':p} for p in paths],'indexed_source_paths':paths+['knowledge/unrelated.md']}

def reconstructed(commit=COMMIT,paths=None):
    return {'operation':'resume.reconstruct','repository':resume.REPOSITORY,'source_commit_sha':commit,'index_source':{'path':resume.INDEX_PATH,'source_commit_sha':COMMIT,'blob_sha':BLOB},'sources':[{'path':p,'source_commit_sha':commit,'blob_sha':'c'*40,'content':'actual source text','content_truncated':False} for p in (paths if paths is not None else [PATH])]}

def start(tmp_path):
    return Runner(tmp_path,'default','knowledge-job')

def test_new_workflow_stage_context_resume_receipt(tmp_path):
    r=start(tmp_path)
    a=r.start('knowledge-source-analysis.v1','topic','payload-original')
    assert a['host_request']['request']=={'kind':'tool','tool_name':'resume_locate','arguments':{'query':'topic'}}
    loc=receipt(a,locate())
    b=r.receipt(loc)
    assert b['host_request']['request']=={'kind':'tool','tool_name':'resume_reconstruct','arguments':{'scope_id':'default','paths':[PATH],'source_commit_sha':COMMIT,'sources_only':True}}
    r=start(tmp_path)
    assert r.advance()==b and r.receipt(loc)==b
    c=r.receipt(receipt(b,reconstructed()))
    context=c['host_request']['request']['context']
    assert context['command']=='topic'
    assert context['source_result']['source_commit_sha']==COMMIT
    assert context['source_result']['sources'][0]['content']=='actual source text'
    assert 'index_source' not in context['source_result'] and 'matches' not in context['source_result']
    d=r.receipt(receipt(c,{'answer':'fixture','evidence_refs':[PATH]}))
    assert d['status']=='COMPLETE' and d['ledger']['valid'] and d['payload_id']=='payload-original'
    assert d['next_action']=='RETURN_TO_EXISTING_QUEUE'
    ids={node['node_id'] for node in definition('knowledge-source-analysis.v1')['nodes']}
    assert {'iris.knowledge.search','iris.knowledge.read','iris.knowledge.resume'}<=ids

@pytest.mark.parametrize('paths',[[],['knowledge/a.md','knowledge/b.md','knowledge/c.md']])
def test_no_speculative_source_selection(tmp_path,paths):
    r=start(tmp_path); a=r.start('knowledge-source-analysis.v1','topic')
    b=r.receipt(receipt(a,locate(paths=paths)))
    assert b['status']=='RECOVERY_REQUIRED' and b['error']=='EVENT_KNOWLEDGE_SELECTION_REQUIRED'
    assert b['host_request'] is None

@pytest.mark.parametrize('output',[reconstructed('d'*40),reconstructed(paths=['knowledge/unrelated.md']),reconstructed(paths=[])])
def test_changed_source_or_path_requires_exact_recovery(tmp_path,output):
    r=start(tmp_path); a=r.start('knowledge-source-analysis.v1','topic')
    b=r.receipt(receipt(a,locate())); c=r.receipt(receipt(b,output))
    assert c['status']=='RECOVERY_REQUIRED'
    d=r.recover(c['checkpoint'])
    assert d['host_request']['request']==b['host_request']['request']
    assert d['host_request']['request_id']!=b['host_request']['request_id']
    assert r.receipt(receipt(d,reconstructed()))['host_request']['request']['kind']=='model'

def test_pinned_source_only_actual_handler_no_ledger(monkeypatch):
    calls=[]
    def github_file(path,commit):
        calls.append((path,commit))
        return {'path':path,'source_commit_sha':commit,'blob_sha':BLOB,'content':PATH if path==resume.INDEX_PATH else 'x'*16001,'size':0}
    monkeypatch.setattr(resume,'_github_file',github_file)
    monkeypatch.setattr(resume,'_source_commit',lambda:pytest.fail('must not read main again'))
    monkeypatch.setattr(resume,'get_ledger',lambda *args:pytest.fail('no unrelated ledger read'))
    class Context:
        def resolve_scope(self,s): return Path('.')
    args={'scope_id':'default','paths':[PATH],'source_commit_sha':COMMIT,'sources_only':True}
    out=resume.reconstruct(Context(),args)
    assert calls==[(resume.INDEX_PATH,COMMIT),(PATH,COMMIT)]
    assert out['sources'][0]['content_truncated'] is True
    assert len(out['sources'][0]['content'])==16000
    with pytest.raises(RuntimeGuardError,match='NOT_INDEXED'): resume.reconstruct(Context(),{**args,'paths':['knowledge/unrelated.md']})
