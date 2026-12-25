"""Isolated real PostgreSQL single-user snapshot persistence test, not psycopg live transport.
Usage: python tests/verify_event_logbook_sql.py /path/to/postgres/bin
"""
import re
import sys
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from test_event_durable import Transport, runner, receipt

def main(binary_dir):
    binary_dir=Path(binary_dir)
    ddl=(Path(__file__).resolve().parents[1]/'docs/sql/event-logbook-postgres-candidate.sql').read_text()
    ddl=' '.join(line for line in ddl.splitlines() if not line.lstrip().startswith('--'))
    with TemporaryDirectory(prefix='iris-db-continuity-') as tmp:
        root=Path(tmp); data=root/'data'
        subprocess.run([str(binary_dir/'initdb'),'-D',str(data),'--username=iris_fixture','--auth=trust','--no-locale','--encoding=UTF8'],check=True,capture_output=True,text=True)
        t=Transport()
        a=runner(root/'first',t); pending=a.start('report-artifact.v1','Create report','same-payload')
        b=runner(root/'second',t); final=b.receipt(receipt(pending)); _,raw=b.read_artifact()
        snapshot,digest,revision=t.rows[('default','same')]
        def sql(lines):
            r=subprocess.run([str(binary_dir/'postgres'),'--single','-D',str(data),'postgres'],input='\n'.join(lines)+'\n',capture_output=True,text=True,check=True)
            result=r.stdout+r.stderr
            assert 'ERROR:' not in result and 'FATAL:' not in result,result[-3000:]
            return result
        sql(['CREATE ROLE anon; CREATE ROLE authenticated; CREATE ROLE service_role;',ddl,
             "INSERT INTO iris_runtime_private.event_logbooks(scope_id,job_id,snapshot,snapshot_sha256,revision) VALUES ('default','same',decode('"+snapshot.hex()+"','hex'),'"+digest+"',"+str(revision)+");"])
        # Completely separate PostgreSQL process and fresh job instance; not reused staging directory.
        result=sql(["SELECT encode(snapshot,'hex') AS snapshot_hex,snapshot_sha256,revision FROM iris_runtime_private.event_logbooks WHERE scope_id='default' AND job_id='same';",
                    "SELECT count(*)=0 AS scope_isolated FROM iris_runtime_private.event_logbooks WHERE scope_id='other';",
                    "SELECT NOT has_schema_privilege('anon','iris_runtime_private','USAGE') AND NOT has_table_privilege('authenticated','iris_runtime_private.event_logbooks','SELECT') AND NOT has_table_privilege('service_role','iris_runtime_private.event_logbooks','SELECT') AS clients_denied;",
                    "SELECT relrowsecurity AS rls_enabled FROM pg_class WHERE oid='iris_runtime_private.event_logbooks'::regclass;"])
        match=re.search(r'snapshot_hex = "([0-9a-f]+)"',result)
        assert match is not None,result[:3000]
        reloaded=bytes.fromhex(match.group(1))
        assert reloaded==snapshot and sha256(reloaded).hexdigest()==digest
        assert f'snapshot_sha256 = "{digest}"' in result and f'revision = "{revision}"' in result
        for key in ('scope_isolated','clients_denied','rls_enabled'):
            assert f'{key} = "t"' in result
            print(key+': PASS')
        other=Transport();other.rows[('default','same')]=(reloaded,digest,revision)
        fresh=runner(root/'fresh',other); actual,original_bytes=fresh.read_artifact()
        assert actual==final and original_bytes==raw and actual['payload_id']=='same-payload'
        assert sha256(original_bytes).hexdigest()==actual['result']['manifest']['version_sha256']
        assert not (root/'first').exists() and not (root/'second').exists() and not (root/'fresh').exists()
        print('snapshot_bytes_exact: PASS')
        print('fresh_job_and_payload: PASS')
        print('fresh_artifact_sha_and_bytes: PASS')
        print('no_reused_local_directory: PASS')
        print('7/7 isolated PostgreSQL snapshot assertions PASS (SQL + fixture transport; no live psycopg transport)')

if __name__=='__main__':main(sys.argv[1])
