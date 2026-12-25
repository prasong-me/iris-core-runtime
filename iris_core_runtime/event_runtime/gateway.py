"""MCP bridge for registered event jobs. No credentials or caller-selected routes."""
import os
from .contracts import identity, payload, sha
from .registry import definition, WORKFLOWS
from .runner import Runner
from . import queue_bridge
from .postgres_logbook import backend
from ..errors import RuntimeGuardError, DuplicateEvidenceError
from ..storage import get_ledger, storage_backend_name


def enabled():
    return os.getenv('IRIS_EVENT_RUNTIME_ENABLED','').lower()=='true'


def _runner(ctx,args):
    if not enabled(): raise RuntimeGuardError('EVENT_RUNTIME_NOT_ENABLED')
    if os.getenv('VERCEL') or (backend()=='sqlite' and os.getenv('RENDER') and os.getenv('IRIS_EVENT_DURABLE_WORKSPACE')!='true'):
        raise RuntimeGuardError('EVENT_DURABLE_WORKSPACE_REQUIRED')
    scope=identity(args.get('scope_id','default'),'scope_id')
    allowed={s.strip() for s in os.getenv('IRIS_EVENT_ALLOWED_SCOPES','').split(',') if s.strip()}
    if scope not in allowed: raise RuntimeGuardError('EVENT_SCOPE_DENIED')
    return Runner(ctx.resolve_scope(scope),scope,identity(args.get('job_id'),'job_id'))


def _verify_args(args, required, optional=()):
    if not isinstance(args,dict) or not set(required)<=set(args) or not set(args)<=set(required)|set(optional):
        raise RuntimeGuardError('EVENT_TOOL_ARGUMENTS_INVALID')


def start(ctx,args):
    _verify_args(args,('job_id','workflow_id','command'),('scope_id','payload_id'))
    return _runner(ctx,args).start(args['workflow_id'],args['command'],args.get('payload_id'))


def status(ctx,args):
    _verify_args(args,('job_id',),('scope_id',)); return _runner(ctx,args).status()


def advance(ctx,args):
    _verify_args(args,('job_id',),('scope_id',)); return _runner(ctx,args).advance()


def recover(ctx,args):
    _verify_args(args,('job_id','checkpoint'),('scope_id',))
    return _runner(ctx,args).recover(args['checkpoint'])

def receipt(ctx,args):
    _verify_args(args,('job_id','receipt'),('scope_id',)); runner=_runner(ctx,args); result=runner.receipt(args['receipt'])
    if queue_bridge.enabled() and result['status'] in ('COMPLETE','RECOVERY_REQUIRED'):
        try: result['queue_wake_requested']=queue_bridge.wake_existing(runner.scope_id,runner.job_id)
        except Exception as exc: result['queue_wake_status']='RECOVERY_REQUIRED:'+type(exc).__name__
    return result


def enqueue(ctx,args):
    _verify_args(args,('job_id','workflow_id','command'),('scope_id','payload_id'))
    runner=_runner(ctx,args)
    # The worker and host must point to the very same durable scope directory.
    if queue_bridge.scope_workspace(runner.scope_id).resolve()!=ctx.resolve_scope(runner.scope_id).resolve():
        raise RuntimeGuardError('EVENT_QUEUE_WORKSPACE_MISMATCH')
    return queue_bridge.enqueue(runner.scope_id,runner.job_id,args['workflow_id'],args['command'],args.get('payload_id'))

def registry_read(ctx,args):
    _verify_args(args,('workflow_id',)); return definition(args['workflow_id'])


def digest_output(ctx,args):
    _verify_args(args,('output',)); return {'sha256':sha(payload(args['output']))}



