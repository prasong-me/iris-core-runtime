/* Actual Edge worker's per-claimed-job functions, synthetic existing RPC/row
transport. No Deno serving, network, live cron, credential or remote DB. */
import assert from "node:assert/strict";
import {stripTypeScriptTypes} from "node:module";
import {readFileSync} from "node:fs";
import {webcrypto} from "node:crypto";
import vm from "node:vm";
const source=readFileSync(new URL("../supabase/functions/iris-autonomous-worker/index.ts", import.meta.url),"utf8");
assert.match(source,/jobs\.push\(await processClaimedJob\(job, workerId\)\)/);
const prefix=source.slice(source.indexOf("const FEEDS ="),source.indexOf("Deno.serve("));
let jobs = new Map(), ledger = [], behavior = {}, calls=[], feedCalls=[], failFeed=null, feedPairs;
const clone=x=>JSON.parse(JSON.stringify(x));
function reset(){jobs=new Map();ledger=[];behavior={};calls=[];feedCalls=[];failFeed=null;}
function query(table) {
 const filters={};let picked=null;
 const rows=()=> (table==="iris_autonomous_jobs"?[...jobs.values()]:ledger)
   .filter(r=>Object.entries(filters).every(([k,v])=>String(r[k])===String(v)))
   .filter(r=>!picked||picked[1].includes(r[picked[0]]));
 const q={select(){return q},eq(k,v){filters[k]=v;return q},order(){return q},
   range(){throw new Error("Edge must never download raw ledger pages for verification")},
   maybeSingle(){
    const perItem=table==="iris_evidence_ledger"&&String(filters.evidence_id).startsWith("news-");
    calls.push(table==="iris_autonomous_jobs"?"owner-read":perItem?"item-read":"receipt-read");
    if(perItem&&behavior.itemRead==="drop")return Promise.resolve({data:null,error:{message:"synthetic read unavailable"}});
    const found=rows();assert(found.length<=1);
    return Promise.resolve({data:found.length?clone(found[0]):null,error:null})},
   in(k,ids){picked=[k,ids];calls.push("history-read");return Promise.resolve({data:clone(rows()),error:null})}};
 return q;
}
const admin={from:query,rpc:async(name,arg)=>{
 if(name==="iris_verify_evidence_ledger"){
  calls.push("verify");assert.equal(arg.p_scope_id,"lab");
  if(behavior.verifyError)return{data:null,error:{message:"synthetic invalid chain"}};
  return{data:behavior.verifyResult??{valid:true,entries:0,head:"0".repeat(64)},error:null};
 }
 if(name==="iris_append_evidence"){
  const p=arg.p_payload, isResult=arg.p_event_type==="autonomous_job_result";
  if(isResult)calls.push("append-result");
  const found=ledger.find(r=>r.scope_id===arg.p_scope_id&&r.evidence_id===p.evidence_id);
  if(found)return{data:{duplicate:true},error:null};
  if(isResult&&behavior.append==="drop")return{data:null,error:{message:"synthetic response lost before write"}};
  const data={scope_id:arg.p_scope_id,evidence_id:p.evidence_id,event_type:arg.p_event_type,
    entry_hash:"a".repeat(64),payload:clone(p)};
  if(isResult&&behavior.append==="conflict"){data.payload.job_key="wrong-job";ledger.push(data);return {data:{duplicate:true},error:null}}
  ledger.push(data);
  if(!isResult&&behavior.itemLostSource===p.source)throw new Error("synthetic item ack lost after owner append");
  if(isResult&&behavior.append==="lost")throw new Error("synthetic append response loss after owner write");
  return{data:clone(data),error:null};
 }
 assert.equal(name,"iris_finish_autonomous_job");calls.push("finish");
 const row=jobs.get(String(arg.p_job_id));assert.equal(row.locked_by,arg.p_worker_id);
 if(behavior.finish==="drop")return{data:null,error:{message:"synthetic no owner write"}};
 const status=arg.p_error===null&&arg.p_result.status!=="recovery_pending"?"succeeded":
    row.attempts<row.max_attempts?"recovery_pending":"recovery_failed";
 Object.assign(row,{status,locked_by:null,last_error:arg.p_error,result:clone(arg.p_result)});
 if(behavior.finish==="lost")throw new Error("synthetic finish response lost after owner commit");
 return {data:clone(row),error:null};
}};
function emptyArxiv(category){
 return '<?xml version="1.0" encoding="UTF-8"?>\n'+
 '<rss xmlns:arxiv="http://arxiv.org/schemas/atom" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/" version="2.0"><channel>'+
 '<title>'+category+' updates on arXiv.org</title><link>http://rss.arxiv.org/rss/'+category+'</link><description>'+category+' updates on the arXiv.org e-print archive.</description>'+
 '<atom:link href="http://rss.arxiv.org/rss/'+category+'" rel="self" type="application/rss+xml"/><docs>http://www.rssboard.org/rss-specification</docs><language>en-us</language>'+
 '<lastBuildDate>Tue, 29 Dec 2026 05:00:02 +0000</lastBuildDate><managingEditor>rss-help@arxiv.org</managingEditor><pubDate>Tue, 29 Dec 2026 00:00:00 -0500</pubDate><skipDays><day>Sunday</day><day>Saturday</day></skipDays></channel></rss>';
}
const ctx=vm.createContext({crypto:webcrypto,TextEncoder,AbortSignal,admin,
 fetch:async(url)=>{
   assert(feedPairs.some(([,u])=>u===url),"unexpected network URL");
   const [name]=feedPairs.find(([,u])=>u===url);feedCalls.push(name);
   if(name===failFeed)throw new Error("synthetic timeout");
   if(behavior.feedBodies?.[name]){ const f=behavior.feedBodies[name];return {ok:f.ok??true,status:f.status??200,headers:{get:()=>f.contentType??"application/rss+xml"},text:async()=>f.body}; }
   return{ok:true,text:async()=>"<rss><channel><item><title>synthetic</title><link>https://synthetic.invalid/item/"+feedPairs.findIndex(([n])=>n===name)+"</link></item></channel></rss>"}
 }});
