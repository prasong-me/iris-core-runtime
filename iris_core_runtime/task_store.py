from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


class TaskStoreError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.isoformat()


class TaskStore:
    """Durable user-scoped DAG task queue. Pending work is recoverable after process restart."""

    def __init__(self, database_url: str | None = None, user_id: str | None = None, *, allow_sqlite: bool = False):
        self.database_url = database_url or os.getenv("DATABASE_URL", "")
        self.user_id = user_id or os.getenv("IRIS_CONTEXT_USER_ID", "")
        self.allow_sqlite = allow_sqlite
        if not self.user_id or len(self.user_id) > 128:
            raise TaskStoreError("IRIS_CONTEXT_USER_ID_REQUIRED")
        self.backend = "postgres" if self.database_url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.backend == "sqlite" and not allow_sqlite:
            raise TaskStoreError("PERSISTENT_POSTGRES_DATABASE_URL_REQUIRED")
        if self.backend == "sqlite" and not self.database_url:
            raise TaskStoreError("SQLITE_PATH_REQUIRED")

    def _connect(self):
        if self.backend == "postgres":
            try:
                import psycopg
                return psycopg.connect(self.database_url)
            except Exception as exc:
                raise TaskStoreError(f"DATABASE_CONNECTION_FAILED:{type(exc).__name__}") from exc
        path = self.database_url.removeprefix("sqlite:///")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=20)
        conn.row_factory = sqlite3.Row
        return conn

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.backend == "postgres" else sql

    def initialize(self) -> None:
        with self._connect() as conn:
            statements = [
                """CREATE TABLE IF NOT EXISTS runtime_tasks (
                    task_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, idempotency_key TEXT NOT NULL,
                    title TEXT NOT NULL, status TEXT NOT NULL, scope_json TEXT NOT NULL,
                    identity TEXT NOT NULL, capabilities_json TEXT NOT NULL,
                    input_contract_json TEXT NOT NULL, output_contract_json TEXT NOT NULL,
                    input_json TEXT NOT NULL, output_json TEXT, evidence_json TEXT,
                    correlation_id TEXT NOT NULL, parent_task_id TEXT, attempt INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL, timeout_seconds INTEGER NOT NULL,
                    lease_until TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    UNIQUE(user_id, idempotency_key)
                )""",
                """CREATE TABLE IF NOT EXISTS runtime_task_dependencies (
                    user_id TEXT NOT NULL, task_id TEXT NOT NULL, depends_on_task_id TEXT NOT NULL,
                    PRIMARY KEY(user_id, task_id, depends_on_task_id)
                )""",
                """CREATE TABLE IF NOT EXISTS runtime_task_events (
                    event_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, task_id TEXT NOT NULL,
                    event_type TEXT NOT NULL, source TEXT NOT NULL, details_json TEXT NOT NULL,
                    occurred_at TEXT NOT NULL
                )""",
                "CREATE INDEX IF NOT EXISTS idx_runtime_tasks_ready ON runtime_tasks(user_id,status,created_at)",
                "CREATE INDEX IF NOT EXISTS idx_runtime_task_dependencies ON runtime_task_dependencies(user_id,depends_on_task_id)",
                "CREATE INDEX IF NOT EXISTS idx_runtime_task_events ON runtime_task_events(user_id,task_id,occurred_at)",
            ]
            for statement in statements:
                conn.execute(statement)

    @staticmethod
    def _safe_json(value: Any, field: str) -> str:
        encoded = json.dumps(value, ensure_ascii=False)
        if re.search(r'(?i)(password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|secret|private[_-]?key)["\']?\s*[:=]', encoded):
            raise TaskStoreError("SECRET_MATERIAL_REJECTED")
        if re.search(r'(?i)(sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._~-]{16,})', encoded):
            raise TaskStoreError("SECRET_MATERIAL_REJECTED")
        return encoded

    def _event(self, conn, task_id: str, event_type: str, source: str, details: dict[str, Any]) -> None:
        conn.execute(self._q(
            "INSERT INTO runtime_task_events(event_id,user_id,task_id,event_type,source,details_json,occurred_at) VALUES(?,?,?,?,?,?,?)"
        ), (str(uuid.uuid4()), self.user_id, task_id, event_type, source,
            json.dumps(details, ensure_ascii=False), _iso(_now())))

    def _row(self, row):
        if row is None:
            return None
        if self.backend == "sqlite":
            data = dict(row)
        else:
            names = [d.name for d in row.cursor.description] if hasattr(row, "cursor") else None
            if names is None:
                raise TaskStoreError("POSTGRES_ROW_MAPPING_UNAVAILABLE")
            data = dict(zip(names, row))
        for key in ("scope_json", "capabilities_json", "input_contract_json", "output_contract_json",
                    "input_json", "output_json", "evidence_json"):
            if data.get(key) is not None:
                data[key.removesuffix("_json")] = json.loads(data[key])
        return data

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            if self.backend == "postgres":
                cur = conn.execute(self._q("SELECT * FROM runtime_tasks WHERE task_id=? AND user_id=?"), (task_id,self.user_id))
                row = cur.fetchone()
                if row is None: return None
                data = dict(zip([d.name for d in cur.description], row))
                for key in ("scope_json","capabilities_json","input_contract_json","output_contract_json","input_json","output_json","evidence_json"):
                    if data.get(key) is not None: data[key.removesuffix("_json")] = json.loads(data[key])
                return data
            row = conn.execute("SELECT * FROM runtime_tasks WHERE task_id=? AND user_id=?", (task_id,self.user_id)).fetchone()
            if row is None: return None
            data = dict(row)
            for key in ("scope_json","capabilities_json","input_contract_json","output_contract_json","input_json","output_json","evidence_json"):
                if data.get(key) is not None: data[key.removesuffix("_json")] = json.loads(data[key])
            return data

    def create(self, *, idempotency_key: str, title: str, scope: dict[str, Any],
               identity: str, capabilities: list[str], input_contract: dict[str, Any],
               output_contract: dict[str, Any], input_data: dict[str, Any],
               dependencies: list[str] | None = None, parent_task_id: str | None = None,
               correlation_id: str | None = None, max_attempts: int = 3,
               timeout_seconds: int = 300, source: str = "user") -> dict[str, Any]:
        if not isinstance(idempotency_key,str) or not idempotency_key.strip() or len(idempotency_key)>200:
            raise TaskStoreError("IDEMPOTENCY_KEY_REQUIRED")
        if not isinstance(title,str) or not title.strip() or len(title)>240:
            raise TaskStoreError("TASK_TITLE_REQUIRED")
        if not isinstance(scope,dict) or not scope:
            raise TaskStoreError("TASK_SCOPE_REQUIRED")
        if not isinstance(identity,str) or not identity.strip() or len(identity)>128:
            raise TaskStoreError("TASK_IDENTITY_REQUIRED")
        if not isinstance(capabilities,list) or not capabilities or not all(isinstance(x,str) and x for x in capabilities):
            raise TaskStoreError("TASK_CAPABILITIES_REQUIRED")
        if not all(isinstance(x,dict) for x in (input_contract,output_contract,input_data)):
            raise TaskStoreError("TASK_CONTRACTS_AND_INPUT_MUST_BE_OBJECTS")
        if not 1 <= max_attempts <= 20 or not 1 <= timeout_seconds <= 86400:
            raise TaskStoreError("TASK_RETRY_OR_TIMEOUT_OUT_OF_RANGE")
        deps = list(dict.fromkeys(dependencies or []))
        if len(deps) != len(dependencies or []) or any(not isinstance(x,str) or not x for x in deps):
            raise TaskStoreError("INVALID_TASK_DEPENDENCIES")
        task_id = str(uuid.uuid4())
        correlation_id = correlation_id or str(uuid.uuid4())
        scope_json = self._safe_json(scope, "scope")
        capabilities_json = self._safe_json(capabilities, "capabilities")
        input_contract_json = self._safe_json(input_contract, "input_contract")
        output_contract_json = self._safe_json(output_contract, "output_contract")
        input_json = self._safe_json(input_data, "input")
        now = _iso(_now())
        with self._connect() as conn:
            existing = conn.execute(self._q("SELECT task_id FROM runtime_tasks WHERE user_id=? AND idempotency_key=?"),
                                     (self.user_id,idempotency_key)).fetchone()
            if existing:
                existing_id = existing[0]
                item = self.get(existing_id)
                return {**item, "idempotent_replay": True}
            if parent_task_id and not conn.execute(self._q("SELECT 1 FROM runtime_tasks WHERE task_id=? AND user_id=?"),
                                                   (parent_task_id,self.user_id)).fetchone():
                raise TaskStoreError("PARENT_TASK_NOT_FOUND")
            for dep in deps:
                if dep == task_id or not conn.execute(self._q("SELECT 1 FROM runtime_tasks WHERE task_id=? AND user_id=?"),
                                                       (dep,self.user_id)).fetchone():
                    raise TaskStoreError("DEPENDENCY_NOT_FOUND_OR_SELF_REFERENCE")
            conn.execute(self._q("""INSERT INTO runtime_tasks(
                task_id,user_id,idempotency_key,title,status,scope_json,identity,capabilities_json,
                input_contract_json,output_contract_json,input_json,correlation_id,parent_task_id,
                attempt,max_attempts,timeout_seconds,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""), (
                task_id,self.user_id,idempotency_key,title,"pending",scope_json,
                identity,capabilities_json,input_contract_json,output_contract_json,
                input_json,correlation_id,parent_task_id,0,max_attempts,
                timeout_seconds,now,now))
            for dep in deps:
                conn.execute(self._q("INSERT INTO runtime_task_dependencies(user_id,task_id,depends_on_task_id) VALUES(?,?,?)"),
                             (self.user_id,task_id,dep))
            self._event(conn,task_id,"task_created",source,{"dependencies":deps,"parent_task_id":parent_task_id,"correlation_id":correlation_id})
        return {**self.get(task_id), "idempotent_replay": False}

    def list(self, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 500: raise TaskStoreError("INVALID_LIMIT")
        if status and status not in {"pending","running","succeeded","failed","cancelled"}:
            raise TaskStoreError("INVALID_TASK_STATUS")
        sql = "SELECT task_id FROM runtime_tasks WHERE user_id=?"
        args: list[Any] = [self.user_id]
        if status: sql += " AND status=?"; args.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"; args.append(limit)
        with self._connect() as conn:
            rows = conn.execute(self._q(sql),args).fetchall()
        return [self.get(row[0]) for row in rows]

    def claim_next(self, *, worker_id: str, lease_seconds: int = 300) -> dict[str, Any] | None:
        if not worker_id or len(worker_id)>128 or not 1 <= lease_seconds <= 86400:
            raise TaskStoreError("INVALID_WORKER_OR_LEASE")
        now = _now()
        lease = _iso(now + timedelta(seconds=lease_seconds))
        with self._connect() as conn:
            if self.backend == "sqlite":
                conn.execute("BEGIN IMMEDIATE")
            sql = """SELECT t.task_id,t.timeout_seconds FROM runtime_tasks t
                WHERE t.user_id=? AND t.status='pending'
                AND NOT EXISTS (
                    SELECT 1 FROM runtime_task_dependencies d
                    JOIN runtime_tasks p ON p.task_id=d.depends_on_task_id AND p.user_id=d.user_id
                    WHERE d.user_id=t.user_id AND d.task_id=t.task_id AND p.status!='succeeded'
                )
                ORDER BY t.created_at,t.task_id LIMIT 1"""
            if self.backend == "postgres": sql += " FOR UPDATE SKIP LOCKED"
            row = conn.execute(self._q(sql),(self.user_id,)).fetchone()
            if row is None: return None
            task_id = row[0]
            effective_lease = min(lease_seconds, int(row[1]))
            lease = _iso(now + timedelta(seconds=effective_lease))
            conn.execute(self._q("UPDATE runtime_tasks SET status='running',attempt=attempt+1,lease_until=?,updated_at=? WHERE task_id=? AND user_id=?"),
                         (lease,_iso(now),task_id,self.user_id))
            self._event(conn,task_id,"task_claimed",worker_id,{"lease_until":lease})
        return self.get(task_id)

    def complete(self, task_id: str, *, output: dict[str, Any], evidence: list[Any], source: str) -> dict[str, Any]:
        if not isinstance(output,dict) or not isinstance(evidence,list) or not evidence:
            raise TaskStoreError("OUTPUT_AND_EVIDENCE_REQUIRED")
        output_json = self._safe_json(output, "output")
        evidence_json = self._safe_json(evidence, "evidence")
        now = _iso(_now())
        with self._connect() as conn:
            row = conn.execute(self._q("SELECT status FROM runtime_tasks WHERE task_id=? AND user_id=?"),
                               (task_id,self.user_id)).fetchone()
            if not row: raise TaskStoreError("TASK_NOT_FOUND")
            if row[0] != "running": raise TaskStoreError("TASK_NOT_RUNNING")
            conn.execute(self._q("""UPDATE runtime_tasks SET status='succeeded',output_json=?,evidence_json=?,
                lease_until=NULL,updated_at=? WHERE task_id=? AND user_id=?"""),
                (output_json,evidence_json,now,task_id,self.user_id))
            self._event(conn,task_id,"task_succeeded",source,{"output":output,"evidence":evidence})
        return self.get(task_id)

    def fail(self, task_id: str, *, error: str, retryable: bool, source: str) -> dict[str, Any]:
        if not isinstance(error,str) or not error.strip() or len(error)>4000:
            raise TaskStoreError("TASK_ERROR_REQUIRED")
        if re.search(r'(?i)(password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|secret|private[_-]?key)["\']?\s*[:=]|(sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._~-]{16,})', error):
            raise TaskStoreError("SECRET_MATERIAL_REJECTED")
        now = _iso(_now())
        with self._connect() as conn:
            row = conn.execute(self._q("SELECT status,attempt,max_attempts FROM runtime_tasks WHERE task_id=? AND user_id=?"),
                               (task_id,self.user_id)).fetchone()
            if not row: raise TaskStoreError("TASK_NOT_FOUND")
            status,attempt,max_attempts = row
            if status != "running": raise TaskStoreError("TASK_NOT_RUNNING")
            next_status = "pending" if retryable and int(attempt)<int(max_attempts) else "failed"
            conn.execute(self._q("UPDATE runtime_tasks SET status=?,error=?,lease_until=NULL,updated_at=? WHERE task_id=? AND user_id=?"),
                         (next_status,error,now,task_id,self.user_id))
            self._event(conn,task_id,"task_retry_scheduled" if next_status=="pending" else "task_failed",source,
                        {"error":error,"retryable":retryable,"attempt":attempt,"next_status":next_status})
        return self.get(task_id)

    def cancel(self, task_id: str, *, source: str, explicit_user_command: bool) -> dict[str, Any]:
        if explicit_user_command is not True: raise TaskStoreError("EXPLICIT_USER_CANCELLATION_REQUIRED")
        now = _iso(_now())
        with self._connect() as conn:
            row = conn.execute(self._q("SELECT status FROM runtime_tasks WHERE task_id=? AND user_id=?"),(task_id,self.user_id)).fetchone()
            if not row: raise TaskStoreError("TASK_NOT_FOUND")
            if row[0] in {"succeeded","failed","cancelled"}: raise TaskStoreError("TASK_TERMINAL_STATE")
            conn.execute(self._q("UPDATE runtime_tasks SET status='cancelled',lease_until=NULL,updated_at=? WHERE task_id=? AND user_id=?"),
                         (now,task_id,self.user_id))
            self._event(conn,task_id,"task_cancelled",source,{"explicit_user_command":True})
        return self.get(task_id)

    def recover_expired(self, *, source: str = "runtime-recovery") -> dict[str, int]:
        now = _iso(_now())
        with self._connect() as conn:
            rows = conn.execute(self._q("SELECT task_id,attempt,max_attempts FROM runtime_tasks WHERE user_id=? AND status='running' AND lease_until<?"),
                                (self.user_id,now)).fetchall()
            counts = {"retried":0,"failed":0}
            for task_id,attempt,max_attempts in rows:
                status = "pending" if int(attempt)<int(max_attempts) else "failed"
                conn.execute(self._q("UPDATE runtime_tasks SET status=?,lease_until=NULL,error='LEASE_EXPIRED',updated_at=? WHERE task_id=? AND user_id=?"),
                             (status,now,task_id,self.user_id))
                self._event(conn,task_id,"task_lease_expired",source,{"attempt":attempt,"status":status})
                counts["retried" if status=="pending" else "failed"] += 1
            return counts

    def events(self, task_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows=conn.execute(self._q("SELECT event_id,event_type,source,details_json,occurred_at FROM runtime_task_events WHERE task_id=? AND user_id=? ORDER BY occurred_at,event_id"),
                               (task_id,self.user_id)).fetchall()
            names=["event_id","event_type","source","details_json","occurred_at"]
            return [{**dict(zip(names,row)),"details":json.loads(row[3])} for row in rows]
