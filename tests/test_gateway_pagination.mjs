// Run on Node >=22.13. Verifies original gateway algorithm, not a deployed DB.
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {stripTypeScriptTypes} from 'node:module';
const src=fs.readFileSync(new URL('../supabase/functions/iris-runtime-gateway/index.ts', import.meta.url),'utf8');
const fragment=src.slice(src.indexOf('const GENESIS'),src.indexOf('// Separate, short-lived identity'));
let owner=[],cap=500,drop=false,poison=false,appendDuring=false;
const admin={from(){
  let filter='alpha',lo=0,hi=Infinity,anchor=false,asc=true;
  return {select(_columns,opts){anchor=!!opts?.count;return this},eq(_k,v){filter=v;return this},
    gt(_k,v){lo=v;return this},lte(_k,v){hi=v;return this},order(_k,opts){asc=opts.ascending;return this},
    async limit(n){
      let records=owner.filter(r=>r.scope_id===filter && r.id>lo && r.id<=hi);
      if(!asc)records=records.reverse();
      const count=records.length;
      if(anchor){const data=records.slice(0,n); if(appendDuring)owner.push({...owner.at(-1),id:owner.length+1}); return {data,count,error:null}}
      if(drop && lo>0) return {data:[],error:null};
      let data=records.slice(0,Math.min(n,cap));
      if(poison && lo>0)data=data.map(r=>({...r,scope_id:'beta'}));
      return {data,error:null};
    }};
}};
const {verifyLedger,stable,sha256,GENESIS}=new Function('admin',stripTypeScriptTypes(fragment)+'\nreturn {verifyLedger,stable,sha256,GENESIS};')(admin);
let head=GENESIS;
for(let i=0;i<10001;i++){
  const core={ts:'2026-12-28T00:00:00Z',event_type:'fixture',prev_hash:head,payload:{evidence_id:'e'+i}};
  head=await sha256(stable(core));owner.push({id:i+1,scope_id:'alpha',...core,entry_hash:head});
}
const all=owner;
owner=all.slice(0,1200);let r=await verifyLedger('alpha');
assert.equal(r.entries,1200);assert.equal(r.head,owner.at(-1).entry_hash);
appendDuring=true;owner=all.slice(0,1200);r=await verifyLedger('alpha');assert.equal(r.entries,1200);assert.equal(owner.length,1201);appendDuring=false;
owner=all.slice(0,1200);drop=true;await assert.rejects(verifyLedger('alpha'),/COVERAGE_INCOMPLETE/);drop=false;
poison=true;await assert.rejects(verifyLedger('alpha'),/SCOPE_OR_ORDER_INVALID/);poison=false;
owner=all.slice(0,10000);r=await verifyLedger('alpha');assert.equal(r.entries,10000);
owner=all;await assert.rejects(verifyLedger('alpha'),/LIMIT_EXCEEDED/);
console.log('PASS short pages, bounded append, missing page, wrong scope, 10000 boundary, over-limit failure');
