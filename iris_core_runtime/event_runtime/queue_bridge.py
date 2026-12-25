"""Adapter to the EXISTING iris_autonomous_jobs table; no second queue or new credentials."""
from __future__ import annotations
import json
import os
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from ..errors import RuntimeGuardError
from ..security import jailed_path
from .contracts import identity, payload, sha
from .registry import flow
from .nodes.intake import run as validate_intake
from .postgres_logbook import backend

JOB_TYPE='event_runtime_v1'
GATE_MARKER='iris_event_queue_isolation_v1'


def enabled():
    return os.getenv('IRIS_EVENT_QUEUE_ENABLED','').lower()=='true'


def connection():
    if not enabled():raise RuntimeGuardError('EVENT_QUEUE_NOT_ENABLED')
    url=os.getenv('DATABASE_URL','').strip()
    if not url:raise RuntimeGuardError('EVENT_QUEUE_DATABASE_REQUIRED')
    try: return psycopg.connect(url,row_factory=dict_row)
    except psycopg.Error as exc: raise RuntimeGuardError("EVENT_QUEUE_DATABASE_UNAVAILABLE:"+type(exc).__name__) from None


def require_gate(conn):
    row=conn.execute("SELECT pg_get_functiondef('public.iris_claim_autonomous_job(text,text)'::regprocedure) AS definition").fetchone()
    if not row or GATE_MARKER not in row['definition'] or 'job_type' not in row['definition']:
        raise RuntimeGuardError('EVENT_QUEUE_EDGE_ISOLATION_UNVERIFIED')


def job_key(scope_id,job_id):
    return 'event-runtime:'+sha({'scope_id':identity(scope_id,'scope_id'),'job_id':identity(job_id,'job_id')})


def enqueue(scope_id,job_id,workflow_id,command,payload_id=None):
    flow(workflow_id); validate_intake({'command':command})
    data=payload({'job_id':job_id,'workflow_id':workflow_id,'command':command,**({'payload_id':identity(payload_id,'payload_id')} if payload_id is not None else {})})
    key=job_key(scope_id,job_id)
    with connection() as conn:
        require_gate(conn)
        conn.execute('''INSERT INTO iris_autonomous_jobs (job_key,job_type,scope_id,payload,run_at)
                        VALUES (%s,%s,%s,%s::jsonb,NOW()) ON CONFLICT(job_key) DO NOTHING''',(key,JOB_TYPE,scope_id,json.dumps(data,ensure_ascii=False)))
        row=conn.execute('SELECT id,job_key,job_type,scope_id,payload,status FROM iris_autonomous_jobs WHERE job_key=%s',(key,)).fetchone()
        if not row or row['job_type']!=JOB_TYPE or row['scope_id']!=scope_id or row['payload']!=data:
            raise RuntimeGuardError('EVENT_QUEUE_IDEMPOTENCY_CONFLICT')
        return {'job_id':job_id,'scope_id':scope_id,'queue_job_id':row['id'],'job_key':key,'status':row['status'],'next_action':'READ_EVENT_STATUS'}


def wake_existing(scope_id,job_id):
    """Requeue ONLY the matching existing held job; never manufacture a job on receipt."""
    with connection() as conn:
        require_gate(conn)
        updated=conn.execute('''UPDATE iris_autonomous_jobs SET status='queued',run_at=NOW(),last_error=NULL
                                WHERE job_key=%s AND scope_id=%s AND job_type=%s
                                AND status='recovery_pending' AND last_error IN ('WAITING_HOST','RECOVERY_REQUIRED') ''',(job_key(scope_id,job_id),scope_id,JOB_TYPE)).rowcount
        return bool(updated)


def scope_workspace(scope_id):
    if (backend()=='sqlite' and os.getenv('IRIS_EVENT_DURABLE_WORKSPACE','').lower()!='true') or not os.getenv('IRIS_RUNTIME_WORKSPACE'):
        raise RuntimeGuardError('EVENT_QUEUE_DURABLE_WORKSPACE_REQUIRED')
    root=Path(os.environ['IRIS_RUNTIME_WORKSPACE'])
    if not root.is_absolute():raise RuntimeGuardError('EVENT_QUEUE_WORKSPACE_NOT_ABSOLUTE')
    return jailed_path(jailed_path(root,'scopes'),identity(scope_id,'scope_id'))


def execute(job):
    from ..tools import ToolContext
    from . import gateway
    if not enabled():raise RuntimeGuardError('EVENT_QUEUE_NOT_ENABLED')
    scope_id=job['scope_id']; data=job['payload']
    if job['job_type']!=JOB_TYPE or job['job_key']!=job_key(scope_id,data.get('job_id')):
        raise RuntimeGuardError('EVENT_QUEUE_BINDING_MISMATCH')
    ctx=ToolContext(resolve_scope=scope_workspace)
    args={'scope_id':scope_id,**data}
    result=gateway.start(ctx,args)
    if result['status']=='READY':result=gateway.advance(ctx,{'scope_id':scope_id,'job_id':data['job_id']})
    if result['status']=='COMPLETE':
        return gateway.persist(ctx,{'scope_id':scope_id,'job_id':data['job_id']})
    if result['status'] not in ('WAITING_HOST','RECOVERY_REQUIRED'):
        raise RuntimeGuardError('EVENT_QUEUE_UNEXPECTED_STATE')
    return result


def reconcile_hold(job):
    """Close race where host receipt arrived immediately before worker parked the queue job."""
    from ..tools import ToolContext
    from . import gateway
    state=gateway.status(ToolContext(resolve_scope=scope_workspace),{'scope_id':job['scope_id'],'job_id':job['payload']['job_id']})
    if state['status'] in ('COMPLETE','RECOVERY_REQUIRED'):
        wake_existing(job['scope_id'],job['payload']['job_id'])
