from __future__ import annotations
import importlib, json, subprocess, urllib.request, urllib.error
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from .errors import RuntimeGuardError

@dataclass(frozen=True)
class RouteSpec:
    route_id: str
    kind: str
    config: dict[str,Any]=field(default_factory=dict)

@dataclass
class RouteResult:
    route_id: str
    ok: bool
    output: Any=None
    error: str|None=None
    returncode: int|None=None
    effect_observation: str="UNCLASSIFIED"
    response_capture: str|None=None

class RoutePreparationError(RuntimeGuardError):
    """Known local preparation failure before the configured operation."""

class RouteRunner:
    def run(self, spec: RouteSpec, payload: dict[str,Any], workspace: Path) -> RouteResult:
        raise NotImplementedError

class CommandRouteRunner(RouteRunner):
    """Runs an explicitly configured executable; never invokes a shell."""
    def run(self,spec,payload,workspace):
        argv=spec.config.get('argv')
        if not isinstance(argv,list) or not argv or not all(isinstance(x,str) for x in argv):
            raise RoutePreparationError('COMMAND_ROUTE_ARGV_REQUIRED')
        try:
            timeout=int(spec.config.get('timeout_seconds',20))
            input_text=json.dumps(payload)
        except (TypeError,ValueError,OverflowError) as exc:
            raise RoutePreparationError(f'COMMAND_ROUTE_PREPARATION:{type(exc).__name__}') from exc
        if not 1<=timeout<=90: raise RoutePreparationError('COMMAND_ROUTE_TIMEOUT_OUT_OF_RANGE')
        try:
            proc=subprocess.run(argv,input=input_text,text=True,capture_output=True,timeout=timeout,cwd=str(workspace),check=False)
            observed="PROCESS_EXIT_ZERO" if proc.returncode==0 else "PROCESS_EXIT_NONZERO_EFFECT_UNKNOWN"
            return RouteResult(spec.route_id,proc.returncode==0,proc.stdout,proc.stderr[-2000:] or None,proc.returncode,
                               effect_observation=observed)
        except subprocess.TimeoutExpired:
            return RouteResult(spec.route_id,False,error='ROUTE_TIMEOUT',returncode=124,
                               effect_observation="PROCESS_TIMEOUT_EFFECT_UNKNOWN")
        except Exception as exc:
            return RouteResult(spec.route_id,False,error=f'ROUTE_EXCEPTION:{type(exc).__name__}:{exc}',
                               effect_observation="PROCESS_OUTCOME_UNKNOWN")

class HttpJsonRouteRunner(RouteRunner):
    """POSTs JSON to a configured HTTPS endpoint; preserve observed response boundary."""
    def run(self,spec,payload,workspace):
        url=spec.config.get('url','')
        if not isinstance(url,str) or not url.startswith('https://'):
            raise RoutePreparationError('HTTP_ROUTE_REQUIRES_HTTPS')
        try:
            req=urllib.request.Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
            timeout=min(int(spec.config.get('timeout_seconds',15)),60)
        except (TypeError,ValueError,OverflowError) as exc:
            raise RoutePreparationError(f'HTTP_ROUTE_PREPARATION:{type(exc).__name__}') from exc
        status=None
        try:
            with urllib.request.urlopen(req,timeout=timeout) as response:
                status=response.status
                raw=response.read(1_000_000)
                body=raw.decode('utf-8')
                ok=200<=status<300
                observation=("HTTP_ACCEPTED_RESPONSE" if status==202 else "HTTP_SUCCESS_RESPONSE") if ok else "HTTP_ERROR_RESPONSE_EFFECT_UNKNOWN"
                capture="AT_CAPTURE_LIMIT" if len(raw)==1_000_000 else "RETURNED_BYTES"
                return RouteResult(spec.route_id,ok,body,None,status,effect_observation=observation,response_capture=capture)
        except Exception as exc:
            # Once a success-class status was observed, a read or decoding error is
            # not evidence of a failed operation. Do not submit that same work again.
            if type(status) is int and 200<=status<300:
                observation="HTTP_ACKNOWLEDGED_OUTPUT_UNAVAILABLE"
            elif isinstance(exc,urllib.error.HTTPError):
                status=exc.code
                observation="HTTP_ERROR_RESPONSE_EFFECT_UNKNOWN"
            else:
                observation="HTTP_OUTCOME_UNKNOWN"
            return RouteResult(spec.route_id,False,error=f'HTTP_ROUTE_ERROR:{type(exc).__name__}:{exc}',
                               returncode=status,effect_observation=observation,response_capture="UNAVAILABLE")

class PythonCallableRouteRunner(RouteRunner):
    """Invokes an installed module:function entry point from explicit configuration."""
    def run(self,spec,payload,workspace):
        target=spec.config.get('callable','')
        if not isinstance(target,str) or ':' not in target:
            raise RoutePreparationError('PYTHON_ROUTE_CALLABLE_REQUIRED')
        module_name,function_name=target.split(':',1)
        if not module_name.isidentifier() or not function_name.isidentifier():
            raise RoutePreparationError('PYTHON_ROUTE_CALLABLE_INVALID')
        # Imports themselves may have effects: only configuration syntax above was
        # known pre-invocation. Never label an import or callable error "no effect".
        try:
            function: Callable= getattr(importlib.import_module(module_name),function_name)
            result=function(payload,workspace)
            return RouteResult(spec.route_id,True,result,effect_observation="CALLABLE_RETURNED")
        except Exception as exc:
            return RouteResult(spec.route_id,False,error=f'ROUTE_EXCEPTION:{type(exc).__name__}:{exc}',
                               effect_observation="CALLABLE_OUTCOME_UNKNOWN")

RUNNERS: dict[str,RouteRunner]={'command':CommandRouteRunner(),'http_json':HttpJsonRouteRunner(),'python_callable':PythonCallableRouteRunner()}
