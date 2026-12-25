#!/usr/bin/env python3
"""Native/CLI adapter for the registered IRIS event runner (no model API or second logbook).
Use real Registry and Job JSON files; no caller-provided executables.
"""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from iris_core_runtime.errors import RuntimeGuardError
from iris_core_runtime.event_runtime.registry import definition
from iris_core_runtime.event_runtime.contracts import identity
from iris_core_runtime.event_runtime.runner import Runner


def read_object(path):
    value=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(value,dict):raise RuntimeGuardError('EVENT_CLI_JSON_OBJECT_REQUIRED')
    return value


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--describe-workflow');parser.add_argument('--registry');parser.add_argument('--job');parser.add_argument('--state-dir');parser.add_argument('--host-receipt');parser.add_argument('--recover-checkpoint')
    args=parser.parse_args(argv)
    try:
        if args.describe_workflow:
            if any((args.registry,args.job,args.state_dir,args.host_receipt,args.recover_checkpoint)):raise RuntimeGuardError('EVENT_CLI_DESCRIBE_EXCLUSIVE')
            result=definition(args.describe_workflow)
        else:
            if not all((args.registry,args.job,args.state_dir)) or (args.host_receipt and args.recover_checkpoint):raise RuntimeGuardError('EVENT_CLI_INPUT_REQUIRED')
            job=read_object(args.job); required={'job_id','scope_id','workflow_id','command'}
            if not required<=set(job) or not set(job)<=required|{'payload_id'}:raise RuntimeGuardError('EVENT_CLI_JOB_SCHEMA_INVALID')
            if read_object(args.registry)!=definition(job['workflow_id']):raise RuntimeGuardError('EVENT_CLI_REGISTRY_IDENTITY_MISMATCH')
            job_id=identity(job['job_id'],'job_id');scope_id=identity(job['scope_id'],'scope_id');directory=Path(args.state_dir).resolve()
            if directory.name!=job_id or directory.parent.name!='event-jobs' or directory.parent.parent.name!=scope_id:raise RuntimeGuardError('EVENT_CLI_STATE_DIRECTORY_MISMATCH')
            runner=Runner(directory.parent.parent,scope_id,job_id)
            if runner.book.directory!=directory:raise RuntimeGuardError('EVENT_CLI_STATE_DIRECTORY_MISMATCH')
            if args.host_receipt or args.recover_checkpoint:runner.status()  # must already exist
            result=runner.start(job['workflow_id'],job['command'],job.get('payload_id'))
            if args.host_receipt:result=runner.receipt(read_object(args.host_receipt))
            if args.recover_checkpoint:result=runner.recover(args.recover_checkpoint)
        print(json.dumps(result,ensure_ascii=False));return 0
    except (RuntimeGuardError,OSError,ValueError,KeyError) as exc:
        print(json.dumps({'status':'RECOVERY_REQUIRED','error':str(exc) if isinstance(exc,RuntimeGuardError) else type(exc).__name__},ensure_ascii=False));return 1

if __name__=='__main__':raise SystemExit(main())
