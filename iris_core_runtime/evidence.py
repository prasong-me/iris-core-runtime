from __future__ import annotations
import hashlib, json, time
from pathlib import Path
from typing import Any
from .errors import DuplicateEvidenceError, RuntimeGuardError
from .security import exclusive_lock, jailed_path
GENESIS_HASH='0'*64

def canonical_json(value: dict[str,Any]) -> bytes:
    """Canonical byte form hashed by every ledger backend."""
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')
def digest(data: bytes) -> str: return hashlib.sha256(data).hexdigest()
class EvidenceLedger:
    """Append-only hash-chain ledger with uniqueness enforced under flock."""
    def __init__(self, workspace: Path, filename: str='evidence_ledger.jsonl'):
        self.root=workspace.resolve(); self.path=jailed_path(self.root,filename); self.lock=jailed_path(self.root,'.evidence.lock')
    def _read_verify(self):
        prev=GENESIS_HASH; seen=set(); records=[]
        if not self.path.exists(): return records,prev,seen
        for number,line in enumerate(self.path.read_text(encoding='utf-8').splitlines(),1):
            if not line.strip(): continue
            try:
                rec=json.loads(line); core={k:rec[k] for k in ('ts','event_type','prev_hash','payload')}; evidence_id=rec['payload'].get('evidence_id')
            except Exception as exc: raise RuntimeGuardError(f'LEDGER_MALFORMED_LINE_{number}: {exc}') from exc
            if rec.get('prev_hash')!=prev or rec.get('entry_hash')!=digest(canonical_json(core)):
                raise RuntimeGuardError(f'LEDGER_CHAIN_INVALID_LINE_{number}')
            if evidence_id:
                if evidence_id in seen: raise RuntimeGuardError(f'LEDGER_DUPLICATE_EVIDENCE_ID:{evidence_id}')
                seen.add(evidence_id)
            prev=rec['entry_hash']; records.append(rec)
        return records,prev,seen
    def append(self,event_type: str,payload: dict[str,Any]):
        if not isinstance(payload,dict): raise TypeError('payload must be a dict')
        evidence_id=payload.get('evidence_id')
        if not isinstance(evidence_id,str) or not evidence_id.strip(): raise RuntimeGuardError('EVIDENCE_ID_REQUIRED')
        with exclusive_lock(self.lock):
            _,prev,seen=self._read_verify()
            if evidence_id in seen: raise DuplicateEvidenceError(f'DUPLICATE_EVIDENCE_ID:{evidence_id}')
            core={'ts':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'event_type':event_type,'prev_hash':prev,'payload':payload}
            record={**core,'entry_hash':digest(canonical_json(core))}; self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('a',encoding='utf-8') as out: out.write(json.dumps(record,ensure_ascii=False)+'\n'); out.flush(); __import__('os').fsync(out.fileno())
            return record
    def read_snapshot(self, limit: int = 20):
        capped = max(1, min(int(limit), 100))
        with exclusive_lock(self.lock):
            records, head, _ = self._read_verify()
        return {"valid": True, "entries": len(records), "head": head}, records[-capped:]
    def read_recent(self,limit: int=20) -> list[dict[str,Any]]:
        return self.read_snapshot(limit)[1]
    def verify(self):
        return self.read_snapshot(1)[0]
