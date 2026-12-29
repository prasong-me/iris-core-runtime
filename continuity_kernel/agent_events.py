"""Observable Agents SDK lifecycle events bridged to the Shell Runtime."""
from __future__ import annotations
import asyncio, hashlib, json, os, subprocess, threading, uuid
from pathlib import Path
from typing import Any

SHELL_COMMANDS = {"tests", "compile", "git-status", "git-diff-check", "backend-start", "backend-status", "backend-checkpoints", "backend-ping", "backend-read-state", "backend-live"}

class ShellEventRuntime:
    """Persist observable events and execute only fixed Shell command IDs."""
    def __init__(self, workspace: Path, scope_id: str, session_id: str, ledger=None, *, run_evidence_id=None):
        self.workspace=Path(workspace).resolve(); self.scope_id=scope_id; self.session_id=session_id
        self.ledger=ledger
        self.run_evidence_id=run_evidence_id
        self.recorder_id=run_evidence_id or ("agent-observer-"+uuid.uuid4().hex)
        self._emit_lock=threading.Lock()
        self.script=Path(__file__).resolve().parent/"runtime"/"continuity-agent-runtime.sh"
        self.event_count=0; self.shell_events_written=0; self.ledger_events_written=0; self.warnings=[]

    def emit(self, event: str, status: str, details: dict[str, Any] | None=None):
        with self._emit_lock:
            return self._emit_locked(event,status,details)

    def _emit_locked(self,event,status,details):
        payload=details or {}
        ordinal=self.event_count+1
        event_id=str(payload.get("event_id") or f"{self.run_evidence_id or self.session_id}:{ordinal}")
        identity=json.dumps([self.scope_id,self.session_id,self.recorder_id,ordinal],ensure_ascii=False,separators=(",",":"))
        ledger_id="agent-event-"+hashlib.sha256(identity.encode("utf-8")).hexdigest()
        detail=json.dumps(payload,ensure_ascii=False,sort_keys=True,default=str)[:2000]
        env=os.environ.copy()
        env["CK_HOME"]=str(self.workspace/"continuity-kernel"/"agent-events"); env["CK_SESSION"]=self.session_id
        try:
            subprocess.run(["sh",str(self.script),"emit",event,status,detail,event_id],
                check=True,capture_output=True,text=True,timeout=3,env=env)
            self.shell_events_written+=1
        except Exception as exc: self.warnings.append(f"SHELL_EVENT_WRITE:{type(exc).__name__}")
        if self.ledger is not None:
            try:
                self.ledger.append("agent_runtime_event",{"scope_id":self.scope_id,"session_id":self.session_id,
                    "evidence_id":ledger_id,"event_id":event_id,"recorder_id":self.recorder_id,"event_ordinal":ordinal,
                    **({"run_evidence_id":self.run_evidence_id} if self.run_evidence_id else {}),
                    "event":event,"status":status,"details":payload})
                self.ledger_events_written+=1
            except Exception as exc: self.warnings.append(f"IRIS_EVENT_WRITE:{type(exc).__name__}")
        self.event_count+=1

    async def emit_async(self,event,status,details=None):
        await asyncio.to_thread(self.emit,event,status,details)

    def run_command(self, command_id: str, run_id: str) -> dict[str, Any]:
        if command_id not in SHELL_COMMANDS:
            return {"status":"BLOCKED_COMMAND","command_id":command_id}
        env=os.environ.copy()
        env["CK_HOME"]=str(self.workspace/"continuity-kernel"/"agent-events")
        env["CK_SESSION"]=self.session_id
        env["CK_WORKSPACE"]=str(self.workspace)
        try:
            completed=subprocess.run(
                ["sh",str(self.script),"run",command_id,run_id],
                cwd=str(self.workspace),env=env,capture_output=True,text=True,
                timeout=120,check=False,
            )
            output=(completed.stdout or "") + (completed.stderr or "")
            output=output[-6000:]
            return {
                "status":"SUCCESS" if completed.returncode==0 else "FAILED",
                "command_id":command_id,"run_id":run_id,
                "exit_code":completed.returncode,
                "output":output,
                "output_sha256":hashlib.sha256(output.encode("utf-8")).hexdigest(),
            }
        except subprocess.TimeoutExpired as exc:
            output=(exc.stdout or b"") + (exc.stderr or b"")
            if isinstance(output,bytes): output=output.decode("utf-8",errors="replace")
            output=str(output)[-6000:]
            return {
                "status":"TIMEOUT","command_id":command_id,"run_id":run_id,
                "timeout_seconds":120,"output":output,
                "output_sha256":hashlib.sha256(output.encode("utf-8")).hexdigest(),
            }
        except Exception as exc:
            return {"status":"ERROR","command_id":command_id,"run_id":run_id,
                "error":f"{type(exc).__name__}: {exc}"}

    async def run_command_async(self,command_id,run_id):
        return await asyncio.to_thread(self.run_command,command_id,run_id)

