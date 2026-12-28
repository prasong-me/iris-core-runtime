import fs from 'node:fs';
import assert from 'node:assert/strict';
import {stripTypeScriptTypes} from 'node:module';
const src=fs.readFileSync(new URL('../supabase/functions/iris-runtime-gateway/index.ts',import.meta.url),'utf8');
const fragment=src.slice(src.indexOf('const ACTIONS_ISSUER'),src.indexOf('Deno.serve'));
const {actionsClaimsAllowed,actionsRouteAllowed,actionsCheckpointAllowed,authenticateActions,ACTIONS_AUDIENCE,ACTIONS_WORKFLOW} =
  new Function('createRemoteJWKSet','jwtVerify',stripTypeScriptTypes(fragment)+'\nreturn {actionsClaimsAllowed,actionsRouteAllowed,actionsCheckpointAllowed,authenticateActions,ACTIONS_AUDIENCE,ACTIONS_WORKFLOW};')(
    ()=>({}),async(token,_keys,options)=>{
      assert.equal(options.issuer,'https://token.actions.githubusercontent.com');
      assert.deepEqual(options.algorithms,['RS256']);
      assert.equal(options.audience,'iris-runtime-gateway:github-actions:1492983992');
      if(token!=='valid-test-token')throw Error('invalid signature');
      return {payload:claims};
    });
const claims={aud:ACTIONS_AUDIENCE, repository:'prasong-me/iris-core-runtime',repository_id:'1492983992',
  repository_owner_id:'331343162',actor_id:'331343162',ref:'refs/heads/main',workflow_ref:ACTIONS_WORKFLOW,
  runner_environment:'github-hosted',event_name:'push',run_id:'123',sha:'a'.repeat(40)};
assert(actionsClaimsAllowed(claims));
for(const [claim,value] of Object.entries({aud:'other',repository:'other/repo',repository_id:'0',repository_owner_id:'0',actor_id:'0',
  ref:'refs/heads/untrusted',workflow_ref:'other.yml',runner_environment:'self-hosted',event_name:'pull_request',run_id:'bad',sha:'bad'})){
  assert(!actionsClaimsAllowed({...claims,[claim]:value}),claim);
}
assert.equal(await authenticateActions('forged'),null);
assert(await authenticateActions('valid-test-token'));
assert(actionsRouteAllowed('GET','ledger','github-actions-runtime'));
assert(actionsRouteAllowed('POST','ck-checkpoints','github-actions-runtime'));
for(const [method,resource,scope] of [['POST','ledger','github-actions-runtime'],['POST','summary','github-actions-runtime'],
  ['GET','ledger','default'],['GET','ck-checkpoints','ck-durability-smoke-20261228-001'],['DELETE','ck-checkpoints','github-actions-runtime']]){
  assert(!actionsRouteAllowed(method,resource,scope));
}
const ck={scope_id:'github-actions-runtime',work_id:'gha-123',target:'iris-tool:iris_state',action_result:{tool_name:'iris_state'}};
assert(actionsCheckpointAllowed(ck,'123'));
assert(!actionsCheckpointAllowed(ck,'456'));
assert(!actionsCheckpointAllowed({...ck,scope_id:'default'},'123'));
assert(!actionsCheckpointAllowed({...ck,action_result:{tool_name:'iris_dispatch'}},'123'));
console.log('PASS restricted GitHub OIDC claims, route, scope and checkpoint identity policy (mock signature boundary)');
