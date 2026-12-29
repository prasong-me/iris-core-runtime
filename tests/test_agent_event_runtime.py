import asyncio, json, os, subprocess, sys, types
from pathlib import Path
from types import SimpleNamespace

def test_shell_runtime_isolates_sessions(tmp_path):
    script=Path(__file__).parents[1]/"continuity_kernel"/"runtime"/"continuity-agent-runtime.sh"
    env={**os.environ,"CK_HOME":str(tmp_path),"CK_SESSION":"scope-a-task-1"}
    subprocess.run(["sh",str(script),"emit","tool_call_started","OBSERVED",'{"tool":"iris_state"}',"e1"],check=True,env=env)
    subprocess.run(["sh",str(script),"emit","tool_call_completed","OBSERVED",'{"tool":"iris_state"}',"e2"],check=True,env=env)
    other={**env,"CK_SESSION":"scope-b-task-1"}
    subprocess.run(["sh",str(script),"emit","agent_started","OBSERVED","{}","e3"],check=True,env=other)
    a=(tmp_path/"sessions/scope-a-task-1/events.tsv").read_text()
    b=(tmp_path/"sessions/scope-b-task-1/events.tsv").read_text()
    assert "tool_call_started" in a and "tool_call_completed" in a
    assert "agent_started" not in a and "agent_started" in b

def test_agents_sdk_runtime_contract():
    import inspect
    from agents import FunctionTool, RunHooks, Runner
    assert "hooks" in inspect.signature(Runner.run).parameters
    class HookProbe(RunHooks):
        async def on_tool_start(self, context, agent, tool): pass
    async def noop(_ctx, _args): return "ok"
    tool = FunctionTool(
        name="probe", description="SDK contract probe",
        params_json_schema={"type": "object", "properties": {}},
        on_invoke_tool=noop, strict_json_schema=False,
    )
    assert tool.name == "probe"
    assert HookProbe is not None


def test_agent_loop_reuses_catalog_and_dispatch_tools(monkeypatch,tmp_path):
    from iris_core_runtime import openai_runtime
    from iris_core_runtime.tools import ToolSpec
    class FT:
        def __init__(self,**kwargs): self.__dict__.update(kwargs)
    class RH: pass
    class Agent:
        def __init__(self,**kwargs): self.__dict__.update(kwargs)
    class Config:
        def __init__(self,**kwargs): self.__dict__.update(kwargs)
    class Ledger:
        def __init__(self): self.entries=[]
        def append(self,event,payload): self.entries.append({"event_type":event,"payload":payload})
        def verify(self): return {"valid":True,"entries":len(self.entries)}
        def read_recent(self,limit): return self.entries[-limit:]

        def read_snapshot(self, limit):
            return self.verify(), self.read_recent(limit)
    ledger=Ledger(); dispatch_calls=[]; state_reads={"count":0}
    async def fake_run(agent,user_input,*,max_turns,run_config,hooks):
        outputs=[]; await hooks.on_agent_start(None,agent)
        for i,name in enumerate(["iris_state","iris_summaries","iris_state","iris_dispatch","iris_dispatch"]):
            tool=next((t for t in agent.tools if t.name==name),None)
            if tool is None: continue
            args={"scope_id":"scope-a","limit":5} if name!="iris_dispatch" else {"payload":{"unit":i}}
            raw=json.dumps(args); ctx=SimpleNamespace(tool_call_id=f"call-{i}",tool_name=name,tool_arguments=raw)
            await hooks.on_tool_start(ctx,agent,tool); result=await tool.on_invoke_tool(ctx,raw)
            await hooks.on_tool_end(ctx,agent,tool,result); outputs.append(json.loads(result))
        final=json.dumps({"tool_results_returned":outputs}); await hooks.on_agent_end(None,agent,final)
        return SimpleNamespace(final_output=final)
    fake=types.ModuleType("agents"); fake.Agent=Agent; fake.FunctionTool=FT; fake.RunConfig=Config; fake.RunHooks=RH; fake.Runner=SimpleNamespace(run=fake_run)
    monkeypatch.setitem(sys.modules,"agents",fake); monkeypatch.setenv("OPENAI_API_KEY","test"); monkeypatch.setenv("IRIS_OPENAI_MODEL","test")
    monkeypatch.setattr(openai_runtime,"get_ledger",lambda *_:ledger); monkeypatch.setattr(openai_runtime,"storage_backend_name",lambda _: "test")
    def dispatch(_ctx,args): dispatch_calls.append(args); return {"success":True,"evidence_id":args["evidence_id"]}
    monkeypatch.setattr(openai_runtime,"dispatch",dispatch)
    catalog={
      "iris_state":ToolSpec("iris_state","Read state",{"type":"object","properties":{"scope_id":{"type":"string"},"limit":{"type":"integer"}}},lambda _c,a: (_ for _ in ()).throw(RuntimeError("temporary read failure")) if state_reads.update(count=state_reads["count"]+1) is None and state_reads["count"] == 1 else {"scope":a["scope_id"]}),
      "iris_summaries":ToolSpec("iris_summaries","Read summaries",{"type":"object","properties":{"scope_id":{"type":"string"},"limit":{"type":"integer"}}},lambda _c,a:{"scope":a["scope_id"]}),
      "iris_summary_save":ToolSpec("iris_summary_save","Write tool must stay hidden",{"type":"object","properties":{}},lambda _c,a:{"saved":True}),
    }
    result=asyncio.run(openai_runtime.execute_openai_agent(scope_id="scope-a",evidence_id="req-1",user_input="continue",
      workspace=tmp_path,tool_context=object(),tool_catalog=catalog,allow_dispatch=True,max_turns=8,max_dispatch_calls=3))
    assert result["tool_calls_observed"]==5 and result["dispatch_calls"]==2
    assert "temporary read failure" in result["final_output"]
    assert len(dispatch_calls)==2 and dispatch_calls[0]["evidence_id"]!=dispatch_calls[1]["evidence_id"]
    assert result["evidence_read_back"] is True and "iris_summary_save" not in result["final_output"]
    event_file=tmp_path/"continuity-kernel/agent-events/sessions/req-1/events.tsv"
    assert "tool_call_started" in event_file.read_text() and "tool_call_completed" in event_file.read_text()