class AgentLifecycleHooks:
    """RunHooks observer. Records lifecycle boundaries, never private reasoning."""
    def __init__(self,recorder:ShellEventRuntime,trace_id:str):
        self.recorder=recorder; self.trace_id=trace_id; self.tool_call_count=0; self.agent_count=0

    async def on_llm_start(self,context,agent,system_prompt,input_items):
        await self.recorder.emit_async("model_request_started","OBSERVED",{
            "trace_id":self.trace_id,"agent":getattr(agent,"name","unknown"),"input_item_count":len(input_items or [])})

    async def on_llm_end(self,context,agent,response):
        usage=getattr(response,"usage",None)
        usage_data=None if usage is None else {k:getattr(usage,k,None) for k in ("input_tokens","output_tokens","total_tokens")}
        await self.recorder.emit_async("model_response_completed","OBSERVED",{
            "trace_id":self.trace_id,"agent":getattr(agent,"name","unknown"),"usage":usage_data})

    async def on_agent_start(self,context,agent):
        self.agent_count+=1
        await self.recorder.emit_async("agent_started","OBSERVED",{"trace_id":self.trace_id,"agent":getattr(agent,"name","unknown")})

    async def on_agent_end(self,context,agent,output):
        value=output if isinstance(output,str) else json.dumps(output,ensure_ascii=False,default=str)
        await self.recorder.emit_async("agent_completed","OBSERVED",{"trace_id":self.trace_id,
            "agent":getattr(agent,"name","unknown"),"output_sha256":hashlib.sha256(value.encode()).hexdigest(),"output_chars":len(value)})

    async def on_tool_start(self,context,agent,tool):
        self.tool_call_count+=1
        args=getattr(context,"tool_arguments",None)
        if not isinstance(args,str): args=json.dumps(args,ensure_ascii=False,sort_keys=True,default=str)
        await self.recorder.emit_async("tool_call_started","OBSERVED",{"trace_id":self.trace_id,
            "tool":getattr(tool,"name","unknown"),"tool_call_id":getattr(context,"tool_call_id",None),
            "arguments_sha256":hashlib.sha256(args.encode()).hexdigest()})

    async def on_tool_end(self,context,agent,tool,result):
        value=result if isinstance(result,str) else json.dumps(result,ensure_ascii=False,default=str)
        await self.recorder.emit_async("tool_call_completed","OBSERVED",{"trace_id":self.trace_id,
            "tool":getattr(tool,"name","unknown"),"tool_call_id":getattr(context,"tool_call_id",None),
            "result_sha256":hashlib.sha256(value.encode()).hexdigest(),"result_chars":len(value)})

    async def on_handoff(self,context,from_agent,to_agent):
        await self.recorder.emit_async("agent_handoff","OBSERVED",{"trace_id":self.trace_id,
            "from_agent":getattr(from_agent,"name","unknown"),"to_agent":getattr(to_agent,"name","unknown")})
