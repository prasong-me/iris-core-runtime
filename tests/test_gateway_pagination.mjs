// Existing Gateway handler with a synthetic database owner. No DB access.
import fs from "node:fs";
import assert from "node:assert/strict";
import {stripTypeScriptTypes} from "node:module";
const source=fs.readFileSync(new URL("../supabase/functions/iris-runtime-gateway/index.ts",import.meta.url),"utf8");
const fragment=source.slice(source.indexOf("const GENESIS"));
let handler, transform=x=>x, fail=false, calls=[];
const genesis="0".repeat(64);
const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value))),b=>b.toString(16).padStart(2,"0")).join("");
let snapshots={alpha:[],beta:[]};
for (let i=0;i<10001;i++){
  const scope="alpha", previous=snapshots[scope].at(-1)?.entry_hash??genesis;
  snapshots[scope].push({id:i*2+1,scope_id:scope,ts:"2026-12-28T00:00:00Z",event_type:"fixture",
    prev_hash:previous,entry_hash:await hash("synthetic-"+i),payload:{evidence_id:"synthetic-"+i}});
}
const admin={rpc:async(name,arg)=>{
  if(name==="iris_validate_runtime_token")return {data:arg.p_token==="synthetic-runtime",error:null};
  assert.equal(name,"iris_read_verified_ledger_window","No raw ledger page traversal");
  calls.push(arg);
  if(fail)return {data:null,error:new Error("LEDGER_CHAIN_INVALID_ROW_10")};
  const scope=arg.p_scope_id, limit=arg.p_limit, owner=snapshots[scope]??[];
  const rows=owner.slice(-limit);
  return {data:transform({scope_id:scope,verification:{valid:true,entries:owner.length,head:owner.at(-1)?.entry_hash??genesis},
    entries:rows,returned_count:rows.length,complete:owner.length<=limit}),error:null};
}};
const claims={aud:"iris-runtime-gateway:github-actions:1492983992",repository:"prasong-me/iris-core-runtime",
  repository_id:"1492983992",repository_owner_id:"331343162",actor_id:"331343162",ref:"refs/heads/main",
  workflow_ref:"prasong-me/iris-core-runtime/.github/workflows/autonomous-worker.yml@refs/heads/main",
  runner_environment:"github-hosted",event_name:"push",run_id:"1",sha:"a".repeat(40)};
new Function("admin","Deno","createRemoteJWKSet","jwtVerify",stripTypeScriptTypes(fragment,{mode:"strip"}))(
  admin,{serve(fn){handler=fn}},()=>({}),async()=>({payload:claims}));
const credential={"x-iris-runtime-token":"synthetic-runtime"};
async function call(scope,query="",headers=credential) {
  const response=await handler(new Request("https://synthetic.invalid/iris-runtime-gateway/ledger/"+scope+query,{headers}));
  return {status:response.status,body:await response.json()};
}
assert.equal((await call("alpha","",{})).status,401);
assert.equal((await call("alpha","",{"x-iris-runtime-token":"wrong"})).status,403);
assert.equal((await call("alpha","",{"x-iris-actions-oidc":"synthetic"})).status,403);
assert.equal(calls.length,0);
const r=await call("alpha","?limit=100");
assert.equal(r.status,200);
assert.deepEqual(calls,[{p_scope_id:"alpha",p_limit:100}]);
assert.equal(r.body.verification.entries,10001);
assert.equal(r.body.returned_count,100);
assert.equal(r.body.complete,false);
assert.deepEqual(r.body.entries,snapshots.alpha.slice(-100));
assert.equal(r.body.verification.head,snapshots.alpha.at(-1).entry_hash);
let e=await call("beta");assert.equal(e.status,200);
assert.deepEqual(e.body,{scope_id:"beta",verification:{valid:true,entries:0,head:genesis},entries:[],returned_count:0,complete:true});
assert.equal((await call("alpha","?limit=2.9")).body.returned_count,2);
assert.equal((await call("alpha","?limit=999")).body.returned_count,100);
assert.equal((await call("alpha","?limit=-1")).body.returned_count,1);
assert.equal((await call("alpha","?limit=invalid")).body.returned_count,20);
const mutations=[
  x=>({...x,scope_id:"beta"}),
  x=>({...x,verification:{...x.verification,valid:false}}),
  x=>({...x,verification:{...x.verification,entries:0}}),
  x=>({...x,verification:{...x.verification,head:genesis}}),
  x=>({...x,entries:x.entries.slice(1)}),
  x=>({...x,returned_count:0}),
  x=>({...x,complete:true}),
  x=>({...x,entries:x.entries.map(r=>({...r,scope_id:"beta"}))}),
  x=>({...x,entries:[...x.entries].reverse()}),
  x=>({...x,entries:x.entries.map((r,i)=>i===1?{...r,prev_hash:genesis}:r)})
];
for(const mutate of mutations){transform=mutate;assert.equal((await call("alpha")).status,500);}
transform=x=>x;fail=true;assert.equal((await call("alpha")).status,500);
fail=false;
assert.equal((await call("github-actions-runtime","?limit=5",{"x-iris-actions-oidc":"synthetic"})).status,200);
assert.equal(calls.at(-1).p_scope_id,"github-actions-runtime");
console.log("PASS verified owner window over 10,000; one snapshot RPC, bounded rows, empty scope, invalid data and auth boundary");