vm.runInContext(stripTypeScriptTypes(prefix,{mode:"strip"}),ctx);
feedPairs=JSON.parse(vm.runInContext("JSON.stringify(FEEDS)",ctx));
function claim(kind="ledger_verify",attempt=1,prior={}){
 const row={id:1,scope_id:"lab",job_key:"sample-cycle",job_type:kind,
  status:attempt===1?"running":"recovering",attempts:attempt,max_attempts:3,locked_by:"synthetic-worker",
  result:prior,payload:{max_items_per_feed:10}};
 jobs.set(String(row.id),clone(row));return row
}
async function processJob(job){ctx.claim=clone(job);return clone(await vm.runInContext('processClaimedJob(claim,"synthetic-worker")',ctx))}
const cases=[];
reset();behavior.append="lost";
let result=await processJob(claim());
assert.equal(result.status,"succeeded");
assert.deepEqual(calls,["verify","append-result","receipt-read","finish"]);
cases.push({case:"append acknowledgement lost after exact owner write",calls:[...calls],result:result.status});
reset();behavior.finish="lost";
result=await processJob(claim());
assert.equal(result.status,"succeeded");assert.equal(result.completion_source,"owner_row_readback");
assert.deepEqual(calls,["verify","append-result","finish","owner-read"]);
cases.push({case:"finish acknowledgement lost after actual stored owner result",calls:[...calls],result:result.status});
reset();behavior.append="conflict";
result=await processJob(claim());assert.equal(result.status,"completion_unknown");
assert.deepEqual(calls,["verify","append-result","receipt-read"]);
cases.push({case:"duplicate ID without payload equality cannot finish",calls:[...calls],result:result.status});
reset();behavior.append="drop";
result=await processJob(claim());assert.equal(result.status,"completion_unknown");
assert.deepEqual(calls,["verify","append-result","receipt-read"]);
cases.push({case:"missing receipt after append failure remains unknown, no second append or finish",calls:[...calls],result:result.status});
reset();behavior.finish="drop";
result=await processJob(claim());assert.equal(result.status,"completion_unknown");
assert.deepEqual(calls,["verify","append-result","finish","owner-read"]);
behavior={};calls=[];
const next=await processJob(claim("ledger_verify",2,{}));
assert.equal(next.status,"reconciliation_required");assert.deepEqual(calls,["history-read"]);
cases.push({case:"new claim after successful operation receipt and unacknowledged finish: no duplicate compute",calls:[...calls],result:next.status});
reset();behavior.finish="drop";failFeed=feedPairs[1][0];
result=await processJob(claim("news_collect"));
assert.equal(result.status,"completion_unknown");
assert.equal(feedCalls.length,5);
const partial=ledger.find(r=>r.event_type==="autonomous_job_result").payload.result_summary;
assert.equal(partial.status,"recovery_pending");assert.equal(partial.new_items,4);
behavior={};calls=[];feedCalls=[];failFeed=null;
result=await processJob(claim("news_collect",2,{}));
assert.equal(result.status,"succeeded");assert.deepEqual(feedCalls,[feedPairs[1][0]]);
assert.equal(result.result.new_items,5);assert.equal(result.result.attempt_new_items,1);assert.equal(result.result.reused_prior_attempt,1);
assert.equal(ledger.filter(r=>r.event_type==="news_item_collected").length,5);
assert.deepEqual(calls,["history-read","append-result","finish"]);
cases.push({case:"partial-result receipt retained but row finish absent: recover exact previous result and retry only failed source",calls:[...calls],feed_requests:feedCalls.length,cumulative_items:result.result.new_items,result:result.status});
reset();
const current=claim("ledger_verify",2,{});
ledger.push({scope_id:current.scope_id,evidence_id:"worker-job-1-attempt-2",event_type:"autonomous_job_result",entry_hash:"a".repeat(64),
 payload:{evidence_id:"worker-job-1-attempt-2",job_id:1,job_key:current.job_key,job_type:current.job_type,status:"recovery_pending",worker_id:"synthetic-worker"}});
