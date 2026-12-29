"""Actual dispatch/Direct Agent adapters using synthetic Gateway wire transport."""
import asyncio
import base64
import hashlib
import json
import sys
import types
from types import SimpleNamespace

import pytest

from iris_core_runtime import openai_runtime
from iris_core_runtime.agent_attempt import recover_agent_attempt_output, resolve_agent_attempt
from iris_core_runtime.controller import RuntimeController, RuntimeConfig
from iris_core_runtime.dispatch_result import recover_dispatch_result
from iris_core_runtime.errors import RuntimeGuardError, DuplicateEvidenceError
from iris_core_runtime.remote_result import retain_remote_output
from iris_core_runtime.routes import RouteSpec
from iris_core_runtime.supabase_http import SupabaseHttpEvidenceLedger


class Gateway:
    """Synthetic transport only; actual gateway handler contract tested in Node."""
    def __init__(self, scope):
        self.scope = scope
        self.rows = {}
        self.objects = {}
        self.operations = []
        self.fail_after_store = False
        self.fail_retention = False
        self.fail_ack = False

    def request(self, method, path, payload=None):
        assert method == "POST"  # no general ledger download for exact result work
        if path == "/ledger/" + self.scope:
            p = payload["payload"]
            eid = p["evidence_id"]
            if eid in self.rows:
                return {"duplicate": True, "evidence_id": eid}
            row = {"id":len(self.rows)+1,"scope_id":self.scope,"event_type":payload["event_type"],
                   "payload":p.copy(),"entry_hash":"a"*64}
            self.rows[eid]=row
            if self.fail_ack and payload["event_type"] in ("DISPATCH_FINISHED","openai_agent_run_completed"):
                raise RuntimeGuardError("synthetic completion response lost")
            return row
        assert path == "/runtime-results/" + self.scope
        op,kind,identity = payload["operation"],payload["kind"],payload["identity"]
        req = payload.get("request_id")
        self.operations.append((op,kind,identity))
        proof = {"valid":True,"integrity":"exact_event_hash_and_previous_link","full_chain_verified":False}
        owner={"scope_id":self.scope,"kind":kind,"identity":identity,"verification":proof}
        if kind=="agent":
            owner["request_id"]=req
            start=self.rows.get(identity+":registered")
            finish=self.rows.get(identity)
            if any(r and r["payload"].get("request_evidence_id")!=req for r in (start,finish)):
                raise RuntimeGuardError("RESULT_EVENT_IDENTITY_CONFLICT")
        else:
            start=self.rows.get(identity)
            finish=self.rows.get(identity+":result")
        if op=="evidence":
            return {**owner,"records":[r for r in (start,finish) if r]}
        if not start:
            raise RuntimeGuardError("RESULT_START_NOT_RECORDED")
        name=self.scope+"/"+kind+"/"+hashlib.sha256(identity.encode()).hexdigest()
        artifact={"kind":"scoped_supabase_object","name":name}
        if op=="retain":
            if self.fail_retention:
                raise RuntimeGuardError("RESULT_BYTES_UNAVAILABLE")
            content=base64.b64decode(payload["content_b64"],validate=True)
            if name in self.objects and self.objects[name]!=content:
                raise RuntimeGuardError("RESULT_OUTPUT_CONFLICT")
            self.objects.setdefault(name,content)
            if self.fail_after_store:
                self.fail_after_store=False
                raise RuntimeGuardError("SUPABASE_GATEWAY_UNAVAILABLE:synthetic response loss")
            return {**owner,"status":"RETAINED_REMOTE","artifact":artifact,"encoding":payload["encoding"],
                    "bytes":len(content),"sha256":hashlib.sha256(content).hexdigest()}
        assert op=="recover"
        if not finish:
            raise RuntimeGuardError("RESULT_COMPLETION_NOT_RECORDED")
        if kind=="agent":
            p=finish["payload"]
            metadata={"artifact":p["output_artifact"],"encoding":"utf8-text",
                      "bytes":p["output_bytes"],"sha256":p["output_sha256"]}
        else:
            metadata={k:v for k,v in finish["payload"]["output_retention"].items() if k!="status"}
        return {**owner,"status":"RECOVERED_EXISTING_OUTPUT",**metadata,
                "content_b64":base64.b64encode(self.objects[name]).decode()}


def config():
    return RuntimeConfig(True,"primary","secondary",1,{
        "primary": RouteSpec("primary","command",{"argv":[sys.executable,"-c","print('synthetic private ไทย')"]}),
        "secondary": RouteSpec("secondary","command",{"argv":[sys.executable,"-c","print('unused')"]}),
    })


