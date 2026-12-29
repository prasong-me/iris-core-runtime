import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import {webcrypto} from "node:crypto";
const root=process.argv[2], passes=[];
const path="/state/lab?limit=100";
const response=(status,data)=>({status,ok:status>=200&&status<300,json:async()=>data});
function snapshot(id,{scope="lab",partial=false,startedOnly=false,noMatch=false,wrong=false,prior=false}={}){
 const start={event_type:"DISPATCH_STARTED",entry_hash:"synthetic-start",payload:{evidence_id:id}};
 const finish={event_type:"DISPATCH_FINISHED",entry_hash:"synthetic-finish",payload:{
  evidence_id:id+":result",correlation_id:wrong?"unspecified":id,status:"succeeded",success:true,
  prior_effect_unresolved:prior,selected_route:"primary",output_retention:{status:"RETAINED_LOCAL"}}};
 const entries=noMatch?[]:startedOnly?[start]:[start,finish];
 return {scope_id:scope,ledger:{valid:true,entries:partial?101:entries.length},
  entries,complete:!partial,returned_count:entries.length};
}
function harness(file,initial){
 const nodes=new Map(), calls=[], queue=[];
 function el(id){if(!nodes.has(id))nodes.set(id,{value:initial[id]||"",textContent:"",className:"",disabled:false,style:{},addEventListener(){},replaceChildren(){},append(){},focus(){}});return nodes.get(id)}
 const location={protocol:"https:",origin:"https://synthetic.invalid",pathname:"/command.html",search:""};
 const ctx=vm.createContext({document:{getElementById:el,createElement:()=>el("dummy"),querySelectorAll:()=>[]},
  window:{location,addEventListener(){}},location,navigator:{},crypto:webcrypto,URL,URLSearchParams,btoa,Uint8Array,TextEncoder,AbortController,setTimeout,clearTimeout,
  fetch:async(url,opts={})=>{
   if(url==="./tools.json")return response(200,{tools:[]});
   const value={url,method:opts.method,cache:opts.cache,body:typeof opts.body==="string"?JSON.parse(opts.body):opts.body?.toString()};
   calls.push(value);
   assert(queue.length,"unexpected outbound call");
   const next=queue.shift();if(next instanceof Error)throw next; if(typeof next==="function")return next(value);return next;
  }});
 for(const name of ["dispatch-readback.js",file])vm.runInContext(readFileSync(root+"/web/"+name,"utf8"),ctx,{filename:name});
 return {el,calls,queue,run:code=>vm.runInContext(code,ctx)};
}
const desktop=harness("app.js",{"api-base":"https://synthetic.invalid","api-token":"dummy","scope-id":"lab","request-body":JSON.stringify({evidence_id:"sample-desktop",payload:{operation:"demo"}})});
const d=()=>JSON.parse(desktop.el("response-output").textContent);
desktop.queue.push(new Error("response lost"),response(200,snapshot("sample-desktop")));
await desktop.run("dispatch()");
assert.deepEqual(desktop.calls.map(c=>c.method),["POST","GET"]);
assert.equal(desktop.calls[1].url,"https://synthetic.invalid"+path);
assert.equal(desktop.calls[1].cache,"no-store");
assert.equal(d().readback.status,"RECORDED_DISPATCH_RESULT");
assert.equal(d().readback.raw_output_retrieved,false);
assert.match(desktop.el("dispatch-feedback").textContent,/Existing owner receipt/);
passes.push("desktop unknown response triggers one existing GET and exact owner receipt, not another POST");
desktop.queue.push(response(503,{detail:"duplicate"}),response(200,snapshot("sample-desktop",{prior:true})));
await desktop.run("dispatch()");
assert.equal(d().readback.status,"RECORDED_DISPATCH_RESULT");
assert.match(desktop.el("dispatch-feedback").className,/warning/);
assert.match(desktop.el("dispatch-feedback").textContent,/prior effect/);
passes.push("desktop duplicate response resolved with correlated prior-effect warning");
desktop.queue.push(response(200,snapshot("sample-desktop",{partial:true,noMatch:true})));
await desktop.run("readState()");
assert.equal(d().readback.status,"OWNER_WINDOW_INCOMPLETE");
desktop.queue.push(response(200,snapshot("sample-desktop",{startedOnly:true})));
await desktop.run("readState()");
assert.equal(d().readback.status,"STARTED_RESULT_UNRESOLVED");
passes.push("desktop existing state action identifies incomplete snapshot and unfinished work");
const mobile=harness("command.js",{api:"https://synthetic.invalid",token:"dummy",scope:"lab",command:"synthetic work"});
let mobileId;
mobile.queue.push(c=>{mobileId=c.body.evidence_id;return response(503,{detail:"duplicate"})},
 ()=>response(200,snapshot(mobileId)));