def persist(ctx,args):
    """Mirror a completed local result to the existing ledger when separately enabled.
    The evidence is explicitly limited to receipt/format verification.
    """
    _verify_args(args,('job_id',),('scope_id',))
    if os.getenv('IRIS_EVENT_LEDGER_WRITE_ENABLED','').lower()!='true':
        raise RuntimeGuardError('EVENT_LEDGER_WRITE_NOT_ENABLED')
    runner=_runner(ctx,args); state=runner.status()
    if state['status']!='COMPLETE': raise RuntimeGuardError('EVENT_JOB_NOT_DELIVERABLE')
    artifact=state['result']['artifact']
    if artifact.get('delivery_status')=='DELIVERY_READY':
        state,_=runner.read_artifact()
    entry_id='event-'+sha({'scope_id':runner.scope_id,'job_id':runner.job_id})
    record={'evidence_id':entry_id,'job_id':runner.job_id,'scope_id':runner.scope_id,'payload_id':state['payload_id'],'checkpoint':state['checkpoint'],'logbook_head':state['ledger']['head'],'artifact_sha256':state['result']['artifact']['artifact_sha256'],'verification':'FORMAT_AND_RECEIPT_ONLY','semantic_verified':False,'next_action':'RETURN_TO_EXISTING_QUEUE'}
    if artifact.get('delivery_status')=='DELIVERY_READY':
        record['artifact_readback']={'target_id':artifact['target_id'],'version_sha256':artifact['version_sha256'],'status':'PERSISTED_READBACK_VERIFIED'}
    ledger=get_ledger(ctx.resolve_scope(runner.scope_id),runner.scope_id)
    if backend()=='postgres' and storage_backend_name(ledger) not in ('postgres','supabase_http'):
        raise RuntimeGuardError('EVENT_DURABLE_EVIDENCE_BACKEND_REQUIRED')
    if ledger.verify().get('valid') is not True: raise RuntimeGuardError('EVENT_EXISTING_LEDGER_INVALID')
    try:
        ledger.append('EVENT_JOB_DELIVERED',record)
    except DuplicateEvidenceError:
        pass  # Verify the exact existing record; never overwrite or repeat another action.
    verification=ledger.verify()
    entries=ledger.read_recent(100)
    matches=[e for e in entries if e.get('payload',{}).get('evidence_id')==entry_id]
    if verification.get('valid') is not True or len(matches)!=1 or matches[0].get('event_type')!='EVENT_JOB_DELIVERED' or matches[0].get('payload')!=record:
        raise RuntimeGuardError('EVENT_LEDGER_READBACK_UNVERIFIED')
    return {'status':'PERSISTED_READBACK_VERIFIED','storage_backend':storage_backend_name(ledger),'evidence':matches[0],'ledger':verification,'next_action':'RETURN_TO_EXISTING_QUEUE'}

def preview(ctx,args):
    """Read an actual completed scoped artifact again; never perform a write."""
    _verify_args(args,('job_id',),('scope_id',))
    runner=_runner(ctx,args)
    state,raw=runner.read_artifact()
    artifact=(state.get('result') or {}).get('artifact',{})
    if state['status']!='COMPLETE' or artifact.get('delivery_status')!='DELIVERY_READY' or artifact.get('preview_receipt',{}).get('status')!='STATIC_PREVIEW_CHECKED':
        raise RuntimeGuardError('EVENT_PREVIEW_NOT_DELIVERABLE')
    return {'status':'STATIC_PREVIEW_READBACK','target_id':artifact['target_id'],'version_sha256':artifact['version_sha256'],'html':raw.decode('utf-8'),'visual_verified':False,'publish':False}


def specs():
    from ..tools import ToolSpec
    id_field={'type':'string','minLength':1,'maxLength':160}
    scope={'type':'string','default':'default','maxLength':64}
    workflow={'type':'string','enum':list(WORKFLOWS)}
    def schema(required,props):return {'type':'object','required':required,'properties':props,'additionalProperties':False}
    common={'scope_id':scope,'job_id':id_field}
    receipt_fields={k:id_field for k in ('request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256','output_sha256')}
    receipt_fields.update(output={'type':'object'},outcome={'type':'string','enum':['ok','error']})
    return [
        ToolSpec('iris_event_registry','Read an explicitly registered event workflow and node identities.',schema(['workflow_id'],{'workflow_id':workflow}),registry_read),
        ToolSpec('iris_event_enqueue','Enqueue a registered workflow in the existing autonomous queue (requires explicit queue gate).',schema(['job_id','workflow_id','command'],{**common,'payload_id':id_field,'workflow_id':workflow,'command':{'type':'string','minLength':1,'maxLength':20000}}),enqueue),
        ToolSpec('iris_event_start','Submit a user command as an event. Returns pending host request or verified-format artifact; never calls a model API.',schema(['job_id','workflow_id','command'],{**common,'payload_id':id_field,'workflow_id':workflow,'command':{'type':'string','minLength':1,'maxLength':20000}}),start),
        ToolSpec('iris_event_status','Read same-job checkpoint and logbook verification.',schema(['job_id'],common),status),
        ToolSpec('iris_event_advance','Continue registered nodes from existing checkpoint; does not replay host tools.',schema(['job_id'],common),advance),
        ToolSpec('iris_event_digest','Hash structured output for the receipt. Does not execute or verify external action.',schema(['output'],{'output':{'type':'object'}}),digest_output),
        ToolSpec('iris_event_preview','Read the exact verified completed report artifact for a sandboxed local preview; no publish.',schema(['job_id'],common),preview),
        ToolSpec('iris_event_persist','Persist the completed receipt-format artifact to the existing evidence ledger and verify exact readback (requires explicit write enable).',schema(['job_id'],common),persist),
        ToolSpec('iris_event_recover','Resume one registered read-only/model recovery from the exact failed checkpoint. No automatic retry.',schema(['job_id','checkpoint'],{**common,'checkpoint':{'type':'string','minLength':1,'maxLength':200}}),recover),
        ToolSpec('iris_event_receipt','Return actual correlated host result; no arbitrary route or credentials.',schema(['job_id','receipt'],{**common,'receipt':schema(list(receipt_fields),receipt_fields)}),receipt),
    ]
