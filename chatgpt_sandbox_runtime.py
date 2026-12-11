#!/usr/bin/env python3
"""Fail-closed sandbox runtime guard; archive creation is intentionally unsupported."""
from __future__ import annotations
import argparse, fcntl, hashlib, json, os, shlex, subprocess, sys, time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
GENESIS_HASH='0'*64
DEFAULT_TIMEOUT=90
STAGES=['INIT','INPUTS_VERIFIED','PATCHED','TESTED','DEPLOY_READY']
def utc_now(): return time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
def sha256_bytes(data): return hashlib.sha256(data).hexdigest()
def resolve_in_jail(root,target):
    base=root.resolve(); raw=Path(target); candidate=(base/raw).resolve() if not raw.is_absolute() else raw.resolve()
    if candidate!=base and base not in candidate.parents: raise PermissionError(f'PATH_JAIL_VIOLATION: {candidate} escapes {base}')
    return candidate
@contextmanager
def file_lock(path:Path)->Iterator[None]:
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+',encoding='utf-8') as stream:
        fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        try: yield
        finally: fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
class SandboxRuntime:
    def __init__(self,workspace:Path):
        self.workspace=workspace.resolve(); self.workspace.mkdir(parents=True,exist_ok=True)
        self.state_file=resolve_in_jail(self.workspace,'runtime_state.json'); self.ledger_file=resolve_in_jail(self.workspace,'evidence_ledger.jsonl'); self.lock_file=resolve_in_jail(self.workspace,'.runtime.lock')
    def _read_state(self):
        if not self.state_file.exists(): raise RuntimeError("RUNTIME_NOT_INITIALIZED: Run 'init' first.")
        return json.loads(self.state_file.read_text(encoding='utf-8'))
    def _write_state(self,state):
        tmp=resolve_in_jail(self.workspace,'runtime_state.tmp'); tmp.write_text(json.dumps(state,indent=2,ensure_ascii=False)+'\n',encoding='utf-8'); os.replace(tmp,self.state_file)
    def verify_chain(self):
        if not self.ledger_file.exists(): return False,0,'LEDGER_MISSING'
        prev=GENESIS_HASH; count=0
        for count,line in enumerate(self.ledger_file.read_text(encoding='utf-8').splitlines(),1):
            if not line.strip(): continue
            try: rec=json.loads(line); core={k:rec[k] for k in ('ts','event_type','prev_hash','payload')}
            except Exception: return False,count,f'MALFORMED_LINE_{count}'
            if rec.get('prev_hash')!=prev: return False,count-1,f'BROKEN_PREV_HASH_AT_LINE_{count}'
            digest=sha256_bytes(json.dumps(core,sort_keys=True,ensure_ascii=False).encode())
            if rec.get('entry_hash')!=digest: return False,count-1,f'HASH_MISMATCH_AT_LINE_{count}'
            prev=digest
        return True,count,'CHAIN_VALID'
    def _append_ledger(self,event_type,payload):
        ok,_,msg=self.verify_chain()
        if not ok and self.ledger_file.exists(): raise RuntimeError(f'LEDGER_CORRUPT:{msg}')
        prev=GENESIS_HASH
        if self.ledger_file.exists():
            lines=[x for x in self.ledger_file.read_text(encoding='utf-8').splitlines() if x.strip()]
            if lines: prev=json.loads(lines[-1])['entry_hash']
        core={'ts':utc_now(),'event_type':event_type,'prev_hash':prev,'payload':payload}
        digest=sha256_bytes(json.dumps(core,sort_keys=True,ensure_ascii=False).encode())
        entry={**core,'entry_hash':digest}
        with self.ledger_file.open('a',encoding='utf-8') as out: out.write(json.dumps(entry,ensure_ascii=False)+'\n'); out.flush(); os.fsync(out.fileno())
        return entry
    def cmd_init(self):
        with file_lock(self.lock_file):
            if self.ledger_file.exists() and self.ledger_file.stat().st_size:
                ok,_,msg=self.verify_chain()
                if not ok: raise RuntimeError(f'INIT_REFUSED:{msg}')
            state={'schema_version':'1.1.0','workspace':str(self.workspace),'stage':'INIT','blocked_reason':None,'updated_at':utc_now(),'verified_inputs':{},'gates_passed':[]}
            self._write_state(state); entry=self._append_ledger('INIT',{'python':sys.version.split()[0],'cwd':os.getcwd(),'workspace':str(self.workspace)})
            return {'status':'OK','stage':'INIT','entry_hash':entry['entry_hash']}
    def cmd_run_gate(self,gate,target,command,timeout):
        if target not in STAGES: raise ValueError(f'Invalid target stage:{target}')
        if timeout<1 or timeout>110: raise ValueError('Timeout must be 1..110 seconds')
        with file_lock(self.lock_file):
            state=self._read_state(); ok,_,msg=self.verify_chain()
            if not ok: raise RuntimeError(f'FAIL_CLOSED_LEDGER:{msg}')
            try:
                proc=subprocess.run(shlex.split(command),cwd=str(self.workspace),capture_output=True,text=True,timeout=timeout)
                rc,out,err=proc.returncode,proc.stdout[-4000:],proc.stderr[-4000:]
            except subprocess.TimeoutExpired: rc,out,err=124,'',f'TIMEOUT_EXPIRED ({timeout}s)'
            evidence={'gate_name':gate,'target_stage':target,'command':command,'returncode':rc,'stdout_sha256':sha256_bytes(out.encode()),'stderr_tail':err}
            if rc!=0:
                state['blocked_reason']=f'GATE_FAILED:{gate} (rc={rc})'; state['updated_at']=utc_now(); self._write_state(state); self._append_ledger('GATE_FAILED',evidence)
                print(json.dumps({'status':'BLOCKED','gate':gate,'rc':rc,'stderr':err},ensure_ascii=False)); raise SystemExit(1)
            if gate not in state['gates_passed']: state['gates_passed'].append(gate)
            state['stage']=target; state['blocked_reason']=None; state['updated_at']=utc_now(); self._write_state(state); entry=self._append_ledger('GATE_PASSED',evidence)
            return {'status':'OK','stage':target,'gate':gate,'returncode':0,'entry_hash':entry['entry_hash']}
    def cmd_status(self):
        with file_lock(self.lock_file):
            state=self._read_state(); ok,count,msg=self.verify_chain()
            return {'stage':state['stage'],'blocked_reason':state['blocked_reason'],'gates_passed':state['gates_passed'],'verified_inputs':list(state.get('verified_inputs',{})),'ledger_valid':ok,'ledger_entries':count,'ledger_status':msg,'updated_at':state['updated_at']}
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--workspace',default='.'); sub=parser.add_subparsers(dest='cmd',required=True); sub.add_parser('init')
    gate=sub.add_parser('run-gate'); gate.add_argument('--gate',required=True); gate.add_argument('--stage',required=True,choices=STAGES); gate.add_argument('--exec',required=True); gate.add_argument('--timeout',type=int,default=DEFAULT_TIMEOUT); sub.add_parser('status')
    args=parser.parse_args(); runtime=SandboxRuntime(Path(args.workspace))
    result=runtime.cmd_init() if args.cmd=='init' else runtime.cmd_run_gate(args.gate,args.stage,args.exec,args.timeout) if args.cmd=='run-gate' else runtime.cmd_status()
    print(json.dumps(result,indent=2,ensure_ascii=False))
if __name__=='__main__': main()
