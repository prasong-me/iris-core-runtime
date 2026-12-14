from __future__ import annotations
import json, os, socket, uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import psycopg
from psycopg.rows import dict_row
from .errors import RuntimeBlocked
from .news import collect_news
from .storage import PostgresEvidenceLedger

SCHEMA = """
CREATE TABLE IF NOT EXISTS iris_autonomous_jobs (
 id BIGSERIAL PRIMARY KEY, job_key TEXT NOT NULL UNIQUE, job_type TEXT NOT NULL,
 scope_id TEXT NOT NULL, payload JSONB NOT NULL DEFAULT '{}'::jsonb,
 status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','succeeded','failed')),
 run_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), attempts INTEGER NOT NULL DEFAULT 0,
 max_attempts INTEGER NOT NULL DEFAULT 3, locked_by TEXT, locked_at TIMESTAMPTZ,
 last_error TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS iris_autonomous_jobs_due ON iris_autonomous_jobs(status,run_at,id);
"""

class AutonomousWorker:
    """Durable Postgres queue; one bounded job per scheduled invocation."""
    def __init__(self, database_url: str, scope_id: str = "default"):
        if not database_url: raise RuntimeBlocked("DATABASE_URL_REQUIRED_FOR_AUTONOMOUS_WORKER")
        self.database_url=database_url; self.scope_id=scope_id
        self.worker_id=f"{socket.gethostname()}:{uuid.uuid4().hex[:12]}"
    def connect(self): return psycopg.connect(self.database_url,row_factory=dict_row)
    def initialize(self):
        with self.connect() as conn:
            conn.execute(SCHEMA)
            conn.execute("""UPDATE iris_autonomous_jobs SET status='queued',locked_by=NULL,locked_at=NULL
                WHERE status='running' AND locked_at < NOW()-INTERVAL '10 minutes'""")
            conn.commit()
    def schedule_recurring(self, now: datetime | None = None) -> int:
        minute=(now or datetime.now(timezone.utc)).replace(second=0,microsecond=0)
        jobs=[(f"news_collect:{self.scope_id}:{minute.isoformat()}","news_collect",{"max_items_per_feed":10}),
              (f"ledger_verify:{self.scope_id}:{minute.isoformat()}","ledger_verify",{})]
        inserted=0
        with self.connect() as conn:
            for key,kind,payload in jobs:
                cur=conn.execute("""INSERT INTO iris_autonomous_jobs(job_key,job_type,scope_id,payload,run_at)
                    VALUES(%s,%s,%s,%s::jsonb,%s) ON CONFLICT(job_key) DO NOTHING""",
                    (key,kind,self.scope_id,json.dumps(payload),minute))
                inserted+=cur.rowcount
            conn.commit()
        return inserted
    def claim(self):
        with self.connect() as conn:
            row=conn.execute("""WITH candidate AS (
                SELECT id FROM iris_autonomous_jobs WHERE status='queued' AND run_at<=NOW()
                ORDER BY run_at,id FOR UPDATE SKIP LOCKED LIMIT 1)
                UPDATE iris_autonomous_jobs j SET status='running',attempts=j.attempts+1,
                locked_by=%s,locked_at=NOW() FROM candidate WHERE j.id=candidate.id RETURNING j.*""",
                (self.worker_id,)).fetchone()
            conn.commit(); return row
    def execute(self,job: dict[str,Any]):
        if job["job_type"]=="news_collect":
            return collect_news(Path("/tmp/iris-autonomous"),job["scope_id"],
                                int(job["payload"].get("max_items_per_feed",10)))
        if job["job_type"]=="ledger_verify":
            return PostgresEvidenceLedger(self.database_url,job["scope_id"]).verify()
        raise RuntimeBlocked(f"UNKNOWN_AUTONOMOUS_JOB_TYPE:{job['job_type']}")
    def finish(self,job,error: str | None):
        with self.connect() as conn:
            if error is None:
                conn.execute("""UPDATE iris_autonomous_jobs SET status='succeeded',finished_at=NOW(),
                    locked_by=NULL,locked_at=NULL,last_error=NULL WHERE id=%s AND locked_by=%s""",
                    (job["id"],self.worker_id))
            elif job["attempts"]<job["max_attempts"]:
                conn.execute("""UPDATE iris_autonomous_jobs SET status='queued',
                    run_at=NOW()+(LEAST(attempts,5)*INTERVAL '30 seconds'),
                    locked_by=NULL,locked_at=NULL,last_error=%s WHERE id=%s AND locked_by=%s""",
                    (error[:2000],job["id"],self.worker_id))
            else:
                conn.execute("""UPDATE iris_autonomous_jobs SET status='failed',finished_at=NOW(),
                    locked_by=NULL,locked_at=NULL,last_error=%s WHERE id=%s AND locked_by=%s""",
                    (error[:2000],job["id"],self.worker_id))
            conn.commit()
    def tick(self, max_jobs: int = 5):
        self.initialize(); scheduled=self.schedule_recurring(); completed=[]
        for _ in range(max(1,min(max_jobs,20))):
            job=self.claim()
            if job is None: break
            try:
                result=self.execute(job); self.finish(job,None)
                completed.append({"status":"succeeded","job_id":job["id"],"job_type":job["job_type"],"result":result})
            except Exception as exc:
                message=f"{type(exc).__name__}: {exc}"; self.finish(job,message)
                completed.append({"status":"retry_or_failed","job_id":job["id"],"job_type":job["job_type"],"error":message})
        return {"status":"processed" if completed else "idle","scheduled":scheduled,
                "processed":len(completed),"jobs":completed,"worker_id":self.worker_id}

def main():
    worker=AutonomousWorker(os.getenv("DATABASE_URL","").strip(),os.getenv("IRIS_AUTONOMOUS_SCOPE","default"))
    result=worker.tick(); print(json.dumps(result,ensure_ascii=False,default=str))
    return 0 if result["status"] in {"idle","processed"} and all(j["status"] == "succeeded" for j in result["jobs"]) else 1
if __name__=="__main__": raise SystemExit(main())
