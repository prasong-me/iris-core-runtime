"""Exercise actual fitted route/controller with synthetic HTTPS transport only."""
import io
import json
import sys
import tempfile
from pathlib import Path
from types import ModuleType
from urllib.error import HTTPError
from unittest.mock import patch
from iris_core_runtime.controller import RuntimeController,RuntimeConfig
from iris_core_runtime.routes import RouteSpec

class Response:
    def __init__(self,status,body=None,err=None):
        self.status=status;self.body=body;self.err=err
    def __enter__(self):return self
    def __exit__(self,*a):return False
    def read(self,limit):
        assert limit==1_000_000
        if self.err:raise self.err
        return self.body

def command(label):
    return RouteSpec(label,"command",{"argv":[sys.executable,"-c","from pathlib import Path; Path('secondary.txt').write_text('ran'); print('safe fixture')"]})

def https(label="primary",url="https://example.invalid/synthetic"):
    return RouteSpec(label,"http_json",{"url":url})

def run(workspace,primary,max_attempts=1):
    c=RuntimeController(workspace,RuntimeConfig(True,"primary","secondary",max_attempts,
        {"primary":primary,"secondary":command("secondary")}))
    out=c.dispatch("synthetic",{"payload":"fixture"})
    return out,c

def test_dispatch_effect_boundary():
    cases=[]
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        for code,error,name in [(202,TimeoutError("body interrupted"),"accepted-timeout"),
                                (200,None,"successful-invalid-utf8")]:
            ws=root/name
            resp=Response(code,b"\xff" if error is None else None,error)
            with patch("urllib.request.urlopen",return_value=resp) as spy:
                out,c=run(ws,https(),max_attempts=3)
            assert spy.call_count==1 and not (ws/"secondary.txt").exists()
            assert out["status"]=="recovery_pending"
            assert out["recovery"]["cause"]=="ROUTE_ACKNOWLEDGED_OUTPUT_UNAVAILABLE"
            assert out["attempts"][0]["returncode"]==code
            assert out["attempts"][0]["effect_observation"]=="HTTP_ACKNOWLEDGED_OUTPUT_UNAVAILABLE"
            assert out["prior_effect_unresolved"] is True
            assert c.ledger.read_recent(1)[0]["payload"]["recovery"]==out["recovery"]
            cases.append(name+": observed success status but unavailable body does not submit another effect")
        ws=root/"before"
        with patch("urllib.request.urlopen",side_effect=AssertionError("must not call")) as spy:
            out,c=run(ws,https(url="http://example.invalid"))
        assert spy.call_count==0 and out["selected_route"]=="secondary"
        assert out["attempts"][0]["effect_observation"]=="NOT_INVOKED"
        assert out["prior_effect_unresolved"] is False
        cases.append("invalid HTTPS configuration has no invocation; original fallback preserved")
        ws=root/"no-ack"
        with patch("urllib.request.urlopen",side_effect=TimeoutError("no response")) as spy:
            out,c=run(ws,https(),max_attempts=2)
        assert spy.call_count==2 and out["selected_route"]=="secondary"
        assert out["attempts"][0]["effect_observation"]=="HTTP_OUTCOME_UNKNOWN"
        assert out["prior_effect_unresolved"] is True
        cases.append("no HTTP acknowledgment: original configured unknown retry remains visible, not certified safe")
        ws=root/"error-status"
        err=HTTPError("https://example.invalid",503,"synthetic error",{},io.BytesIO(b""))
        with patch("urllib.request.urlopen",side_effect=err) as spy:
            out,c=run(ws,https())
        assert spy.call_count==1 and out["selected_route"]=="secondary"
        assert out["attempts"][0]["effect_observation"]=="HTTP_ERROR_RESPONSE_EFFECT_UNKNOWN"
        assert out["attempts"][0]["returncode"]==503
        assert out["prior_effect_unresolved"] is True
        cases.append("HTTP error response is not proof of no side effect")
        ws=root/"command-nonzero"
        p=RouteSpec("primary","command",{"argv":[sys.executable,"-c",
            "from pathlib import Path; Path('primary.txt').write_text('ran'); raise SystemExit(1)"]})
        out,c=run(ws,p)
        assert (ws/"primary.txt").exists() and (ws/"secondary.txt").exists()
        assert out["attempts"][0]["effect_observation"]=="PROCESS_EXIT_NONZERO_EFFECT_UNKNOWN"
        assert out["prior_effect_unresolved"] is True
        cases.append("real harmless local command nonzero after side effect is not no-effect proof")
        ws=root/"python-error"
        mod=ModuleType("fixture_module")
        def fail(payload,workspace):
            (workspace/"primary.txt").write_text("ran")
            raise ValueError("fixture")
        mod.fail=fail
        sys.modules["fixture_module"]=mod
        out,c=run(ws,RouteSpec("primary","python_callable",{"callable":"fixture_module:fail"}))
        assert (ws/"primary.txt").exists() and out["selected_route"]=="secondary"
        assert out["attempts"][0]["effect_observation"]=="CALLABLE_OUTCOME_UNKNOWN"
        cases.append("actual callable path throws after synthetic side effect; original fallback remains distinguishable")
        ws=root/"limit"
        with patch("urllib.request.urlopen",return_value=Response(200,b"a"*1_000_000)):
            out,c=run(ws,https())
        assert out["selected_route"]=="primary" and not (ws/"secondary.txt").exists()
        assert out["attempts"][0]["response_capture"]=="AT_CAPTURE_LIMIT"
        assert out["attempts"][0]["effect_observation"]=="HTTP_SUCCESS_RESPONSE"
        cases.append("body at existing cap has explicit bounded-capture status, not full-response proof")
        ws=root/"accepted"
        with patch("urllib.request.urlopen",return_value=Response(202,b"accepted")):
            out,c=run(ws,https())
        assert out["status"]=="succeeded" and out["attempts"][0]["effect_observation"]=="HTTP_ACCEPTED_RESPONSE"
        cases.append("existing successful adapter return is preserved; 202 observed as acceptance")
    print(json.dumps({"classification":"ACTUAL_CONTROLLER_SYNTHETIC_HTTPS_LOCAL_OPERATIONS",
        "passed":len(cases),"cases":cases,"real_https":False,"production_modified":False,
        "target_idempotency_proven":False,"old_tests_repeated":False},indent=2))
if __name__=="__main__":test_dispatch_effect_boundary()
