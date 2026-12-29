"""Synthetic local work; real original controller/routes/ledger in fitted copy."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from iris_core_runtime.controller import RuntimeConfig, RuntimeController
from iris_core_runtime.evidence import EvidenceLedger
from iris_core_runtime.errors import DuplicateEvidenceError
from iris_core_runtime.routes import RouteSpec
from iris_core_runtime.dispatch_result import recover_dispatch_result

def synthetic_result(payload, workspace):
    with (workspace/"calls.txt").open("a") as out:
        out.write("once\n")
    return {"data": payload["text"], "value": [1,True,None]}

def synthetic_command_config():
    return RuntimeConfig(True, "primary", "secondary", 1, {
        "primary":RouteSpec("primary","python_callable",{"callable":"test_dispatch_result_r52:synthetic_result"}),
        "secondary":RouteSpec("secondary","command",{"argv":[sys.executable,"-c","print('not-called')"]}),
    })

def child(root, mode):
    controller=RuntimeController(root, synthetic_command_config())
    if mode in {"before","after"}:
        class StopLedger(EvidenceLedger):
            def append(self,event_type,payload):
                if event_type == "DISPATCH_FINISHED" and mode == "before":
                    os._exit(17)
                result=super().append(event_type,payload)
                if event_type == "DISPATCH_FINISHED" and mode == "after":
                    os._exit(18)
                return result
        controller.ledger=StopLedger(root)
    controller.dispatch("request-one",{"text":"ไทย😀"})
    raise AssertionError("child unexpectedly returned")

def test_dispatch_result_owner():
    cases=[]
    with tempfile.TemporaryDirectory() as work:
        root=Path(work)
        for mode,code in [("before",17),("after",18)]:
            ws=root/mode
            run=subprocess.run([sys.executable,__file__,str(ws),mode],check=False,env={**os.environ, "PYTHONPATH":str(Path(__file__).resolve().parents[1])})
            assert run.returncode == code
            c=RuntimeController(ws,synthetic_command_config())
            recovered=c.recover_result("request-one")
            assert (ws/"calls.txt").read_text()=="once\n"
            assert len(list((ws/"dispatch-results").iterdir()))==1
            if mode=="before":
                assert recovered=={"status":"STARTED_RESULT_UNRESOLVED"}
                cases.append("process exits before finish append: orphan not promoted, no second compute")
            else:
                assert recovered["output"]=={"data":"ไทย😀","value":[1,True,None]}
                assert recovered["output_status"]=="RECOVERED_EXISTING_OUTPUT"
                assert recovered["effect_authorized"] is False
                cases.append("process exits after finish append: restarted owner returns exact retained result")
                try:
                    c.dispatch("request-one",{"text":"other"})
                    raise AssertionError("duplicate dispatch executed")
                except DuplicateEvidenceError: pass
                assert (ws/"calls.txt").read_text()=="once\n"
                cases.append("original duplicate dispatch prohibition preserved")
                for i in range(101):
                    c.ledger.append("fixture_event",{"evidence_id":f"later-{i}"})
                assert c.recover_result("request-one")["output"]=={"data":"ไทย😀","value":[1,True,None]}
                cases.append("local exact result works beyond original 100-entry snapshot")
        class Window:
            def __init__(self,entries,count):self.entries=entries;self.count=count
            def read_snapshot(self,limit):return {"valid":True,"entries":self.count},self.entries
        legacy={"event_type":"DISPATCH_FINISHED","payload":{"evidence_id":"old:result",
            "correlation_id":"old","status":"succeeded","success":True,"selected_route":"primary","attempts":[]}}
        start={"event_type":"DISPATCH_STARTED","payload":{"evidence_id":"old"}}
        answer=recover_dispatch_result(root,Window([legacy],101),"old")
        assert answer["status"]=="RECORDED_DISPATCH_RESULT" and "output" not in answer
        assert recover_dispatch_result(root,Window([],101),"old")["status"]=="OWNER_WINDOW_INCOMPLETE"
        assert recover_dispatch_result(root,Window([start],1),"old")["status"]=="STARTED_RESULT_UNRESOLVED"
        cases.append("remote window observation reports actual legacy metadata only, missing history unresolved")
        # Original real command runner returns stdout; candidate records exact text only.
        ws=root/"command"
        cmd=RuntimeConfig(True,"primary","secondary",1,{
            "primary":RouteSpec("primary","command",{"argv":[sys.executable,"-c","print('synthetic')"]}),
            "secondary":RouteSpec("secondary","command",{"argv":[sys.executable,"-c","print('unused')"]}),
        })
        c=RuntimeController(ws,cmd)
        f=c.dispatch("cmd",{})
        assert f["success"] and "output" not in f and f["output_retention"]["status"]=="RETAINED_LOCAL"
        assert c.recover_result("cmd")["output"]=="synthetic\n"
        cases.append("actual command runner stdout recovered privately without exposing raw data in ledger")
    print(json.dumps({"classification":"SYNTHETIC_LOCAL_OPERATIONS_REAL_CONTROLLER_AND_OWNER",
        "passed":len(cases),"cases":cases,"real_http":False,"production_modified":False,
        "model_invoked":False,"remote_owner_stub_only":True},indent=2,ensure_ascii=False))
if __name__=="__main__":
    if len(sys.argv)==3:child(Path(sys.argv[1]),sys.argv[2])
    else:test_dispatch_result_owner()


def test_existing_rest_and_mcp_dispatch_share_owner_receipt(monkeypatch, tmp_path):
    """Actual existing REST/MCP adapters expose only owner result metadata."""
    import hashlib
    from fastapi.testclient import TestClient
    from iris_core_runtime.api import create_app
    monkeypatch.setenv("IRIS_API_TOKEN", "dispatch-fixture-token")
    monkeypatch.setenv("IRIS_STORAGE_BACKEND", "file")
    monkeypatch.setenv("IRIS_PRIMARY_ROUTE", "primary")
    monkeypatch.setenv("IRIS_SECONDARY_ROUTE", "secondary")
    private_fixture = "private-route-output-fixture"
    routes = {
        "primary": {"kind": "command", "config": {"argv": [sys.executable, "-c", f"print({private_fixture!r})"]}},
        "secondary": {"kind": "command", "config": {"argv": [sys.executable, "-c", "print('unused')"]}},
    }
    monkeypatch.setenv("IRIS_ROUTES", json.dumps(routes))
    headers = {"Authorization": "Bearer dispatch-fixture-token"}
    client = TestClient(create_app(tmp_path))
    exact = (private_fixture + "\n").encode()
    args = {"scope_id": "dispatch-owner-fixture", "payload": {"op": "fixture"}}
    rest = client.post("/run", headers=headers, json={**args, "evidence_id": "rest-fixture"})
    mobile = client.post("/command", headers=headers, json={"scope_id": args["scope_id"], "evidence_id": "command-fixture", "command": "fixture owner operation"})
    mcp = client.post("/mcp", headers=headers, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "iris_dispatch", "arguments": {**args, "evidence_id": "mcp-fixture"}},
    })
    for resp in (rest, mobile, mcp):
        assert resp.status_code == 200, resp.text
        assert private_fixture not in resp.text
    result = json.loads(mcp.json()["result"]["content"][0]["text"])
    for data in (rest.json(), mobile.json(), result):
        assert data["success"] is True and data["prior_effect_unresolved"] is False
        assert data["output_retention"]["status"] == "RETAINED_LOCAL"
        assert data["output_retention"]["sha256"] == hashlib.sha256(exact).hexdigest()
        assert data["attempts"][0]["effect_observation"] == "PROCESS_EXIT_ZERO"
        assert "output" not in data
    state = client.get("/state/" + args["scope_id"], headers=headers)
    assert state.status_code == 200
    assert state.json()["ledger"]["valid"] is True
    assert private_fixture not in state.text
    assert {e["payload"]["evidence_id"] for e in state.json()["entries"] if e["event_type"] == "DISPATCH_FINISHED"} == {"rest-fixture:result", "command-fixture:result", "mcp-fixture:result"}
    assert client.get("/state/" + args["scope_id"]).status_code == 401
    for artifact in tmp_path.rglob("*.result"):
        assert artifact.stat().st_mode & 0o077 == 0
        assert artifact.read_bytes() == exact
    assert len(list(tmp_path.rglob("*.result"))) == 3
