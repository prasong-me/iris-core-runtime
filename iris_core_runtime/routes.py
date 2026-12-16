from __future__ import annotations
import importlib, json, subprocess, urllib.request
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

class RouteRunner:
    def run(self, spec: RouteSpec, payload: dict[str,Any], workspace: Path) -> RouteResult:
        raise NotImplementedError

class CommandRouteRunner(RouteRunner):
    """Runs an explicitly configured executable; never invokes a shell."""
    def run(self,spec,payload,workspace):
        argv=spec.config.get('argv')
        if not isinstance(argv,list) or not argv or not all(isinstance(x,str) for x in argv): raise RuntimeGuardError('COMMAND_ROUTE_ARGV_REQUIRED')
        timeout=int(spec.config.get('timeout_seconds',20))
        if not 1<=timeout<=90: raise RuntimeGuardError('COMMAND_ROUTE_TIMEOUT_OUT_OF_RANGE')
        try:
            proc=subprocess.run(argv,input=json.dumps(payload),text=True,capture_output=True,timeout=timeout,cwd=str(workspace),check=False)
            return RouteResult(spec.route_id,proc.returncode==0,proc.stdout,proc.stderr[-2000:] or None,proc.returncode)
        except subprocess.TimeoutExpired: return RouteResult(spec.route_id,False,error='ROUTE_TIMEOUT',returncode=124)

class HttpJsonRouteRunner(RouteRunner):
    """POSTs JSON to a configured HTTPS endpoint; HTTP errors fail closed."""
    def run(self,spec,payload,workspace):
        url=spec.config.get('url','')
        if not isinstance(url,str) or not url.startswith('https://'): raise RuntimeGuardError('HTTP_ROUTE_REQUIRES_HTTPS')
        req=urllib.request.Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'},method='POST')
        try:
            with urllib.request.urlopen(req,timeout=min(int(spec.config.get('timeout_seconds',15)),60)) as response:
                body=response.read(1_000_000).decode('utf-8'); return RouteResult(spec.route_id,200<=response.status<300,body,None,response.status)
        except Exception as exc: return RouteResult(spec.route_id,False,error=f'HTTP_ROUTE_ERROR:{type(exc).__name__}:{exc}')

class PythonCallableRouteRunner(RouteRunner):
    """Invokes an installed module:function entry point from explicit configuration."""
    def run(self,spec,payload,workspace):
        target=spec.config.get('callable','')
        if not isinstance(target,str) or ':' not in target: raise RuntimeGuardError('PYTHON_ROUTE_CALLABLE_REQUIRED')
        module_name,function_name=target.split(':',1)
        if not module_name.isidentifier() or not function_name.isidentifier(): raise RuntimeGuardError('PYTHON_ROUTE_CALLABLE_INVALID')
        function: Callable= getattr(importlib.import_module(module_name),function_name)
        result=function(payload,workspace)
        return RouteResult(spec.route_id,True,result)

RUNNERS: dict[str,RouteRunner]={'command':CommandRouteRunner(),'http_json':HttpJsonRouteRunner(),'python_callable':PythonCallableRouteRunner()}
