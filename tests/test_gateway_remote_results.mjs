// Existing gateway handler with synthetic owner/RPC/Storage and JWT boundary.
import fs from "node:fs";
import assert from "node:assert/strict";
import {stripTypeScriptTypes} from "node:module";
const source=fs.readFileSync(new URL("../supabase/functions/iris-runtime-gateway/index.ts",import.meta.url),"utf8");
const fragment=source.slice(source.indexOf("const GENESIS"));
let handler, storagePublic=false, failAfterStore=false, configuredLimit=null, lookupTransform=x=>x, lookupFail=false;
const rows=new Map(), objects=new Map(), uploads=[];
const digest=async data=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",data)),b=>b.toString(16).padStart(2,"0")).join("");
const key=(scope,eid)=>scope+"|"+eid;
function row(scope,event,payload,id) {
  rows.set(key(scope,payload.evidence_id),{id,scope_id:scope,event_type:event,entry_hash:"a".repeat(64),payload});
}
const admin={rpc:async(name,arg)=>{
  if(name==="iris_validate_runtime_token") return {data:arg.p_token==="synthetic-runtime",error:null};
  if(name==="iris_resolve_agent_request"){
    if(lookupFail)return {data:null,error:{message:"association unavailable"}};
    const ids=[...new Set([...rows.values()].filter(r=>r.scope_id===arg.p_scope_id &&
      ["openai_agent_run_registered","openai_agent_run_completed"].includes(r.event_type) &&
      r.payload.request_evidence_id===arg.p_request_id).map(r=>r.payload.run_evidence_id??r.payload.evidence_id))].sort();
    return {data:lookupTransform({scope_id:arg.p_scope_id,request_id:arg.p_request_id,run_ids:ids.slice(0,2),
      run_count:ids.length,integrity:"exact_request_association_and_candidate_event_hash_links"}),error:null};
  }
  assert.equal(name,"iris_read_result_event","No full-chain rescan or general ledger read in result protocol");
  const record=rows.get(key(arg.p_scope_id,arg.p_evidence_id))??null;
  if(record && record.event_type!==arg.p_event_type)return {data:null,error:{message:"identity mismatch"}};
  return {data:{integrity:"exact_event_hash_and_previous_link",record},error:null};
},storage:{
  async getBucket(id) {assert.equal(id,"iris-runtime-results");return {data:{id,public:storagePublic,file_size_limit:configuredLimit},error:null};},
  from(id) {assert.equal(id,"iris-runtime-results");return {
    async upload(name,blob,options) {
      assert.equal(options.upsert,false);assert.equal(options.contentType,"application/octet-stream");
      uploads.push(name);
      if(objects.has(name))return {error:{message:"already exists"},data:null};
      objects.set(name,new Uint8Array(await blob.arrayBuffer()));
      if(failAfterStore){failAfterStore=false;throw Error("synthetic acknowledgement loss after object write");}
      return {data:{path:name},error:null};
    },
    async download(name) {
      return objects.has(name)?{data:new Blob([objects.get(name)]),error:null}:{data:null,error:{message:"not found"}};
    }
  };}
}};
const claims={aud:"iris-runtime-gateway:github-actions:1492983992",repository:"prasong-me/iris-core-runtime",
  repository_id:"1492983992",repository_owner_id:"331343162",actor_id:"331343162",ref:"refs/heads/main",
  workflow_ref:"prasong-me/iris-core-runtime/.github/workflows/autonomous-worker.yml@refs/heads/main",
  runner_environment:"github-hosted",event_name:"push",run_id:"1",sha:"a".repeat(40)};
new Function("admin","Deno","createRemoteJWKSet","jwtVerify",stripTypeScriptTypes(fragment,{mode:"strip"}))(
  admin,{serve(fn){handler=fn}},()=>({}),async()=>({payload:claims}));
const credential={"x-iris-runtime-token":"synthetic-runtime"};
async function call(scope,body,headers=credential,method="POST",extra="") {
  const response=await handler(new Request("https://synthetic.invalid/iris-runtime-gateway/runtime-results/"+scope+extra,
    {method,headers, ...(method==="POST"?{body:JSON.stringify(body)}:{})}));
  return {status:response.status,body:await response.json()};
}
const a="alpha",b="beta",rid="dispatch-one",text="private synthetic output ไทย";
const bytes=new TextEncoder().encode(text), b64=Buffer.from(bytes).toString("base64");
const request={operation:"retain",kind:"dispatch",identity:rid,encoding:"utf8-text",content_b64:b64};
assert.equal((await call(a,request,{})).status,401);
assert.equal((await call(a,request,{"x-iris-runtime-token":"wrong"})).status,403);
assert.equal((await call("github-actions-runtime",request,{"x-iris-actions-oidc":"synthetic"})).status,403);
assert.equal((await call(a,request,credential,"GET")).status,404);
assert.equal((await call(a,request,credential,"POST","/unbound")).status,404);
assert.equal((await call(a,request)).status,409);
assert.equal(objects.size,0);
row(a,"DISPATCH_STARTED",{evidence_id:rid},1);
assert.equal((await call(b,request)).status,409);
assert.equal((await call(a,{...request,scope_id:b})).status,403);
storagePublic=true;assert.equal((await call(a,request)).status,503);storagePublic=false;
configuredLimit=1;assert.equal((await call(a,request)).status,400);configuredLimit=null;
assert.equal(objects.size,0);
failAfterStore=true;
let retained=await call(a,request);
assert.equal(retained.status,200);assert.equal(retained.body.status,"RETAINED_REMOTE");
assert.equal(retained.body.sha256,await digest(bytes));assert.equal(retained.body.bytes,bytes.length);
assert.equal(retained.body.verification.full_chain_verified,false);
assert.equal(objects.size,1);assert(!JSON.stringify(retained.body).includes(b64));
assert.equal((await call(a,request)).status,200);assert.equal(objects.size,1);
assert.equal((await call(a,{...request,content_b64:Buffer.from("conflict").toString("base64")})).status,409);
assert.deepEqual([...objects.values()][0],bytes);
assert.equal((await call(a,{...request,operation:"recover"})).status,409,"Orphan object is not a completed output");
row(a,"DISPATCH_FINISHED",{evidence_id:rid+":result",correlation_id:rid,status:"succeeded",success:true,
  output_retention:{status:"RETAINED_REMOTE",artifact:retained.body.artifact,encoding:"utf8-text",bytes:bytes.length,sha256:retained.body.sha256}},2);
