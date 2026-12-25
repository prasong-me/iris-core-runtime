"""Event-driven runner: registered nodes only, transactional checkpoints, host boundary."""
import json
import secrets
from . import registry
from .contracts import identity, payload, sha, encode
from .postgres_logbook import make_logbook
from .nodes import intake, source_read, model_analyze, verify, record, deliver, loopback, provenance, verify_join, knowledge_search, knowledge_read, knowledge_resume, artifact_build, artifact_prepare, artifact_write, artifact_readback, artifact_render, artifact_deliver
from ..errors import RuntimeGuardError

LOCAL={'iris.intake':intake.run,'iris.verify':verify.run,'iris.record':record.run,'iris.deliver':deliver.run,'iris.loopback':loopback.run,'iris.knowledge.resume':knowledge_resume.run,'iris.artifact.build':artifact_build.run,'iris.artifact.prepare':artifact_prepare.run,'iris.artifact.deliver':artifact_deliver.run}
WORKSPACE={'iris.artifact.write':artifact_write.run,'iris.artifact.readback':artifact_readback.run,'iris.artifact.render':artifact_render.run}
HOST_TOOLS={'iris.source.read':source_read,'iris.knowledge.search':knowledge_search,'iris.knowledge.read':knowledge_read}

class Runner:
    def __init__(self, scope_root, scope_id, job_id, *, book=None):
        self.scope_id=identity(scope_id,'scope_id'); self.job_id=identity(job_id,'job_id')
        self.book=book if book is not None else make_logbook(scope_root,self.scope_id,self.job_id)
    def _check(self,c,state):
        if not state or state['scope_id']!=self.scope_id:
            raise RuntimeGuardError('EVENT_JOB_NOT_FOUND')
        if registry.definition(state['workflow_id'])['registry_sha256']!=state['registry_sha256']:
            raise RuntimeGuardError('EVENT_REGISTRY_VERSION_MISMATCH')
        ledger=self.book.verify(c)
        if ledger['head']!=state['head'] or ledger['entries']!=state['sequence']:
            raise RuntimeGuardError('EVENT_CHECKPOINT_MISMATCH')
        if ledger['entries'] and c.execute('SELECT body FROM events ORDER BY seq DESC LIMIT 1').fetchone():
            last=json.loads(c.execute('SELECT body FROM events ORDER BY seq DESC LIMIT 1').fetchone()['body'])
            if last.get('state_hash')!=sha({k:v for k,v in state.items() if k!='head'}):
                raise RuntimeGuardError('EVENT_CHECKPOINT_STATE_HASH_MISMATCH')
        return ledger
    def _persist(self,c,state,event_type,body):
        state['sequence']+=1
        event={'type':event_type,'job_id':self.job_id,'scope_id':self.scope_id,'payload_id':state['payload_id'],'causation_id':state.get('event_id'),'detail':body}
        event_id=f'{self.job_id}:{state["sequence"]}'
        state['event_id']=event_id
        event['state_hash']=sha({k:v for k,v in state.items() if k!='head'})
        state['head']=self.book.append(c,event_id,event)
        self.book.save(c,state)
    def _public(self,c,s):
        ledger=self._check(c,s)
        return {'scope_id':self.scope_id,'job_id':self.job_id,'payload_id':s['payload_id'],'registry_sha256':s['registry_sha256'],'status':s['status'],'event_type':s['event_type'],'checkpoint':s['event_id'],'next_action':s['next_action'],'host_request':s.get('host_request'),'result':s.get('result'),'error':s.get('error'),'ledger':ledger}
    def start(self,workflow_id,command,payload_id=None):
        nodes=registry.flow(workflow_id)
        d=payload({'command':command}); intake.run(d)
        provided_id=identity(payload_id,'payload_id') if payload_id is not None else None
        job_hash=sha({'workflow_id':workflow_id,'data':d,**({'payload_id':provided_id} if provided_id is not None else {})})
        with self.book.transaction(create=True) as c:
            existing=self.book.get(c)
            if existing:
                self._check(c,existing)
                if existing['job_hash']!=job_hash: raise RuntimeGuardError('EVENT_JOB_IDEMPOTENCY_CONFLICT')
                return self._public(c,existing)
            s={'scope_id':self.scope_id,'job_id':self.job_id,'workflow_id':workflow_id,'registry_sha256':registry.definition(workflow_id)['registry_sha256'],'job_hash':job_hash,'payload_id':provided_id or sha(d),'sequence':0,'index':0,'event_type':nodes[0].input_event,'data':d,'status':'READY','next_action':'ADVANCE','head':None}
            self._persist(c,s,'JOB_ACCEPTED',{'input_sha256':sha(d)})
            return self._drive(c,s)
    def _drive(self,c,s):
        flow=registry.flow(s['workflow_id'])
        while s['status']=='READY':
            try:
                join=registry.JOINS.get(s['workflow_id'])
                if join and s['event_type']=='iris.model.result':
                    if set(s.get('branch_results',{}))!={'iris.provenance.recorded'}:
                        raise RuntimeGuardError('EVENT_JOIN_INPUT_MISSING')
                    branch=s.pop('branch_results')['iris.provenance.recorded']
                    s['data']={'candidate':s['data'],'provenance':branch}
                    s['event_type']=join['output_event']
                    self._persist(c,s,'EVENT_JOIN_READY',{'join_id':join['join_id'],'required_events':join['required_events'],'output_sha256':sha(s['data'])})
                subscribers=registry.subscriptions(s['workflow_id'],s['event_type'])
                if join and len(subscribers)>1:
                    local=[n for n in subscribers if n.node_id=='iris.provenance']
                    hosts=[n for n in subscribers if n.mode=='host_model']
                    if len(local)!=1 or len(hosts)!=1: raise RuntimeGuardError('EVENT_FANOUT_BINDING_INVALID')
                    branch=s.setdefault('branch_results',{})
                    if local[0].output_event not in branch:
                        output=payload(provenance.run(s['data']))
                        branch[local[0].output_event]=output;s['index']+=1
                        self._persist(c,s,'NODE_COMPLETED',{'node_id':local[0].node_id,'node_version':local[0].version,'output_sha256':sha(output),'output_event':local[0].output_event})
                    node=hosts[0]
                else:
                    node=registry.binding(s['workflow_id'],s['event_type'])
                if node.mode!='local':
                    specific=HOST_TOOLS[node.node_id].request(s['data'],self.scope_id) if node.mode=='host_tool' else model_analyze.request(s['data'])
                    req={'request_id':secrets.token_hex(16),'scope_id':self.scope_id,'job_id':self.job_id,'payload_id':s['payload_id'],'node_id':node.node_id,'node_version':node.version,'input_sha256':sha(specific),'request':specific}
                    s['host_checkpoint']={'request_id':req['request_id'],'node_id':node.node_id,'event_type':s['event_type'],'index':s['index'],'data':s['data'],'branch_results':s.get('branch_results')}
                    s.update(status='WAITING_HOST',next_action='SUBMIT_HOST_RECEIPT',host_request=req)
                    self._persist(c,s,'HOST_REQUESTED',{'node_id':node.node_id,'request_id':req['request_id'],'input_sha256':req['input_sha256']})
                    break
                output=payload(verify_join.run_join(s['data']) if node.node_id=='iris.verify' and node.version=='2.0.0' else WORKSPACE[node.node_id](s['data'],self.book.directory) if node.node_id in WORKSPACE else LOCAL[node.node_id](s['data']))
                self._transition(c,s,node,output)
            except RuntimeGuardError as e:
                s.update(status='RECOVERY_REQUIRED',error=str(e),next_action='RECONCILE_CHECKPOINT')
                self._persist(c,s,'NODE_RECOVERY_REQUIRED',{'node_id':node.node_id if 'node' in locals() else None,'error':str(e)})
        return self._public(c,s)
    def _transition(self,c,s,node,output):
        s['data']=output; s['index']+=1; s['event_type']=node.output_event
        if s['index']==len(registry.flow(s['workflow_id'])):
            s.pop('host_checkpoint',None)
            if s['workflow_id'] in ('report-artifact.v1','knowledge-artifact.v1'):
                art=output['artifact']
                output['manifest']={'job_id':self.job_id,'scope_id':self.scope_id,'payload_id':s['payload_id'],'target_id':art['target_id'],'version_sha256':art['version_sha256'],'shared_logbook_ref':getattr(self.book,'reference','event-jobs/'+self.job_id+'/LOGBOOK.sqlite3'),'final_checkpoint_ref':f"{self.job_id}:{s['sequence']+1}",'registered_exit_node':node.node_id,'status':'DELIVERY_READY'}
            s.update(status='COMPLETE',next_action='RETURN_TO_EXISTING_QUEUE',result=output)
        else: s.update(status='READY',next_action='ADVANCE')
        self._persist(c,s,'NODE_COMPLETED',{'node_id':node.node_id,'node_version':node.version,'output_sha256':sha(output),'output_event':node.output_event})
    def read_artifact(self):
        """Read and verify exact delivered artifact within the authoritative store transaction."""
        with self.book.transaction() as c:
            state=self._public(c,self.book.get(c))
            artifact=(state.get('result') or {}).get('artifact',{})
            if state['status']!='COMPLETE' or artifact.get('delivery_status')!='DELIVERY_READY':
                raise RuntimeGuardError('EVENT_PREVIEW_NOT_DELIVERABLE')
            raw=artifact_readback.read(artifact,self.book.directory)
            return state,raw

    def status(self):
        with self.book.transaction() as c:
            return self._public(c,self.book.get(c))
    def advance(self):
        with self.book.transaction() as c:
            s=self.book.get(c); self._check(c,s)
            return self._drive(c,s)
    def recover(self,checkpoint):
        """Registered safe recovery only: retry one read-only tool/model stage from exact checkpoint.
        No automatic recovery, fabricated receipt, or replay of unknown external writes.
        """
        with self.book.transaction() as c:
            s=self.book.get(c); self._check(c,s)
            if s['status']!='RECOVERY_REQUIRED' or checkpoint!=s['event_id']:
                raise RuntimeGuardError('EVENT_RECOVERY_CHECKPOINT_MISMATCH')
            if s.get('error') not in ('EVENT_HOST_REPORTED_ERROR','EVENT_MODEL_OUTPUT_INVALID','EVENT_SOURCE_RECEIPT_INVALID','EVENT_KNOWLEDGE_SEARCH_RECEIPT_INVALID','EVENT_KNOWLEDGE_READ_RECEIPT_INVALID'):
                raise RuntimeGuardError('EVENT_RECOVERY_ROUTE_NOT_REGISTERED')
            saved=s.get('host_checkpoint')
            if not saved:raise RuntimeGuardError('EVENT_RECOVERY_HOST_CHECKPOINT_MISSING')
            target=registry.binding(s['workflow_id'],saved['event_type'],saved['node_id'])
            if target.mode not in ('host_tool','host_model') or target.node_id not in (*HOST_TOOLS,'iris.model.analyze'):
                raise RuntimeGuardError('EVENT_RECOVERY_ROUTE_NOT_REGISTERED')
            prior_error=s.pop('error');s.pop('result',None);s.pop('host_request',None)
            s.update(status='READY',next_action='ADVANCE',event_type=saved['event_type'],index=saved['index'],data=saved['data'])
            if saved['branch_results'] is not None:s['branch_results']=saved['branch_results']
            else:s.pop('branch_results',None)
            self._persist(c,s,'RECOVERY_AUTHORIZED',{'previous_checkpoint':checkpoint,'previous_request_id':saved['request_id'],'reason':prior_error,'node_id':saved['node_id']})
            return self._drive(c,s)
    def receipt(self,receipt):
        r=payload(receipt)
        with self.book.transaction() as c:
            s=self.book.get(c); self._check(c,s)
            rid=identity(r.get('request_id'),'request_id')
            old=c.execute('SELECT body FROM receipts WHERE request_id=?',(rid,)).fetchone()
            if old:
                if old['body']!=encode(r): raise RuntimeGuardError('EVENT_RECEIPT_IDEMPOTENCY_CONFLICT')
                return self._public(c,s)
            request=s.get('host_request')
            if s['status']!='WAITING_HOST' or not request: raise RuntimeGuardError('EVENT_HOST_REQUEST_NOT_PENDING')
            keys={'request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256','output_sha256','output','outcome'}
            if set(r)!=keys or any(r.get(k)!=request[k] for k in ('request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256')):
                raise RuntimeGuardError('EVENT_HOST_RECEIPT_CORRELATION_FAILED')
            output=payload(r['output'])
            if r['output_sha256']!=sha(output) or r['outcome'] not in ('ok','error'):
                raise RuntimeGuardError('EVENT_HOST_RECEIPT_HASH_OR_OUTCOME_INVALID')
            c.execute('INSERT INTO receipts VALUES (?,?)',(rid,encode(r)))
            s.pop('host_request'); node=registry.binding(s['workflow_id'],s['event_type'],request['node_id'])
            s['status']='READY'
            self._persist(c,s,'HOST_RECEIPT_ACCEPTED',{'request_id':rid,'output_sha256':r['output_sha256'],'receipt_sha256':sha(r),'attestation':'AUTHENTICATED_HOST_REPORTED','outcome':r['outcome']})
            try:
                if r['outcome']=='error': raise RuntimeGuardError('EVENT_HOST_REPORTED_ERROR')
                if node.mode=='host_tool':
                    output=payload(HOST_TOOLS[node.node_id].result({**s['data'],'scope_id':self.scope_id},output))
                self._transition(c,s,node,output)
            except RuntimeGuardError as e:
                s.update(status='RECOVERY_REQUIRED',error=str(e),next_action='RECONCILE_CHECKPOINT')
                self._persist(c,s,'NODE_RECOVERY_REQUIRED',{'node_id':node.node_id,'error':str(e)})
            return self._drive(c,s)
