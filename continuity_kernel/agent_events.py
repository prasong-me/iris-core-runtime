"""Observable Agents SDK lifecycle events bridged to the Shell Runtime."""
from __future__ import annotations
import asyncio, hashlib, json, os, subprocess
from pathlib import Path
from typing import Any

SHELL_COMMANDS = {"tests", "compile", "git-status", "git-diff-check", "backend-start", "backend-status", "backend-checkpoints", "backend-ping", "backend-read-state", "backend-live"}

class ShellEventRuntime:
    """Persist observable events and execute only fixed Shell command IDs."""
    def __init__(self, workspace: Path, scope_id: str, session_id: str, ledger=None):
        self.workspace=Path(workspace).resolve(); self.scope_id=scope_id; self.session_id=session_id
        self.ledger=ledger
        self.script=Path(__file__).resolve().parent/"runtime"/"continuity-agent-runtime.sh"
        self.event_count=0; self.shell_events_written=0; self.ledger_events_written=0; self.warnings=[]

    def emit(self, event: str, status: str, details: dict[str, Any] | None=None):
        payload=details or {}; event_id=str(payload.get("event_id") or f"{self.session_id}:{self.event_count+1}")
        detail=json.dumps(payload,ensure_ascii=False,sort_keys=True,default=str)[:2000]
        env=os.environ.copy()
        env["CK_HOME"]=str(self.workspace/"continuity-kernel"/"agent-events"); env["CK_SESSION"]=self.session_id
        try:
            subprocess.run(["sh",str(self.script),"emit",event,status,detail,event_id],
                check=True,capture_output=True,text=True,timeout=3,env¶»§q«^