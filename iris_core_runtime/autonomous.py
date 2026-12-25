from __future__ import annotations

import json
import os
import socket
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

from .errors import RuntimeGuardError
from .news import collect_news
from .storage import PostgresEvidenceLedger
from .event_runtime import queue_bridge

SCHEMA = """
CREATE TABLE IF NOT EXISTS iris_autonomous_jobs (
 id BIGSERIAL PRIMARY KEY,
 job_key TEXT NOT NULL UNIQUE,
 job_type TEXT NOT NULL,
 scope_id TEXT NOT NULL,
 payload JSONB NOT NULL DEFAULT '{}'::jsonb,
 status TEXT NOT NULL DEFAULT 'queued',
 run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 attempts INTEGER NOT NULL DEFAULT 0,
 max_attempts INTEGER NOT NULL DEFAULT 3,
 locked_by TEXT,
 locked_at TIMESTAMPTZ,
 last_error TEXT,
 created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
 finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS iris_autonomous_jobs_due
 ON iris_autonomous_jobs(status, run_at, id);
"""

RECOVERY_MIGRATION = """
DO $recovery$
DECLARE
    existing_definition TEXT;
BEGIN
    SELECT pg_get_constraintdef(oid)
      INTO existing_definition
      FROM pg_constraint
     WHERE conname='iris_autonomous_jobs_status_check'
       AND conrelid='iris_autonomous_jobs'::regclass;

    IF existing_definition IS NULL
       OR POSITION('recovery_pending' IN existing_definition)=0
       OR POSITION('recovering' IN existing_definition)=0
       OR POSITION('recovery_failed' IN existing_definition)=0 THEN
        ALTER TABLE iris_autonomous_jobs
            DROP CONSTRAINT IF EXISTS iris_autonomous_jobs_status_check;
        UPDATE iris_autonomous_jobs
           SET status='recovery_failed'
         WHERE status='failed';
        ALTER TABLE iris_autonomous_jobs
            ADD CONSTRAINT iris_autonomous_jobs_status_check CHECK
            (status IN ('queued','running','recovering','recovery_pending',
                        'succeeded','recovery_failed'));
    END IF;
END
$recovery$;
"""


def recovery_status_for_failure(attempts: int, max_attempts: int) -> str:
    """Failures remain recoverable until the bounded retry budget is exhausted."""
    return "recovery_pending" if attempts < max_attempts else "recovery_failed"