let result=await call(a,{operation:"recover",kind:"dispatch",identity:rid});
assert.equal(result.status,200);assert.equal(result.body.content_b64,b64);
let evidence=await call(a,{operation:"evidence",kind:"dispatch",identity:rid});
assert.equal(evidence.status,200);assert.equal(evidence.body.records.length,2);
assert(!JSON.stringify(evidence).includes(b64));assert(!JSON.stringify(evidence).includes(text));
assert.equal((await call(b,{operation:"recover",kind:"dispatch",identity:rid})).status,409);
const agent="openai-run-"+"f".repeat(32),req="agent-request";
row(a,"openai_agent_run_registered",{evidence_id:agent+":registered",run_evidence_id:agent,request_evidence_id:req,trace_id:"trace",model:"synthetic",status:"attempt_registered"},3);
const agentReq={operation:"retain",kind:"agent",identity:agent,request_id:req,encoding:"utf8-text",content_b64:b64};
assert.equal((await call(a,{...agentReq,request_id:"other"})).status,409);
let ar=await call(a,agentReq);assert.equal(ar.status,200);
row(a,"openai_agent_run_completed",{evidence_id:agent,request_evidence_id:req,trace_id:"trace",model:"synthetic",status:"model_completed",
  output_retention_status:"RETAINED_REMOTE",output_artifact:ar.body.artifact,output_bytes:bytes.length,output_sha256:await digest(bytes)},4);
assert.equal((await call(a,{operation:"recover",kind:"agent",identity:agent,request_id:req})).body.content_b64,b64);
assert.equal((await call(a,{operation:"recover",kind:"agent",identity:agent,request_id:"other"})).status,409);
objects.set(ar.body.artifact.name,new TextEncoder().encode("bad"));
assert.equal((await call(a,{operation:"recover",kind:"agent",identity:agent,request_id:req})).status,409);
console.log("PASS private result Gateway actual handler: legacy token only; OIDC denied; fixed scope/identity, exact duplicate, conflict, response loss, orphan, owner proof, no raw evidence, private raw recovery");

const lookup={operation:"resolve_agent_request",kind:"agent",request_id:req};
assert.equal((await call(a,lookup,{})).status,401);
assert.equal((await call("github-actions-runtime",lookup,{"x-iris-actions-oidc":"synthetic"})).status,403);
assert.equal((await call(a,{...lookup,scope_id:b})).status,403);
assert.equal((await call(a,{...lookup,identity:agent})).status,400);
const single=await call(a,lookup);assert.equal(single.status,200);
assert.deepEqual(single.body.run_ids,[agent]);assert.equal(single.body.run_count,1);
assert.equal(single.body.run_ids_complete,true);
assert.equal(single.body.verification.full_chain_verified,false);
assert(!JSON.stringify(single.body).includes(text));assert(!JSON.stringify(single.body).includes(b64));
assert.deepEqual((await call(b,lookup)).body.run_ids,[]);
assert.deepEqual((await call(a,{...lookup,request_id:req+" "})).body.run_ids,[]);
for (const digit of ["a","b"]){
  const other="openai-run-"+digit.repeat(32);
  row(a,"openai_agent_run_registered",{evidence_id:other+":registered",run_evidence_id:other,request_evidence_id:req,status:"attempt_registered"},5);
}
const ambiguous=await call(a,lookup);assert.equal(ambiguous.body.run_count,3);
assert.equal(ambiguous.body.run_ids.length,2);assert.equal(ambiguous.body.run_ids_complete,false);
for(const mutation of [x=>({...x,scope_id:b}),x=>({...x,request_id:"other"}),
  x=>({...x,integrity:"unknown"}),x=>({...x,run_count:0}),x=>({...x,run_ids:[agent,agent]}),
  x=>({...x,run_ids:["invalid",agent]})]){
    lookupTransform=mutation;assert.equal((await call(a,lookup)).status,409);
}
lookupTransform=x=>x;lookupFail=true;assert.equal((await call(a,lookup)).status,409);
console.log("PASS historical agent request association: exact identity, ambiguity, bounded metadata, scope/auth, unavailable owner distinct from absence");
