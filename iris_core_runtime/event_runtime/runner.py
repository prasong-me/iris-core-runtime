"""Event-driven runner: registered nodes only, transactional checkpoints, host boundary."""
import json
import secrets
from . import registry
from .contracts import identity, payload, sha, encode
from .logbook import Logbook
from .nodes import intake, source_read, model_analyze, verify, record, deliver, loopback
from ..errors import RuntimeGuardError

LOCAL={'iris.intake':intake.run,'iris.verify':verify.run,'iris.record':record.run,'iris.deliver':deliver.run,'iris.loopback':loopback.run}

class Runner:
    def __init__(self, scope_root, scope_id, job_id):
        self.scope_id=identity(scope_id,'scope_id'); self.job_id=identity(job_id,'job_id')
        self.book=Logbook(scope_root,self.job_id)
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
    def start(self,workflow_id,command):
        nodes=registry.flow(workflow_id)
        d=payload({'command':command}); intake.run(d)
        job_hash=sha({'workflow_id':workflow_id,'data':d})
        with self.book.transaction(create=True) as c:
            existing=self.book.get(c)
            if existing:
                self._check(c,existing)
                if existing['job_hash']!=job_hash: raise RuntimeGuardError('EVENT_JOB_IDEMPOTENCY_CONFLICT')
                return self._public(c,existing)
            s={'scope_id':self.scope_id,'job_id':self.job_id,'workflow_id':workflow_id,'registry_sha256':registry.definition(workflow_id)['registry_sha256'],'job_hash':job_hash,'payload_id':sha(d),'sequence':0,'index':0,'event_type':nodes[0].input_event,'data':d,'status':'READY','next_action':'ADVANCE','head':None}
            self._persist(c,s,'JOB_ACCEPTED',{'input_sha256':sha(d)})
            return self._drive(c,s)
    def _drive(self,c,s):
        flow=registry.flow(s['workflow_id'])
        while s['status']=='READY':
            node=registry.binding(s['workflow_id'],s['event_type'])
            try:
                if node.mode!='local':
                    specific=source_read.request(s['data'],self.scope_id) if node.mode=='host_tool' else model_analyze.request(s['data'])
                    req={'request_id':secrets.token_hex(16),'scope_id':self.scope_id,'job_id':self.job_id,'payload_id':s['payload_id'],'node_id':node.node_id,'node_version':node.version,'input_sha256':sha(specific),'request':specific}
                    s.update(status='WAITING_HOST',next_action='SUBMIT_HOST_RECEIPT',host_request=req)
                    self._persist(c,s,'HOST_REQUESTED',{'node_id':node.node_id,'request_id':req['request_id'],'input_sha256':req['input_sha256']})
                    break
                output=payload(LOCAL[node.node_id](s['data']))
                self._transition(c,s,node,output)
            except RuntimeGuardError as e:
                s.update(status='RECOVERY_REQUIRED',error=str(e),next_action='RECONCILE_CHECKPOINT')
                self._persist(c,s,'NODE_RECOVERY_REQUIRED',{'node_id':node.node_id,'error':str(e)})
        return self._public(c,s)
    def _transition(self,c,s,node,output):
        s['data']=output; s['index']+=1; s['event_type']=node.output_event
        if s['index']==len(registry.flow(s['workflow_id'])):
            s.update(status='COMPLETE',next_action='RETURN_TO_EXISTING_QUEUE',result=output)
        else: s.update(status='READY',next_action='ADVANCE')
        self._persist(c,s,'NODE_COMPLETED',{'node_id':node.node_id,'node_version':node.version,'output_sha256':sha(output),'output_event':node.output_event})
    def status(self):
        with self.book.transaction() as c:
            return self._public(c,self.book.get(c))
    def advance(self):
        with self.book.transaction() as c:
            s=self.book.get(c); self._check(c,s)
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
            s.pop('host_request'); node=registry.binding(s['workflow_id'],s['event_type'])
            s['status']='READY'
            self._persist(c,s,'HOST_RECEIPT_ACCEPTED',{'request_id':rid,'output_sha256':r['output_sha256'],'receipt_sha256':sha(r),'attestation':'AUTHENTICATED_HOST_REPORTED','outcome':r['outcome']})
            try:
                if r['outcome']=='error': raise RuntimeGuardError('EVENT_HOST_REPORTED_ERROR')
                if node.mode=='host_tool':
                    output=payload(source_read.result({**s['data'],'scope_id':self.scope_id},output))
                self._transition(c,s,node,output)
            except RuntimeGuardError as e:
                s.update(status='RECOVERY_REQUIRED',error=str(e),next_action='RECONCILE_CHECKPOINT')
                self._persist(c,s,'NODE_RECOVERY_REQUIRED',{'node_id':node.node_id,'error':str(e)})
            return self._drive(c,s)