def test_remote_dispatch_retains_exact_result_after_ack_loss_and_recovers(tmp_path):
    scope="dispatch-fixture"
    spy=Gateway(scope)
    spy.fail_after_store=True
    controller=RuntimeController(tmp_path,config())
    controller.ledger=SupabaseHttpEvidenceLedger(scope,spy)
    result=controller.dispatch("request-one",{})
    assert result["success"] is True and "output" not in result
    assert result["output_retention"]["status"]=="RETAINED_REMOTE"
    assert len(spy.objects)==1
    assert spy.operations.count(("retain","dispatch","request-one"))==2
    recovered=recover_dispatch_result(tmp_path,controller.ledger,"request-one")
    assert recovered["output"]=="synthetic private ไทย\n"
    assert recovered["full_chain_verified"] is False and recovered["effect_authorized"] is False
    assert "synthetic private" not in json.dumps(spy.rows)
    with pytest.raises(DuplicateEvidenceError):
        controller.dispatch("request-one",{})
    assert len(spy.objects)==1
    with pytest.raises(RuntimeGuardError,match="RESULT_OUTPUT_CONFLICT"):
        retain_remote_output(controller.ledger,"dispatch","request-one",b"other","utf8-text")


def test_remote_dispatch_failure_to_retain_is_recorded_compute_not_a_retry(tmp_path):
    scope="dispatch-fixture"
    spy=Gateway(scope)
    spy.fail_retention=True
    controller=RuntimeController(tmp_path,config())
    controller.ledger=SupabaseHttpEvidenceLedger(scope,spy)
    result=controller.dispatch("request-one",{})
    assert result["success"] is True
    assert result["output_retention"]["status"]=="REMOTE_RESULT_RETENTION_UNRESOLVED"
    assert recover_dispatch_result(tmp_path,controller.ledger,"request-one")["status"]=="RECORDED_DISPATCH_RESULT"
    assert not spy.objects


def install_sdk(monkeypatch, ledger):
    calls=[]
    module=types.ModuleType("agents")
    class Value:
        def __init__(self,**kw): self.__dict__.update(kw)
    module.Agent=module.FunctionTool=module.RunConfig=Value
    module.RunHooks=object
    async def run(agent,*args,run_config,**kw):
        regs=[r["payload"] for r in ledger.client.rows.values() if r["event_type"]=="openai_agent_run_registered"]
        assert len(regs)==1 and regs[0]["trace_id"]==run_config.trace_id
        calls.append(run_config.trace_id)
        return SimpleNamespace(final_output="remote private synthetic ไทย")
    module.Runner=SimpleNamespace(run=run)
    monkeypatch.setitem(sys.modules,"agents",module)
    monkeypatch.setenv("OPENAI_API_KEY","synthetic-test-shim")
    monkeypatch.setenv("IRIS_OPENAI_MODEL","synthetic-model")
    monkeypatch.setattr(openai_runtime,"get_ledger",lambda *_:ledger)
    return calls


@pytest.mark.parametrize("retention_failure,ack_failure",[(False,False),(True,False),(False,True)])
def test_direct_agent_exact_owner_recovery(monkeypatch,tmp_path,retention_failure,ack_failure):
    scope="agent-fixture"
    spy=Gateway(scope)
    spy.fail_retention=retention_failure
    spy.fail_ack=ack_failure
    ledger=SupabaseHttpEvidenceLedger(scope,spy)
    calls=install_sdk(monkeypatch,ledger)
    spec=SimpleNamespace(description="synthetic read",input_schema={"type":"object"},handler=lambda *_:{})
    def execute():
        return asyncio.run(openai_runtime.execute_openai_agent(scope_id=scope,evidence_id="agent-request",
            user_input="synthetic",workspace=tmp_path,tool_context=object(),
            tool_catalog={"iris_ping":spec},max_shell_calls=0))
    if ack_failure:
        with pytest.raises(RuntimeGuardError,match="synthetic completion response lost"):
            execute()
    else:
        result=execute()
        assert result["ledger"]["full_chain_verified"] is False
        expected="REMOTE_RESULT_RETENTION_UNRESOLVED" if retention_failure else "RETAINED_REMOTE"
        assert result["output_retention_status"]==expected
    registration=next(r["payload"] for r in spy.rows.values() if r["event_type"]=="openai_agent_run_registered")
    run_id=registration["run_evidence_id"]
    recovered=recover_agent_attempt_output(tmp_path,SupabaseHttpEvidenceLedger(scope,spy),"agent-request",run_id)
    assert recovered["status"]=="REGISTERED_COMPLETION_RECORDED"
    if retention_failure:
        assert recovered["output_status"]=="REMOTE_RESULT_RETENTION_UNRESOLVED"
        assert not spy.objects
    else:
        assert recovered["private_result"]["final_output"]=="remote private synthetic ไทย"
        assert len(spy.objects)==1
    assert "remote private synthetic" not in json.dumps(spy.rows)
    assert len(calls)==1
