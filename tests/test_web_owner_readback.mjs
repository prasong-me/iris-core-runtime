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
 function el(id){if(!nodes.has(id))nodes.set(id,{value:initial[id]||"",textContent:"",className:"",disabled:false,style:{},addEventListener(){},replaceChildren(){},append(){},focus(){},select(){this.wasSelected=true}});return nodes.get(id)}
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
assert.deepEqual(deleted,["iris-mobile-shell-v4","iris-mobile-shell-v5"]);
passes.push("service worker caches only static shell, bypasses all state/MCP/auth requests and preserves unrelated caches");
// The metadata fields below are reconstructed from actual successful owner-readback
// run 52480706547, job 162354563220; this is a deterministic local regression,
// not another production invocation or a live owner verification.
const ownerDelivery={
 receipt:{scope_id:"github-actions-runtime",work_id:"gha-52480706547",sequence:2,
  entry_hash:"33aef8916fb31260ed2b851ccd851e7e4e847b95fafc13e25d85bed48634d476"},
 action_sha256:"d0ca2db814b4e5fa06c06a1b581bc6481121b792bf070a2b69825037a53768a0",
 workflow_status:"EXECUTED_UNVERIFIED",action_status:"SUCCESS",independent_verifier:"NOT_CONFIGURED",
 valid:true,count:2,head:"33aef8916fb31260ed2b851ccd851e7e4e847b95fafc13e25d85bed48634d476",
 execution:"RESUMED_OWNER_RECORD_NO_REEXECUTION",
 run_url:"https://github.com/prasong-me/iris-core-runtime/actions/runs/52480706547",
 commit:"be05797d3aa76df9fb5b8d729acf01a2fcbe1ae8",job:"owner-readback"
};
const deliveryJSON=JSON.stringify(ownerDelivery);
const toImport=(x)=>'importReceiptFile({size:'+x.length+',text:async()=>'+JSON.stringify(x)+'})';
const callsBeforeImport=mobile.calls.length;
await mobile.run(toImport(deliveryJSON));
assert.equal(mobile.el("actions-receipt-details").hidden,false);
assert.deepEqual(JSON.parse(mobile.el("actions-receipt-value").value),ownerDelivery.receipt);
assert.equal(mobile.el("actions-receipt-source").href,ownerDelivery.run_url);
assert.equal(JSON.parse(mobile.el("actions-receipt-meta").textContent).source,"LOCAL_IMPORTED_METADATA_ONLY");
assert.match(mobile.el("actions-receipt-meta").textContent,/EXECUTED_UNVERIFIED/);
for(const invalid of [
 {...ownerDelivery,receipt:{...ownerDelivery.receipt,scope_id:"default"}},
 {...ownerDelivery,raw_data:"content"},
 {...ownerDelivery,run_url:"https://example.invalid/actions/runs/52480706547"},
 {...ownerDelivery,valid:false},
 {...ownerDelivery,count:1},
 {...ownerDelivery,head:"0".repeat(64)},
 {...ownerDelivery,action_sha256:"invalid"}
]){
 await mobile.run(toImport(JSON.stringify(invalid)));
 assert.equal(mobile.el("actions-receipt-details").hidden,true);
 assert.equal(mobile.el("actions-receipt-value").value,"");
}
await mobile.run(toImport("not json"));
assert.equal(mobile.el("actions-receipt-details").hidden,true);
assert.equal(mobile.calls.length,callsBeforeImport);
passes.push("actual Actions metadata contract imports locally; rejects cross-scope, corrupt, extra and unsafe fields; no network or automatic dispatch");

// Actual mobile navigation implementation uses a static public URL regardless of
// in-memory credentials, receipts, or OAuth callback query. No OS calls claimed.
const publicNavigation="https://prasong-me.github.io/iris-core-runtime/command.html#actions";
mobile.el("ios-navigation-url").value="https://example.invalid/?token=fixture";
const beforeNavigation=mobile.calls.length;
await mobile.run("accessToken='fixture-private-token';refreshToken='fixture-private-refresh';location.search='?code=fixture-private-code';globalThis.shared=[];globalThis.copied=[];navigator.share=async d=>shared.push(d);navigator.canShare=()=>true;navigator.clipboard={writeText:async s=>copied.push(s)}");
await mobile.run("shareIosNavigation()");
assert.deepEqual(JSON.parse(mobile.run("JSON.stringify(shared)")),[{title:"IRIS — GitHub Actions Console",url:publicNavigation}]);
await mobile.run("copyIosNavigation()");
assert.deepEqual(JSON.parse(mobile.run("JSON.stringify(copied)")),[publicNavigation]);
assert.equal(mobile.el("ios-navigation-url").value,publicNavigation);
await mobile.run("navigator.share=async()=>{throw Object.assign(new Error('cancel'),{name:'AbortError'})};shareIosNavigation()");
assert.match(mobile.el("ios-navigation-status").textContent,/ยกเลิก/);
await mobile.run("delete navigator.share;shareIosNavigation()");
assert.match(mobile.el("ios-navigation-status").textContent,/ไม่พร้อม/);
await mobile.run("navigator.clipboard={writeText:async()=>{throw new Error('unavailable')}};copyIosNavigation()");
assert.equal(mobile.el("ios-navigation-url").wasSelected,true);
assert.equal(mobile.el("ios-navigation-url").value,publicNavigation);
assert.equal(mobile.calls.length,beforeNavigation);
const html=readFileSync(root+"/web/command.html","utf8");
assert.match(html,/id="actions"/);assert.match(html,/id="receipt-import"/);
assert.match(html,/id="ios-navigation-url"[^>]*readonly/);
assert(html.includes(publicNavigation));
passes.push("fixed public navigation only; Web Share capability/cancel and clipboard fallback; no credential, owner receipt, network or dispatch");
console.log(JSON.stringify({status:"PASS",count:passes.length,cases:passes,scope:"actual client scripts in local Node VM, synthetic snapshot/transport/service-worker and browser API only, no iOS/production/network"},null,2));
