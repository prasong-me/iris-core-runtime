from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from typing import Any

class EvidenceStore:
    """Append-only JSONL store; every record and lifecycle event has its own ID."""
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "evidence.jsonl"

    def record(self, payload: dict[str, Any]) -> str:
        evidence_id = f"ev_{uuid4().hex}"
        row = {
            "evidence_id": evidence_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **{k: v for k, v in payload.items() if k not in {"evidence_id", "created_at"}},
        }
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) + "\n")
        return evidence_id

    def event(self, task_id: str, event_type: str, details: dict[str, Any] | None = None) -> str:
        """Persist one separately identifiable lifecycle event."""
        return self.record({
            "record_type": "lifecycle_event",
            "event_id": f"evt_{uuid4().hex}",
            "task_id": task_id,
            "event_type": event_type,
            "details": details or {},
        })

    def list(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line]
