"""One SQLite event logbook per job, transactional state-transition and event chain."""
import json
import sqlite3
from contextlib import contextmanager, closing
from pathlib import Path
from ..security import jailed_path
from ..errors import RuntimeGuardError
from .contracts import identity, encode, sha

class Logbook:
    def __init__(self, scope_root:Path, job_id:str):
        self.job_id=identity(job_id,'job_id')
        self.directory=jailed_path(scope_root, 'event-jobs/'+self.job_id)
        self.path=jailed_path(self.directory,'LOGBOOK.sqlite3')
    @contextmanager
    def transaction(self, create=False):
        if not create and not self.path.is_file():
            raise RuntimeGuardError('EVENT_JOB_NOT_FOUND')
        self.directory.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=10)) as c, c:
            c.row_factory=sqlite3.Row
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('BEGIN IMMEDIATE')
            c.execute('CREATE TABLE IF NOT EXISTS job (id TEXT PRIMARY KEY, value TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL, body TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS receipts (request_id TEXT PRIMARY KEY, body TEXT NOT NULL)')
            yield c
    def get(self,c):
        row=c.execute('SELECT value FROM job WHERE id=?',(self.job_id,)).fetchone()
        return json.loads(row['value']) if row else None
    def save(self,c,state):
        c.execute('INSERT INTO job VALUES (?,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value',(self.job_id,encode(state)))
    def append(self,c,event_id,body):
        prior=c.execute('SELECT hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
        prev=prior['hash'] if prior else '0'*64
        digest=sha({'prev_hash':prev,'event_id':event_id,'body':body})
        c.execute('INSERT INTO events(event_id,body,prev_hash,hash) VALUES (?,?,?,?)',(event_id,encode(body),prev,digest))
        return digest
    def verify(self,c):
        prev='0'*64; n=0; receipt_refs={}
        for row in c.execute('SELECT * FROM events ORDER BY seq'):
            body=json.loads(row['body'])
            if row['prev_hash']!=prev or row['hash']!=sha({'prev_hash':prev,'event_id':row['event_id'],'body':body}):
                raise RuntimeGuardError('EVENT_LOGBOOK_CHAIN_INVALID')
            if body.get('type')=='HOST_RECEIPT_ACCEPTED':
                detail=body['detail']; receipt_refs[detail['request_id']]=detail
            prev=row['hash']; n+=1
        for row in c.execute('SELECT request_id,body FROM receipts'):
            receipt=json.loads(row['body']); detail=receipt_refs.pop(row['request_id'],None)
            if not detail or receipt.get('request_id')!=row['request_id'] or receipt.get('output_sha256')!=detail['output_sha256'] or sha(receipt.get('output'))!=detail['output_sha256'] or detail.get('receipt_sha256')!=sha(receipt):
                raise RuntimeGuardError('EVENT_LOGBOOK_RECEIPT_INVALID')
        if receipt_refs: raise RuntimeGuardError('EVENT_LOGBOOK_RECEIPT_MISSING')
        return {'valid':True,'entries':n,'head':prev}
