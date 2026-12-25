"""Opt-in transactional durable job snapshot in the existing PostgreSQL database.

SQLite is only an in-memory execution format. The PostgreSQL row is the
authoritative logbook including immutable report bytes; no local fallback.
"""
from contextlib import contextmanager, closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import re
import sqlite3

from .contracts import identity
from .logbook import Logbook
from ..errors import RuntimeGuardError

MAX_SNAPSHOT=8*1024*1024
ARTIFACT_NAME=re.compile(r'report-([0-9a-f]{64})\.html\Z')
TABLE='iris_runtime_private.event_logbooks'

def backend():
    value=os.getenv('IRIS_EVENT_LOGBOOK_BACKEND','sqlite').strip().lower()
    if value not in ('sqlite','postgres'):
        raise RuntimeGuardError('EVENT_LOGBOOK_BACKEND_INVALID')
    return value

def make_logbook(scope_root,scope_id,job_id):
    if backend()=='postgres':
        return PostgresLogbook(scope_root,scope_id,job_id,os.getenv('DATABASE_URL',''))
    return Logbook(scope_root,job_id)

class PostgresLogbook(Logbook):
    def __init__(self,scope_root,scope_id,job_id,database_url,connect_fn=None):
        super().__init__(scope_root,job_id)
        self.scope_id=identity(scope_id,'scope_id')
        self.reference=f'postgres:{TABLE}/{self.scope_id}/{self.job_id}'
        self.database_url=database_url.strip()
        if not self.database_url:
            raise RuntimeGuardError('EVENT_POSTGRES_DATABASE_REQUIRED')
        self.connect_fn=connect_fn

    def _connect(self):
        if self.connect_fn:return self.connect_fn(self.database_url)
        import psycopg
        # Preserve explicitly configured TLS settings; use verified TLS by default.
        from psycopg.conninfo import conninfo_to_dict
        config=conninfo_to_dict(self.database_url)
        if config.get('sslmode','verify-full') not in ('verify-full','verify-ca','require'):
            raise RuntimeGuardError('EVENT_POSTGRES_TLS_REQUIRED')
        return psycopg.connect(self.database_url,sslmode=config.get('sslmode','verify-full'),connect_timeout=5)

    @staticmethod
    def _initialize(c):
        c.executescript('''
          CREATE TABLE IF NOT EXISTS job (id TEXT PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL, body TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS receipts (request_id TEXT PRIMARY KEY, body TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS artifacts (name TEXT PRIMARY KEY, content BLOB NOT NULL);
        ''')

    @contextmanager
    def transaction(self,create=False):
        import psycopg
        original=self.directory
        try:
            with self._connect() as db, closing(sqlite3.connect(':memory:')) as c, TemporaryDirectory(prefix='iris-stage-') as directory:
                # Lock absent as well as existing rows, so two first-intake requests cannot race.
                db.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(self.scope_id+':'+self.job_id,))
                row=db.execute(f'SELECT snapshot,snapshot_sha256,revision FROM {TABLE} WHERE scope_id=%s AND job_id=%s FOR UPDATE',(self.scope_id,self.job_id)).fetchone()
                c.row_factory=sqlite3.Row
                if row is None:
                    if self.path.exists():raise RuntimeGuardError('EVENT_EXISTING_SQLITE_MIGRATION_REQUIRED')
                    if not create:raise RuntimeGuardError('EVENT_JOB_NOT_FOUND')
                    self._initialize(c)
                else:
                    snapshot=bytes(row[0])
                    if not snapshot or len(snapshot)>MAX_SNAPSHOT or sha256(snapshot).hexdigest()!=row[1]:
                        raise RuntimeGuardError('EVENT_DURABLE_SNAPSHOT_HASH_MISMATCH')
                    c.deserialize(snapshot)
                    if c.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                        raise RuntimeGuardError('EVENT_DURABLE_SNAPSHOT_INVALID')
                    # Verify the stored job identity before restoring a file.
                    state=self.get(c)
                    if not state or state.get('scope_id')!=self.scope_id or state.get('job_id')!=self.job_id:
                        raise RuntimeGuardError('EVENT_DURABLE_JOB_IDENTITY_MISMATCH')
                    self.verify(c)
                self.directory=Path(directory)
                for record in c.execute('SELECT name,content FROM artifacts'):
                    name,content=record['name'],bytes(record['content'])
                    self._validate_artifact(name,content)
                    with (self.directory/name).open('xb') as stream:stream.write(content)
                prior_changes=c.total_changes
                with c:
                    yield c
                    previous={r['name']:bytes(r['content']) for r in c.execute('SELECT name,content FROM artifacts')}
                    seen=set()
                    for item in self.directory.iterdir():
                        if item.is_symlink() or not item.is_file() or item.stat().st_size>100000:
                            raise RuntimeGuardError('EVENT_DURABLE_ARTIFACT_INVALID')
                        content=item.read_bytes()
                        self._validate_artifact(item.name,content)
                        seen.add(item.name)
                        if item.name in previous:
                            if previous[item.name]!=content:raise RuntimeGuardError('EVENT_DURABLE_ARTIFACT_CHANGED')
                        else:c.execute('INSERT INTO artifacts VALUES (?,?)',(item.name,content))
                    if set(previous)-seen:raise RuntimeGuardError('EVENT_DURABLE_ARTIFACT_MISSING')
                    if row is None or c.total_changes!=prior_changes:
                        state=self.get(c)
                        if not state:raise RuntimeGuardError('EVENT_DURABLE_JOB_STATE_MISSING')
                        self.verify(c)
                if row is None or c.total_changes!=prior_changes:
                    snapshot=c.serialize()
                    if len(snapshot)>MAX_SNAPSHOT:raise RuntimeGuardError('EVENT_DURABLE_SNAPSHOT_TOO_LARGE')
                    digest=sha256(snapshot).hexdigest()
                    if row is None:
                        db.execute(f'INSERT INTO {TABLE}(scope_id,job_id,snapshot,snapshot_sha256,revision) VALUES (%s,%s,%s,%s,1)',(self.scope_id,self.job_id,snapshot,digest))
                    else:
                        updated=db.execute(f'UPDATE {TABLE} SET snapshot=%s,snapshot_sha256=%s,revision=revision+1 WHERE scope_id=%s AND job_id=%s AND revision=%s',(snapshot,digest,self.scope_id,self.job_id,row[2]))
                        if updated.rowcount!=1:raise RuntimeGuardError('EVENT_DURABLE_VERSION_CONFLICT')
                    readback=db.execute(f'SELECT snapshot,snapshot_sha256,revision FROM {TABLE} WHERE scope_id=%s AND job_id=%s',(self.scope_id,self.job_id)).fetchone()
                    if not readback or bytes(readback[0])!=snapshot or readback[1]!=digest or readback[2]!=(1 if row is None else row[2]+1):
                        raise RuntimeGuardError('EVENT_DURABLE_WRITE_READBACK_MISMATCH')
        except (psycopg.Error, sqlite3.Error, OSError, ValueError) as exc:
            raise RuntimeGuardError('EVENT_DURABLE_STORE_UNAVAILABLE:'+type(exc).__name__) from None
        finally:
            self.directory=original

    @staticmethod
    def _validate_artifact(name,content):
        match=ARTIFACT_NAME.fullmatch(name)
        if not match or len(content)>100000 or sha256(content).hexdigest()!=match.group(1):
            raise RuntimeGuardError('EVENT_DURABLE_ARTIFACT_HASH_MISMATCH')
