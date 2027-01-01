from __future__ import annotations

import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AWPICStore:
    """Append-only snapshots for work packages; never claims external dispatch."""
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "awpic_packages.jsonl"
        self._lock = RLock()

    def _all_latest(self) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                item = json.loads(line)
                latest[item["work_package_id"]] = item
        return latest

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return sorted(self._all_latest().values(), key=lambda x: x["updated_at"], reverse=True)

    def get(self, package_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._all_latest().get(package_id)

    def _append(self, package: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(package, ensure_ascii=False, sort_keys=True) + "\n")
        return package

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        now = _now()
        task_id = data.get("parent_task_id")
        package_id = f"wp_{uuid4().hex}"
        composition_shape = {
            "schema": "awpic.v1",
            "components": ["task_intake", "recipient_instruction", "acceptance_criteria", "checklist", "evidence"],
            "recipient_role": data.get("recipient_role", "AI_WORKER"),
            "checklist_count": len(data.get("checklist", [])),
        }
        fingerprint = hashlib.sha256(json.dumps(composition_shape, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        checklist = [{"checklist_item_id": f"wpc_{uuid4().hex}", "label": label,
                      "required": True, "status": "PENDING", "completed_at": None}
                     for label in data.get("checklist", [])]
        package = {
            "work_package_id": package_id,
            "instance_id": f"wpi_{uuid4().hex}",
            "snapshot_id": f"wps_{uuid4().hex}",
            "parent_snapshot_id": None,
            "parent_task_id": task_id,
            "composition_id": f"cmp_{fingerprint[:24]}",
            "composition_fingerprint": fingerprint,
            "recipient": {"identity": data["recipient"], "role": data.get("recipient_role", "AI_WORKER")},
            "title": data["title"], "goal": data["goal"],
            "scope": data.get("scope", ""), "exclusions": data.get("exclusions", ""),
            "permissions": data.get("permissions", []),
            "prerequisites": data.get("prerequisites", []),
            "context_refs": data.get("context_refs", []),
            "instructions": data["instructions"],
            "expected_outputs": data.get("expected_outputs", []),
            "acceptance_criteria": data.get("acceptance_criteria", []),
            "checklist": checklist,
            "status": "GENERATED", "dispatch_status": "NOT_AVAILABLE",
            "sent_at": None, "injected_at": None, "acknowledged_at": None,
            "returned_at": None, "ingested_at": None, "accepted_at": None,
            "created_at": now, "updated_at": now, "revision": 1,
        }
        return self._append(package)

    def update_checklist(self, package_id: str, item_id: str, completed: bool) -> dict[str, Any] | None:
        with self._lock:
            package = self._all_latest().get(package_id)
            if not package:
                return None
            found = False
            for item in package["checklist"]:
                if item["checklist_item_id"] == item_id:
                    item["status"] = "COMPLETED" if completed else "PENDING"
                    item["completed_at"] = _now() if completed else None
                    found = True
                    break
            if not found:
                return None
            package["parent_snapshot_id"] = package["snapshot_id"]
            package["snapshot_id"] = f"wps_{uuid4().hex}"
            package["updated_at"] = _now()
            package["revision"] += 1
            return self._append(package)

    def assign(self, package_id: str, recipient: str) -> dict[str, Any] | None:
        with self._lock:
            package = self._all_latest().get(package_id)
            if not package:
                return None
            package["parent_snapshot_id"] = package["snapshot_id"]
            package["snapshot_id"] = f"wps_{uuid4().hex}"
            package["recipient"]["identity"] = recipient
            package["status"] = "ASSIGNED"
            package["dispatch_status"] = "NOT_SENT"
            package["sent_at"] = None
            package["updated_at"] = _now()
            package["revision"] += 1
            return self._append(package)
