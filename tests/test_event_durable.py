"""Durable-store transport fixture; no production connection."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import pytest
import psycopg
from iris_core_runtime.event_runtime.postgres_logbook import PostgresLogbook,make_logbook
from iris_core_runtime.event_runtime.runner import Runner
from iris_core_runtime.event_runtime.contracts import sha
from iris_core_runtime.errors import RuntimeGuardError

class Cursor:
    def __init__(self,row=None,rowcount=0):self.row=row;self.rowcount=rowcount
    def fetchone(self):return self.row

class Transport:
    """Transactional dictionary fixture; simulates row version/rollback, not network PostgreSQL."""
    def __init__(self):self.rows={};self.corrupt_readback=False;self.unavailable=False
    def connect(self,_):
        if self.unavailable:raise psycopg.OperationalError('fixture secret')
        owner=self
        class Conn:
            def __enter__(self):self.rows=deepcopy(owner.rows);self.wrote=False;return self
            def __exit__(self,typ,*args):
                if typ is None:owner.rows=self.rows
            def execute(self,sql,args):
                if sql.startswith('SELECT pg_advisory'):return Cursor()
                if sql.startswith('SELECT snapshot'):
                    row=self.rows.get(tuple(args))
                    if self.wrote and owner.corrupt_readback:return Cursor((b'wrong','0'*64,1))
                    return Cursor(row)
                if sql.startswith('INSERT'):
                    scope,job,blob,digest=args; assert (scope,job) not in self.rows
                    self.rows[(scope,job)]=(blob,digest,1);self.wrote=True;return Cursor(rowcount=1)
                if sql.startswith('UPDATE'):
                    blob,digest,scope,job,rev=args
                    if self.rows[(scope,job)][2]!=rev:return Cursor()
                    self.rows[(scope,job)]=(blob,digest,rev+1);self.wrote=True;return Cursor(rowcount=1)
                raise AssertionError(sql)
        return Conn()

def receipt(step):
    result={'answer':'Exact Thai text สวัสดี <script>','evidence_refs':['fixture']}
    keys=('request_id','scope_id','job_id','payload_id','node_id','node_version','input_sha256')
    return {k:step['host_request'][k] for k in keys}|{'output':result,'output_sha256':sha(result),'outcome':'ok'}

def runner(root,transport,scope='default',job='same'):
    book=PostgresLogbook(root,scope,job,'postgresql://fixture',transport.connect)
    return Runner(root,scope,job,book=book)

def test_fresh_instances_preserve_job_and_report_bytes(tmp_path):
    t=Transport(); first=runner(tmp_path/'first',t)
    waiting=first.start('report-artifact.v1','Create report','same-payload')
    assert not (tmp_path/'first').exists()
    resumed=runner(tmp_path/'fresh-second',t)
    assert resumed.status()==waiting
    final=resumed.receipt(receipt(waiting))
    assert final['status']=='COMPLETE' and final['payload_id']=='same-payload'
    assert final['result']['manifest']['shared_logbook_ref']=='postgres:iris_runtime_private.event_logbooks/default/same'
    fresh=runner(tmp_path/'fresh-third',t)
    actual,raw=fresh.read_artifact()
    assert actual==final and fresh.receipt(receipt(waiting))==final
    assert sha256(raw).hexdigest()==final['result']['manifest']['version_sha256']
    assert b'&lt;script&gt;' in raw and 'สวัสดี' in raw.decode()
    assert not list(tmp_path.iterdir())
    assert t.rows[('default','same')][2]==2
    with pytest.raises(RuntimeGuardError,match='NOT_FOUND'):
        runner(tmp_path/'fresh-other',t,scope='other').status()

def test_snapshot_hash_and_readback_corruption_fail_closed(tmp_path):
    t=Transport(); r=runner(tmp_path/'first',t)
    t.corrupt_readback=True
    with pytest.raises(RuntimeGuardError,match='WRITE_READBACK_MISMATCH'):
        r.start('command-analysis.v1','task')
    assert not t.rows
    t.corrupt_readback=False
    r.start('command-analysis.v1','task')
    blob,digest,rev=t.rows[('default','same')]
    t.rows[('default','same')]=(blob+b'bad',digest,rev)
    with pytest.raises(RuntimeGuardError,match='SNAPSHOT_HASH_MISMATCH'):
        runner(tmp_path/'fresh',t).status()
    assert not list(tmp_path.iterdir())

def test_missing_backend_no_sqlite_fallback(tmp_path,monkeypatch):
    monkeypatch.setenv('IRIS_EVENT_LOGBOOK_BACKEND','postgres');monkeypatch.delenv('DATABASE_URL',raising=False)
    with pytest.raises(RuntimeGuardError,match='DATABASE_REQUIRED'):make_logbook(tmp_path,'default','same')
    t=Transport();t.unavailable=True
    with pytest.raises(RuntimeGuardError,match='STORE_UNAVAILABLE') as err:
        runner(tmp_path/'fresh',t).start('command-analysis.v1','task')
    assert 'fixture secret' not in str(err.value) and not list(tmp_path.iterdir())

def test_existing_local_job_not_silently_recreated_in_durable_store(tmp_path):
    original=Runner(tmp_path,'default','same')
    original.start('command-analysis.v1','task','original')
    t=Transport()
    with pytest.raises(RuntimeGuardError,match='SQLITE_MIGRATION_REQUIRED'):
        runner(tmp_path,t).start('command-analysis.v1','task','original')
    assert not t.rows and original.status()['payload_id']=='original'
