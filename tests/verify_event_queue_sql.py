"""Run: python tests/verify_event_queue_sql.py /path/to/postgresql/bin .
Requires PostgreSQL binaries; runs an isolated disposable cluster with no server socket.
"""
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from iris_core_runtime.autonomous import SCHEMA, RECOVERY_MIGRATION


def main(binary_dir):
    binary_dir=Path(binary_dir)
    migration=(Path(__file__).resolve().parents[1]/'supabase/migrations/20261225094600_iris_event_queue_isolation.sql').read_text()
    migration=migration.replace('-- iris_event_queue_isolation_v1','/* iris_event_queue_isolation_v1 */')
    sql=['CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role;',
         ' '.join(SCHEMA.splitlines()),' '.join(RECOVERY_MIGRATION.splitlines()),
         'ALTER TABLE iris_autonomous_jobs ADD COLUMN last_run_at timestamptz;',
         ' '.join(line.strip() for line in migration.splitlines() if not line.lstrip().startswith('--')),
         "INSERT INTO iris_autonomous_jobs(job_key,job_type,scope_id,payload) VALUES ('fixture-event','event_runtime_v1','default','{}'), ('fixture-news','news_collect','default','{}'), ('fixture-other','news_collect','other','{}');",
         "SELECT job_type AS edge_claim_type, scope_id FROM iris_claim_autonomous_job('default','edge-fixture');",
         "SELECT count(*)=1 AS event_untouched FROM iris_autonomous_jobs WHERE job_key='fixture-event' AND status='queued';",
         "WITH candidate AS (SELECT id,status FROM iris_autonomous_jobs WHERE scope_id='default' AND job_type=ANY(ARRAY['event_runtime_v1']) AND status IN ('queued','recovery_pending') AND run_at<=NOW() ORDER BY run_at,id FOR UPDATE SKIP LOCKED LIMIT 1) UPDATE iris_autonomous_jobs AS job SET status='running',attempts=job.attempts+1,locked_by='python-fixture',locked_at=NOW() FROM candidate WHERE job.id=candidate.id RETURNING job.job_type AS python_claim_type;",
         "UPDATE iris_autonomous_jobs SET status='recovery_pending',run_at='infinity',locked_by=NULL,locked_at=NULL,last_error='WAITING_HOST' WHERE job_key='fixture-event' AND locked_by='python-fixture';",
         "SELECT count(*)=1 AS waiting_not_due FROM iris_autonomous_jobs WHERE job_key='fixture-event' AND status='recovery_pending' AND run_at>NOW();",
         "UPDATE iris_autonomous_jobs SET status='queued',run_at=NOW(),last_error=NULL WHERE job_key='fixture-event' AND scope_id='default' AND job_type='event_runtime_v1' AND status='recovery_pending' AND last_error IN ('WAITING_HOST','RECOVERY_REQUIRED');",
         "SELECT count(*)=1 AS wake_due FROM iris_autonomous_jobs WHERE job_key='fixture-event' AND status='queued' AND run_at<=NOW();",
         "SELECT position('iris_event_queue_isolation_v1' in pg_get_functiondef('public.iris_claim_autonomous_job(text,text)'::regprocedure))>0 AS gate_verified;"]
    with TemporaryDirectory(prefix='iris-pg-fixture-') as directory:
        data=Path(directory)/'data'
        subprocess.run([str(binary_dir/'initdb'),'-D',str(data),'--username=iris_fixture','--auth=trust','--no-locale','--encoding=UTF8'],check=True,capture_output=True,text=True)
        result=subprocess.run([str(binary_dir/'postgres'),'--single','-D',str(data),'postgres'],input='\n'.join(sql)+'\n',capture_output=True,text=True,check=True)
        output=result.stdout+result.stderr
        assert 'ERROR:' not in output and 'FATAL:' not in output,output
        for key,value in {'edge_claim_type':'news_collect','event_untouched':'t','python_claim_type':'event_runtime_v1','waiting_not_due':'t','wake_due':'t','gate_verified':'t'}.items():
            assert f'{key} = "{value}"' in output,output
            print(f'{key}: PASS')
        print('6/6 PostgreSQL SQL assertions passed (single-user isolated fixture)')

if __name__=='__main__':main(sys.argv[1])