await mobile.run("send()");
const m=()=>JSON.parse(mobile.el("result").textContent);
assert.equal(m().readback.evidence_id,mobileId);
assert.deepEqual(mobile.calls.map(c=>c.method),["POST","GET"]);
assert.equal(mobile.calls[1].url,"https://synthetic.invalid"+path);
assert.equal(mobile.calls[1].cache,"no-store");
mobile.el("command").value="อ่านหลักฐาน";
mobile.queue.push(()=>response(200,{mode:"evidence",...snapshot(mobileId,{partial:true,noMatch:true})}));
await mobile.run("send()");
assert.equal(m().readback.evidence_id,mobileId);
assert.equal(m().readback.status,"OWNER_WINDOW_INCOMPLETE");
passes.push("mobile one readback after duplicate and explicit evidence action targets last actual work");
mobile.el("command").value="synthetic work";
mobile.queue.push(new Error("lost"),new Error("also offline"));
const before=mobile.calls.length;await mobile.run("send()");
assert.equal(m().status,"command_outcome_unknown");assert.equal(mobile.calls.length-before,2);
passes.push("readback offline preserves original unknown; no retry loop or resubmission");
const ctx=vm.createContext({});
vm.runInContext(readFileSync(root+"/web/dispatch-readback.js","utf8"),ctx);
const project=(s)=>{ctx.snap=s;return vm.runInContext('IRISDispatchReadback.project(snap,"lab","x")',ctx)};
assert.equal(project(snapshot("x",{wrong:true})).status,"EVIDENCE_ID_CONFLICT");
assert.equal(project(snapshot("x",{scope:"other"})).status,"OWNER_SNAPSHOT_UNAVAILABLE");
assert.equal(project({...snapshot("x"),ledger:{valid:false,entries:2}}).status,"OWNER_SNAPSHOT_UNAVAILABLE");
assert.equal(project(snapshot("x",{noMatch:true})).status,"NOT_RECORDED_IN_OWNER");
const partial=snapshot("x",{partial:true});partial.entries=[partial.entries[1]];partial.returned_count=1;
assert.equal(project(partial).status,"RECORDED_DISPATCH_RESULT");assert.equal(project(partial).owner_window_complete,false);
passes.push("correct scope, correlation, verified-owner flag and partial-window semantics");
let events={}, cached=[], deleted=[], fetched=[];
const sw=vm.createContext({URL,Promise,self:{location:{href:"https://synthetic.invalid/service-worker.js"},addEventListener:(n,f)=>events[n]=f,skipWaiting:()=>{},clients:{claim:()=>{}}},caches:{
 open:async n=>({match:async()=>null,put:async(req)=>cached.push(req.url),addAll:async()=>{}}),
 keys:async()=>["unrelated-app","iris-mobile-shell-v4","iris-mobile-shell-v5"],delete:async n=>deleted.push(n)
},fetch:async req=>{fetched.push(req.url);return{ok:true,clone:()=>({})}}});
vm.runInContext(readFileSync(root+"/web/service-worker.js","utf8"),sw);
function swFetch(url,authorization=false){let pending;
 events.fetch({request:{url,method:"GET",headers:{has:n=>authorization&&n==="Authorization"},mode:"cors"},respondWith:p=>{pending=p}});
 return pending;
}
assert.equal(swFetch("https://synthetic.invalid/state/lab?limit=100",true),undefined);
assert.equal(swFetch("https://synthetic.invalid/state/lab?limit=100"),undefined);
assert.equal(swFetch("https://synthetic.invalid/mcp"),undefined);
assert.equal(swFetch("https://synthetic.invalid/command.js",true),undefined);
await swFetch("https://synthetic.invalid/dispatch-readback.js");
await new Promise(r=>setTimeout(r,1));
assert.deepEqual(fetched,["https://synthetic.invalid/dispatch-readback.js"]);assert.deepEqual(cached,fetched);
let activation;events.activate({waitUntil:p=>activation=p});await activation;
assert.deepEqual(deleted,["iris-mobile-shell-v4"]);
passes.push("service worker caches only static shell, bypasses all state/MCP/auth requests and preserves unrelated caches");
console.log(JSON.stringify({status:"PASS",count:passes.length,cases:passes,scope:"actual R60 client scripts in local Node VM, synthetic snapshot/transport/service-worker only, no production or network"},null,2));
