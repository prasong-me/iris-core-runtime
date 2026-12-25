import base64
import hashlib
import io
import json
import urllib.error
from types import SimpleNamespace
import pytest
from iris_core_runtime import resume
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.tools import ToolContext

COMMIT='a'*40

def blob(text):
    b=text.encode(); return {'type':'file','encoding':'base64','content':base64.b64encode(b).decode(),'size':len(b),'sha':hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()}


def test_pin_and_cache_revalidate(monkeypatch,tmp_path):
    resume._CACHE.clear(); calls=[]
    def get(path,etag=None):
        calls.append((path,etag))
        if '/commits/' in path:return {'sha':COMMIT},None,False
        return (None,etag,True) if etag else (blob('index'),'"etag"',False)
    monkeypatch.setattr(resume,'_github_get',get)
    ctx=ToolContext(lambda _:tmp_path)
    a=resume.load(ctx,{}); b=resume.load(ctx,{})
    assert a==b and a['source']['source_commit_sha']==COMMIT
    assert calls[-1][0].endswith('?ref='+COMMIT) and calls[-1][1]=='"etag"'


def test_403_no_retry_or_secret_leak(monkeypatch):
    calls=[]
    class Opener:
        def open(self,r,timeout):
            calls.append(r)
            raise urllib.error.HTTPError(r.full_url,403,'secret payload',{'X-RateLimit-Remaining':'0'},io.BytesIO(b'secret'))
    monkeypatch.setattr(resume.urllib.request,'build_opener',lambda *_:Opener())
    monkeypatch.setenv('IRIS_RESUME_GITHUB_TOKEN','fixture-token')
    with pytest.raises(RuntimeGuardError,match='RATE_LIMIT') as e: resume._source_commit()
    assert 'fixture-token' not in str(e.value) and len(calls)==1
    assert calls[0].get_method()=='GET' and calls[0].get_header('Authorization')=='Bearer fixture-token'


def test_resume_passes_pin_and_reconstruction(monkeypatch,tmp_path):
    resume._CACHE.clear(); calls=[]
    def get(path,etag=None):
        calls.append(path)
        return ({'sha':COMMIT},None,False) if '/commits/' in path else (blob('actual context'),None,False)
    monkeypatch.setattr(resume,'_github_get',get)
    monkeypatch.setenv('IRIS_STORAGE_BACKEND','file')
    seen={}
    class Controller:
        def __init__(self,*args):pass
        def dispatch(self,evidence_id,payload): seen.update(payload);return {'success':True}
    monkeypatch.setattr('iris_core_runtime.controller.RuntimeController',Controller)
    monkeypatch.setattr('iris_core_runtime.tools.dispatch_config',lambda:None)
    result=resume.continue_work(ToolContext(lambda _:tmp_path),{'task':'do it','paths':['knowledge/a.md'],'allow_dispatch':True,'evidence_id':'r1'})
    assert seen['source_commit_sha']==COMMIT
    assert seen['context_bundle']==result['reconstruction']
    assert sum('/commits/' in p for p in calls)==1
    assert all(p.endswith('?ref='+COMMIT) for p in calls[1:])