result=await processJob(current);
assert.equal(result.status,"reconciliation_required");assert.deepEqual(calls,["history-read"]);
cases.push({case:"already-recorded current attempt is not re-executed",calls:[...calls],result:result.status});
reset();result=await processJob(claim("unknown-job"));
assert.equal(result.status,"recovery_pending");assert.deepEqual(calls,["finish"]);
cases.push({case:"actual operation exception before returned result follows existing failure finish",calls:[...calls],result:result.status});
reset();behavior.itemLostSource=feedPairs[1][0];
result=await processJob(claim("news_collect"));
assert.equal(result.status,"succeeded");
assert.equal(result.result.new_items,5);
assert.equal(result.result.attempt_new_items,5);
assert.equal(ledger.filter(r=>r.event_type==="news_item_collected").length,5);
assert.equal(calls.filter(c=>c==="item-read").length,1);
cases.push({case:"exact item committed before append acknowledgement loss",result:result.status});
reset();behavior.itemLostSource=feedPairs[1][0];behavior.itemRead="drop";
result=await processJob(claim("news_collect"));
assert.equal(result.status,"recovery_pending");assert.equal(result.result.new_items,4);
assert.equal(ledger.filter(r=>r.event_type==="news_item_collected").length,5);
const retainedPrior=structuredClone(result.result);
behavior={};feedCalls=[];
result=await processJob(claim("news_collect",2,retainedPrior));
assert.equal(result.status,"succeeded");assert.deepEqual(feedCalls,[feedPairs[1][0]]);
assert.equal(result.result.new_items,5);assert.equal(result.result.attempt_new_items,0);
assert.equal(result.result.attempt_recovered_items,1);
assert.equal(ledger.filter(r=>r.event_type==="news_item_collected").length,5);
cases.push({case:"lost item remains owned by original attempt and is recovered on selected retry",result:result.status});
reset();behavior.itemLostSource=feedPairs[1][0];behavior.itemRead="drop";
result=await processJob(claim("news_collect"));
const priorPartial=structuredClone(result.result);
const unrelated=ledger.find(r=>r.event_type==="news_item_collected"&&r.payload.source===feedPairs[1][0]);
delete unrelated.payload.news_job_origin;
behavior={};feedCalls=[];
result=await processJob(claim("news_collect",2,priorPartial));
assert.equal(result.status,"succeeded");assert.deepEqual(feedCalls,[feedPairs[1][0]]);
assert.equal(result.result.new_items,4);assert.equal(result.result.attempt_recovered_items,0);
cases.push({case:"legacy duplicate without same-job evidence is not counted as this job's result",result:result.status});
reset();behavior.verifyResult={valid:true,entries:10001,head:"b".repeat(64)};
result=await processJob(claim());
assert.equal(result.status,"succeeded");
assert.deepEqual(result.result.verification,{valid:true,entries:10001,head:"b".repeat(64)});
assert.deepEqual(calls,["verify","append-result","finish"]);
cases.push({case:"owner compact snapshot supports more than 10000 entries without Edge paging",result:result.status});
for(const malformed of [{valid:false,entries:1,head:"b".repeat(64)},
 {valid:true,entries:0,head:"b".repeat(64)}, {valid:true,entries:-1,head:"b".repeat(64)},
 {valid:true,entries:10001,head:"bad"}]) {
 reset();behavior.verifyResult=malformed;
 result=await processJob(claim());
 assert.equal(result.status,"recovery_pending");assert.deepEqual(calls,["verify","finish"]);
}
reset();behavior.verifyError=true;
result=await processJob(claim());assert.equal(result.status,"recovery_pending");
assert.deepEqual(calls,["verify","finish"]);
cases.push({case:"RPC invalid/failed response never becomes verified",result:result.status});
reset();behavior.feedBodies=Object.fromEntries(feedPairs.slice(2).map(([name,url])=>[name,{body:emptyArxiv(url.split("/").pop())}]));
result=await processJob(claim("news_collect"));
assert.equal(result.status,"succeeded");assert.equal(result.result.new_items,2);
assert.equal(result.result.attempt_confirmed_empty_sources.length,3);
assert.equal(ledger.filter(r=>r.event_type==="news_item_collected").length,2);
assert.equal(ledger.find(r=>r.event_type==="autonomous_job_result").payload.result_summary.attempt_confirmed_empty_sources.length,3);
cases.push({case:"three valid empty arXiv category RSS feeds collect zero articles and record receipt",result:result.status});
reset();
const reordered='<rss version="2.0" xmlns:feed="http://www.w3.org/2005/Atom"><channel><!-- metadata --><description><![CDATA[Current category updates]]></description><feed:link type="application/rss+xml" rel="self" href="https://rss.arxiv.org/rss/cs.NI"/><title>cs.NI updates on arXiv.org</title><link>https://rss.arxiv.org/rss/cs.NI</link></channel></rss>';
behavior.feedBodies={[feedPairs[2][0]]:{body:reordered}};
result=await processJob(claim("news_collect"));
assert.equal(result.status,"succeeded");
assert.deepEqual(result.result.attempt_confirmed_empty_sources,[{source:feedPairs[2][0],feed_url:feedPairs[2][1]}]);
reset();behavior.feedBodies={[feedPairs[2][0]]:{body:reordered.replace(/<feed:link[^>]*\/>/,"").replace(' xmlns:feed="http://www.w3.org/2005/Atom"',"")}};
result=await processJob(claim("news_collect"));
assert.equal(result.status,"succeeded");assert.equal(result.result.attempt_confirmed_empty_sources.length,1);
cases.push({case:"legitimate reordered metadata/namespace prefix/CDATA and optional-field omission do not require recovery",result:result.status});
const target=feedPairs[2][0], correct=emptyArxiv("cs.NI");
for(const invalid of [
 {body:"<html><body>Error</body></html>"}, {body:correct.slice(0,-6)},
 {body:emptyArxiv("cs.DC")}, {body:correct.replace("</channel>","<item><title>bad</title></item></channel>")},
 {body:correct.replace("</channel>","<error>unavailable</error></channel>")},
 {body:correct.replace('version="2.0"','version="2.0" version="2.0"')},
 {body:correct.replace("</channel>","<unknown>bad</unknown></channel>")},
 {body:correct.replace("</title>","</description>")},
 {body:correct.replace("updates on arXiv.org","updates &invalid; on arXiv.org")},
 {body:correct.replace("href=\"http://rss.arxiv.org/rss/cs.NI\"","href=\"http://rss.arxiv.org/rss/cs.DC\"")},
 {body:correct,contentType:"text/html"},{body:correct,ok:false,status:503}
]) {
 reset();behavior.feedBodies={[target]:invalid};
 result=await processJob(claim("news_collect"));
 assert.equal(result.status,"recovery_pending");assert.deepEqual(result.result.recovery.failed_sources,[target]);
 assert.equal(result.result.attempt_confirmed_empty_sources.length,0);
}
reset();behavior.feedBodies={[feedPairs[0][0]]:{body:correct}};
result=await processJob(claim("news_collect"));assert.equal(result.status,"recovery_pending");
assert.equal(result.result.attempt_confirmed_empty_sources.length,0);
cases.push({case:"malformed/nonempty/wrong-channel/HTTP error and unrelated sources remain recoverable",result:result.status});
console.log(JSON.stringify({classification:"ACTUAL_EDGE_PER_JOB_SOURCE_SYNTHETIC_OWNER_RPC_AND_TRANSPORT",
 count:cases.length,cases,live_deno_runtime:false,remote_db:false,external_network:false,production:false},null,2));
