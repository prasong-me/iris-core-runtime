from __future__ import annotations

import json
import os
import socket
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .errors import RuntimeBlocked
from .news import collect_news, read_news
from .storage import PostgresEvidenceLedger

SCHEMA = """
CREATE TABLE IF NOT EXISTS iris_autonomous_jobs (
    id BIGSERIAL PRIMARY KEY,
    job_key TEXT NOT NULL,
    job_type TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'queued'
      CHECK (status IN ('queued','running','succeeded','failed')),
    run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    locked_by TEXT,
    locked_at TIMESTAMPTZ,
    last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ,
    UNIQUE(job_key)
);
CREATE INDEX IF NOT EXISTS iris_autonomous_jobs_due
ON iris_autonomous_jobs(status, run_at, id);
"""

class AutonomousWorker:
    """Durable Postgres queue worker. Each invocation claims at most one job."""

    def __init__(self, database_url: str, scope_id: str = "default"):
        if not database_url:
            raise RuntimeBlocked("DATABASE_URL_REQUIRED_FOR_AUTONOMOUS_WORKER")
        self.database_url = database_url
        self.scope_id = scope_id
        self.worker_id = f"{socket.gethostname()}:{uuid.uuid4().hex[:12]}"

    def connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def initialize(self) -> None:
        with self.connect() as conn:
            conn.execute(SCHEMA)
            conn.commit()

    def schedule_recurring(self, now: datetime | None = None) -> int:
        now = now or datetime.now(timezone.utc)
        minute = now.replace(second=0, microsecond=0)
        jobs = [
            (f"news_collect:{self.scope_id}:{minute.isoformat()}", "news_collect", {"max_items_per_feed": 10}),
            (f"ledger_verify:{self.scope_id}:{minute.isoformat()}", "ledger_verify", {}),
        ]
        inserted = 0
        with self.connect() as conn:
            for key, kind, payload in jobs:
                cur = conn.execute(
                    """INSERT INTO iris_autonomous_jobs(job_key,job_type,scope_id,payload,run_at)
                       VALUES (%s,%s,%s,%s::jsonb,%s)
                       ON CONFLICT(job_key) DO NOTHING""",
                    (key, kind, self.scope_id, json.dumps(payload), minute),
                )
                inserted += cur.rowcount
            conn.commit()
        return inserted

    def claim(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """WITH candidate AS (
                     SELECT id FROM iris_autonomous_jobs
                     WHERE status='queued' AND run_at <= NOW()
                     ORDER BY run_at,id FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   UPDATE iris_autonomous_jobs j
                   SET status='running', attempts=j.attempts+1,
                       locked_by=%s, locked_at=NOW()
                   FROM candidate WHERE j.id=candidate.id
                   RETURNING j.*""",
                (self.worker_id,),
            ).fetchone()
            conn.commit()
            return row

    def execute(self, job: dict[str, Any]) -> dict[str, Any]:
        scope = job["scope_id"]
        if job["job_type"] == "news_collect":
            return collect_news(None, scope, int(job["payload"].get("max_items_per_feed", 10)))
        if job["job_type"] == "ledger_verify":
            ledger = PostgresEvidenceLedger(self.database_url, scope)
            return ledger.verify()
        raise RuntimeBlocked(f"UNKNOWN_AUTONOMOUS_JOB_TYPE:{job['job_type']}")

    def finish(self, job: dict[str, Any], result: dict[str, Any] | None, error: str | None) -> None:
        with self.connect() as conn:
            if error is None:
                conn.execute(
                    """UPDATE iris_autonomous_jobs SET status='succeeded',finished_at=NOW(),
                       locked_by=NULL,locked_at=NULL,last_error=NULL
                       WHERE id=%s AND locked_by=%s""",
                    (job["id"], self.worker_id),
                )
            elif job["attempts"] < job["max_attempts"]:
                conn.execute(
                    """UPDATE iris_autonomous_jobs SET status='queued',
                       run_at=NOW() + (LEAST(attempts,5) * INTERVAL '30 seconds'),
                       locked_by=NULL,locked_at=NULL,last_error=%s
                       WHERE id=%s AND locked_by=%s""",
                    (error[:2000], job["id"], self.worker_id),
                )
            else:
                conn.execute(
                    """UPDATE iris_autonomous_jobs SET status='failed',finished_at=NOW(),
                       locked_by=NULL,locked_at=NULL,last_error=%s
                       WHERE id=%s AND locked_by=%s""",
                    (error[:2000], job["id"], self.worker_id),
                )
            conn.commit()

    def tick(self) -> dict[str, Any]:
        self.initialize()
        scheduled = self.schedule_recurring()
        job = self.claim()
        if job is None:
            return {"status": "idle", "scheduled": scheduled, "worker_id": self.worker_id}
        try:
            result = self.execute(job)
            self.finish(job, result, None)
            return {"status": "succeeded", "job_id": job["id"], "job_type": job["job_type"], "result": result}
        except Exception as exc:
            message = f"{type(exc).__name__}: {exc}"
            self.finish(job, None, message)
            return {"status": "retry_or_failed", "job_id": job["id"], "job_type": job["job_type"], "error": message}


def main() -> int:
    database_url = os.getenv("DATABASE_URL", "").strip()
    scope_id = os.getenv("IRIS_AUTONOMOUS_SCOPE", "default")
    worker = AutonomousWorker(database_url, scope_id)
    result = worker.tick()
    print(json.dumps(result, ensure_ascii=False, default=str))
    return 0 if result["status"] in {"idle", "succeeded"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
