from pathlib import Path
import pytest
from iris_core_runtime import RuntimeConfig,RouteSpec,RuntimeController
from iris_core_runtime.errors import RuntimeGuardError,DuplicateEvidenceError,PathJailViolation,RouteAttemptsExceeded
from iris_core_runtime.evidence import EvidenceLedger
from iris_core_runtime.security import jailed_path

class FakeRunner:
    def __init__(self,outcomes): self.outcomes=list(outcomes); self.calls=0
    def run(self,spec,payload,workspace):
        from iris_core_runtime.routes import RouteResult
        self.calls+=1; ok=self.outcomes.pop(0) if self.outcomes else False
        return RouteResult(spec.route_id,ok,output={'ok':ok},error=None if ok else 'FAIL')

def config(tmp_path,primary='p',secondary='s',max_attempts=2):
    return RuntimeConfig(True,primary,secondary,max_attempts,{'p':RouteSpec('p','python_callable',{'callable':'builtins:print'}),'s':RouteSpec('s','python_callable',{'callable':'builtins:print'})})

def test_two_tier_disabled_fails_closed(tmp_path):
    c=config(tmp_path); c=RuntimeConfig(False,c.primary_route,c.secondary_route,c.max_attempts_on_route,c.routes)
    with pytest.raises(RuntimeGuardError,match='TWO_TIER'): RuntimeController(tmp_path,c)

def test_missing_secondary_fails_closed(tmp_path):
    with pytest.raises(RuntimeGuardError,match='SECONDARY'): RuntimeController(tmp_path,config(tmp_path,secondary=None))

def test_path_jail_rejects_escape(tmp_path):
    with pytest.raises(PathJailViolation): jailed_path(tmp_path,'../outside')

def test_evidence_id_duplicate_rejected(tmp_path):
    ledger=EvidenceLedger(tmp_path); ledger.append('EVENT',{'evidence_id':'same'})
    with pytest.raises(DuplicateEvidenceError): ledger.append('EVENT',{'evidence_id':'same'})
    assert ledger.verify()['valid']

def test_max_attempts_enforced(tmp_path,monkeypatch):
    import iris_core_runtime.controller as mod
    ctl=RuntimeController(tmp_path,config(tmp_path)); fake=FakeRunner([False,False]); monkeypatch.setitem(mod.RUNNERS,'python_callable',fake)
    with pytest.raises(RouteAttemptsExceeded): ctl._run_route('p',{})
    assert fake.calls==2

def test_primary_failure_falls_back_to_secondary(tmp_path,monkeypatch):
    import iris_core_runtime.controller as mod
    from iris_core_runtime.routes import RouteRunner,RouteResult
    class PerRoute(RouteRunner):
        def run(self,spec,payload,workspace): return RouteResult(spec.route_id,spec.route_id=='s')
    monkeypatch.setitem(mod.RUNNERS,'python_callable',PerRoute())
    ctl=RuntimeController(tmp_path,config(tmp_path,max_attempts=1)); result=ctl.dispatch('ev-1',{'x':1})
    assert result['success'] and result['selected_route']=='s'
    assert ctl.ledger.verify()['valid']

def test_dispatch_replay_rejected(tmp_path,monkeypatch):
    import iris_core_runtime.controller as mod
    from iris_core_runtime.routes import RouteRunner,RouteResult
    class Runner(RouteRunner):
        def run(self,spec,payload,workspace): return RouteResult(spec.route_id,True)
    monkeypatch.setitem(mod.RUNNERS,'python_callable',Runner())
    ctl=RuntimeController(tmp_path,config(tmp_path)); ctl.dispatch('unique',{})
    with pytest.raises(DuplicateEvidenceError): ctl.dispatch('unique',{})

def test_primary_route_exception_falls_back_to_secondary(tmp_path,monkeypatch):
    import iris_core_runtime.controller as mod
    from iris_core_runtime.routes import RouteRunner,RouteResult
    class Exploding(RouteRunner):
        def run(self,spec,payload,workspace):
            if spec.route_id=='p': raise ValueError('primary blew up')
            return RouteResult(spec.route_id,True,output={'served':True})
    monkeypatch.setitem(mod.RUNNERS,'python_callable',Exploding())
    ctl=RuntimeController(tmp_path,config(tmp_path,max_attempts=1)); result=ctl.dispatch('ev-exc',{})
    assert result['success'] is True and result['selected_route']=='s'
    assert any('ROUTE_EXCEPTION' in (a['error'] or '') for a in result['attempts'])
    assert ctl.ledger.verify()['valid']

def test_both_routes_exception_records_finished_evidence(tmp_path,monkeypatch):
    import iris_core_runtime.controller as mod
    from iris_core_runtime.routes import RouteRunner
    class Exploding(RouteRunner):
        def run(self,spec,payload,workspace): raise RuntimeError('always down')
    monkeypatch.setitem(mod.RUNNERS,'python_callable',Exploding())
    ctl=RuntimeController(tmp_path,config(tmp_path,max_attempts=1)); result=ctl.dispatch('ev-both',{})
    assert result['success'] is False
    assert result['status'] == 'recovery_pending'
    assert result['recovery']['automatic_retry'] is False
    events=[r['event_type'] for r in ctl.ledger.read_recent(10)]
    assert events==['DISPATCH_STARTED','DISPATCH_RECOVERY_REQUIRED','DISPATCH_FINISHED']
