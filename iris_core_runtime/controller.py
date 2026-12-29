from __future__ import annotations
from dataclasses import dataclass,field
from pathlib import Path
from typing import Any
from .errors import RuntimeGuardError, RouteAttemptsExceeded
from .evidence import EvidenceLedger
from .dispatch_result import retain_dispatch_output, recover_dispatch_result
from .routes import RUNNERS,RouteResult,RouteSpec,RoutePreparationError
from .security import exclusive_lock,jailed_path

@dataclass(frozen=True)
class RuntimeConfig:
    two_tier_mode: bool
    primary_route: str
    secondary_route: str|None
    max_attempts_on_route: int
    routes: dict[str,RouteSpec]=field(default_factory=dict)

class RuntimeController:
    """Fail-closed two-tier dispatcher. Secondary route is only used after primary failure."""
    def __init__(self,workspace: Path,config: RuntimeConfig):
        self.workspace=workspace.resolve(); self.workspace.mkdir(parents=True,exist_ok=True); self.config=config
        self.ledger=EvidenceLedger(self.workspace); self.lock=jailed_path(self.workspace,'.controller.lock')
        self._validate_config()
    def _validate_config(self):
        if self.config.two_tier_mode is not True: raise RuntimeGuardError('TWO_TIER_MODE_MUST_BE_EXPLICITLY_ENABLED')
        if not isinstance(self.config.max_attempts_on_route,int) or isinstance(self.config.max_attempts_on_route,bool) or self.config.max_attempts_on_route<1: raise RuntimeGuardError('MAX_ATTEMPTS_ON_ROUTE_MUST_BE_POSITIVE')
        if not self.config.primary_route or self.config.primary_route not in self.config.routes: raise RuntimeGuardError('PRIMARY_ROUTE_NOT_CONFIGURED')
        if not self.config.secondary_route or self.config.secondary_route not in self.config.routes: raise RuntimeGuardError('SECONDARY_ROUTE_REQUIRED_IN_TWO_TIER_MODE')
        for route_id,spec in self.config.routes.items():
            if route_id!=spec.route_id or spec.kind not in RUNNERS: raise RuntimeGuardError(f'INVALID_ROUTE_SPEC:{route_id}')
    def _run_route(self,route_id,payload):
        spec=self.config.routes[route_id]; runner=RUNNERS[spec.kind]; results=[]
        for attempt in range(1,self.config.max_attempts_on_route+1):
            try: result=runner.run(spec,payload,self.workspace)
            except RoutePreparationError as exc:
                result=RouteResult(route_id,False,error=f'ROUTE_EXCEPTION:{type(exc).__name__}:{exc}',
                                   effect_observation='NOT_INVOKED')
            except Exception as exc:
                result=RouteResult(route_id,False,error=f'ROUTE_EXCEPTION:{type(exc).__name__}:{exc}')
            results.append(result)
            if result.ok: return result,results
            if result.effect_observation == 'HTTP_ACKNOWLEDGED_OUTPUT_UNAVAILABLE':
                exc=RouteAttemptsExceeded('HTTP_ACKNOWLEDGED_OUTPUT_UNAVAILABLE')
                exc.results=results
                exc.stop_failover=True
                raise exc
        exc=RouteAttemptsExceeded(f'MAX_ATTEMPTS_EXHAUSTED:{route_id}:{self.config.max_attempts_on_route}'); exc.results=results; raise exc
    def dispatch(self,evidence_id: str,payload: dict[str,Any])->dict[str,Any]:
        if not isinstance(evidence_id,str) or not evidence_id.strip(): raise RuntimeGuardError('EVIDENCE_ID_REQUIRED')
        if not isinstance(payload,dict): raise RuntimeGuardError('PAYLOAD_MUST_BE_OBJECT')
        with exclusive_lock(self.lock):
            self.ledger.append('DISPATCH_STARTED',{'evidence_id':evidence_id,'primary_route':self.config.primary_route,'secondary_route':self.config.secondary_route})
            route_results=[]; selected=None; acknowledged_output_missing=False
            for route_id in (self.config.primary_route,self.config.secondary_route):
                try:
                    result,attempts=self._run_route(route_id,payload); route_results.extend(attempts)
                    if result.ok: selected=result; break
                except RouteAttemptsExceeded as exc:
                    attempts=getattr(exc,'results',None) or [RouteResult(route_id,False,error=str(exc))]
                    route_results.extend(attempts)
                    if getattr(exc,'stop_failover',False):
                        acknowledged_output_missing=True
                        break
            success = selected is not None
            final = {
                'evidence_id': evidence_id,
                'success': success,
                'status': 'succeeded' if success else 'recovery_pending',
                'selected_route': selected.route_id if selected else None,
                'attempts': [
                    {'route_id': r.route_id, 'ok': r.ok, 'error': r.error, 'returncode': r.returncode,
                     'effect_observation': r.effect_observation, 'response_capture': r.response_capture}
                    for r in route_results
                ],
            }
            # This records uncertainty even when a different route later returned.
            # It is not an invented idempotency grant or a new retry policy.
            final['prior_effect_unresolved'] = any(
                not r.ok and r.effect_observation != 'NOT_INVOKED' for r in route_results
            )
            if success:
                # Route operation succeeded independently from retaining its returned value.
                final['output_retention'] = retain_dispatch_output(
                    self.workspace, self.ledger, evidence_id, selected.output,
                )
            if not success:
                recovery = {
                    'status': 'recovery_pending',
                    'cause': ('ROUTE_ACKNOWLEDGED_OUTPUT_UNAVAILABLE' if acknowledged_output_missing
                              else 'ALL_CONFIGURED_ROUTES_EXHAUSTED'),
                    'automatic_retry': False,
                    'retry_safety': 'UNKNOWN',
                    'next_action': ('Recover the acknowledged response from the existing target before retrying.'
                                    if acknowledged_output_missing else
                                    'Inspect route failures and reconcile possible side effects before retrying.'),
                }
                final['recovery'] = recovery
                self.ledger.append(
                    'DISPATCH_RECOVERY_REQUIRED',
                    {
                        'evidence_id': evidence_id + ':recovery',
                        'correlation_id': evidence_id,
                        'recovery': recovery,
                        'attempts': final['attempts'],
                    },
                )
            self.ledger.append(
                'DISPATCH_FINISHED',
                {**final, 'evidence_id': evidence_id + ':result', 'correlation_id': evidence_id},
            )
            return final

    def recover_result(self, evidence_id: str) -> dict[str, Any]:
        """Private source-side readback, not a dispatch or new API endpoint."""
        return recover_dispatch_result(self.workspace, self.ledger, evidence_id)