class AutonomousWorker:
    """Durable queue with recovery-first retries and bounded worker leases."""

    def __init__(self, database_url: str, scope_id: str = "default"):
        if not database_url:
            raise RuntimeGuardError("DATABASE_URL_REQUIRED_FOR_AUTONOMOUS_WORKER")
        self.database_url = database_url
        self.scope_id = scope_id
        self.worker_id = f"{socket.gethostname()}:{uuid.uuid4().hex[:12]}"

    def connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row)

    def initialize(self):
        with self.connect() as conn:
            conn.execute(SCHEMA)
            conn.execute(RECOVERY_MIGRATION)
            if queue_bridge.enabled(): queue_bridge.require_gate(conn)
            conn.execute(
                """UPDATE iris_autonomous_jobs
                   SET status='recovery_pending',
                       locked_by=NULL,
                       locked_at=NULL,
                       last_error=COALESCE(last_error, 'WORKER_LEASE_EXPIRED')
                   WHERE status='running' AND scope_id=%s
                     AND locked_at < NOW()-INTERVAL '10 minutes'""", (self.scope_id,)
            )
            conn.commit()

    def schedule_recurring(self, now: datetime | None = None) -> int:
        minute = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
        jobs = [
            (
                f"news_collect:{self.scope_id}:{minute.isoformat()}",
                "news_collect",
                {"max_items_per_feed": 10},
            ),
            (
                f"ledger_verify:{self.scope_id}:{minute.isoformat()}",
                "ledger_verify",
                {},
            ),
        ]
        inserted = 0
        with self.connect() as conn:
            for key, kind, payload in jobs:
                cur = conn.execute(
                    """INSERT INTO iris_autonomous_jobs
                       (job_key, job_type, scope_id, payload, run_at)
                       VALUES (%s, %s, %s, %s::jsonb, %s)
                       ON CONFLICT(job_key) DO NOTHING""",
                    (key, kind, self.scope_id, json.dumps(payload), minute),
                )
                inserted += cur.rowcount
            conn.commit()
        return inserted

    def claim(self):
        with self.connect() as conn:
            row = conn.execute(
                """WITH candidate AS (
                       SELECT id, status
                       FROM iris_autonomous_jobs
                       WHERE scope_id=%s AND job_type=ANY(%s)
                         AND status IN ('queued', 'recovery_pending')
                         AND run_at <= NOW()
                       ORDER BY run_at, id
                       FOR UPDATE SKIP LOCKED
                       LIMIT 1
                   )
                   UPDATE iris_autonomous_jobs AS job
                   SET status=CASE
                           WHEN candidate.status='recovery_pending' THEN 'recovering'
                           ELSE 'running'
                       END,
                       attempts=job.attempts+1,
                       locked_by=%s,
                       locked_at=NOW()
                   FROM candidate
                   WHERE job.id=candidate.id
                   RETURNING job.*""",
                (self.scope_id, ['news_collect','ledger_verify'] + ([queue_bridge.JOB_TYPE] if queue_bridge.enabled() else []), self.worker_id),
            ).fetchone()
            conn.commit()
            return row

    def execute(self, job: dict[str, Any]):
        if job["job_type"] == queue_bridge.JOB_TYPE:
            return queue_bridge.execute(job)
        if job["job_type"] == "news_collect":
            return collect_news(
                Path("/tmp/iris-autonomous"),
                job["scope_id"],
                int(job["payload"].get("max_items_per_feed", 10)),
            )
        if job["job_type"] == "ledger_verify":
            return PostgresEvidenceLedger(self.database_url, job["scope_id"]).verify()
        raise RuntimeGuardError(f"UNKNOWN_AUTONOMOUS_JOB_TYPE:{job['job_type']}")

    def finish(self, job, error: str | None):
        with self.connect() as conn:
            if error is None:
                conn.execute(
                    """UPDATE iris_autonomous_jobs
                       SET status='succeeded',
                           finished_at=NOW(),
                           locked_by=NULL,
                           locked_at=NULL,
                           last_error=NULL
                       WHERE id=%s AND locked_by=%s""",
                    (job["id"], self.worker_id),
                )
            elif recovery_status_for_failure(
                int(job["attempts"]), int(job["max_attempts"])
            ) == "recovery_pending":
                conn.execute(
                    """UPDATE iris_autonomous_jobs
                       SET status='recovery_pending',
                           run_at=NOW()+(LEAST(attempts, 5)*INTERVAL '30 seconds'),
                           locked_by=NULL,
                           locked_at=NULL,
                           last_error=%s
                       WHERE id=%s AND locked_by=%s""",
                    (error[:2000], job["id"], self.worker_id),
                )
            else:
                conn.execute(
                    """UPDATE iris_autonomous_jobs
                       SET status='recovery_failed',
                           finished_at=NOW(),
                           locked_by=NULL,
                           locked_at=NULL,
                           last_error=%s
                       WHERE id=%s AND locked_by=%s""",
                    (error[:2000], job["id"], self.worker_id),
                )
            conn.commit()

    def hold_event(self, job, reason):
        if reason not in ('WAITING_HOST','RECOVERY_REQUIRED'):
            raise RuntimeGuardError('EVENT_QUEUE_HOLD_REASON_INVALID')
        with self.connect() as conn:
            updated=conn.execute("""UPDATE iris_autonomous_jobs SET status='recovery_pending',run_at='infinity',
                    locked_by=NULL,locked_at=NULL,last_error=%s
                    WHERE id=%s AND locked_by=%s AND scope_id=%s AND job_type=%s""",
                    (reason,job['id'],self.worker_id,job['scope_id'],queue_bridge.JOB_TYPE)).rowcount
            if updated!=1:raise RuntimeGuardError('EVENT_QUEUE_WORKER_LEASE_LOST')
            conn.commit()

    def tick(self, max_jobs: int = 5):
        self.initialize()
        scheduled = self.schedule_recurring()
        completed = []
        for _ in range(max(1, min(max_jobs, 20))):
            job = self.claim()
            if job is None:
                break
            try:
                result = self.execute(job)
                if job['job_type']==queue_bridge.JOB_TYPE and result.get('status') in ('WAITING_HOST','RECOVERY_REQUIRED'):
                    self.hold_event(job,result['status'])
                    if result['status']=='WAITING_HOST':
                        try: queue_bridge.reconcile_hold(job)
                        except Exception: result['queue_wake_status']='RECOVERY_REQUIRED'
                    completed.append({'status':result['status'],'job_id':job['id'],'job_type':job['job_type'],'result':result})
                elif isinstance(result, dict) and result.get("status") == "recovery_pending":
                    message = "RECOVERY_REQUIRED: " + json.dumps(
                        result.get("recovery") or {},
                        ensure_ascii=False,
                        default=str,
                    )[:1800]
                    next_status = recovery_status_for_failure(
                        int(job["attempts"]), int(job["max_attempts"])
                    )
                    self.finish(job, message)
                    completed.append(
                        {
                            "status": next_status,
                            "job_id": job["id"],
                            "job_type": job["job_type"],
                            "result": result,
                            "error": message,
                        }
                    )
                else:
                    self.finish(job, None)
                    completed.append(
                        {
                            "status": "succeeded",
                            "job_id": job["id"],
                            "job_type": job["job_type"],
                            "result": result,
                        }
                    )
            except Exception as exc:
                message = f"EVENT_QUEUE_ERROR:{type(exc).__name__}" if job.get("job_type")==queue_bridge.JOB_TYPE else f"{type(exc).__name__}: {exc}"
                next_status = recovery_status_for_failure(
                    int(job["attempts"]), int(job["max_attempts"])
                )
                self.finish(job, message)
                completed.append(
                    {
                        "status": next_status,
                        "job_id": job["id"],
                        "job_type": job["job_type"],
                        "error": message,
                    }
                )
        has_recovery = any(
            item["status"] in {"recovery_pending", "recovery_failed", "RECOVERY_REQUIRED"}
            for item in completed
        )
        return {
            "status": "recovery" if has_recovery else ("processed" if completed else "idle"),
            "scheduled": scheduled,
            "processed": len(completed),
            "jobs": completed,
            "worker_id": self.worker_id,
        }


def main():
    worker = AutonomousWorker(
        os.getenv("DATABASE_URL", "").strip(),
        os.getenv("IRIS_AUTONOMOUS_SCOPE", "default"),
    )
    result = worker.tick()
    print(json.dumps(result, ensure_ascii=False, default=str))
    # Pending recovery is a successfully scheduled continuation. Only exhausted
    # recovery is terminally unsuccessful and should fail the workflow run.
    return 1 if any(job["status"] == "recovery_failed" for job in result["jobs"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
