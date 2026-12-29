const $=id=>document.getElementById(id);
const api=$("api"),token=$("token"),scope=$("scope"),command=$("command"),result=$("result"),message=$("message");
let deferredInstallPrompt=null,refreshToken=null,accessToken=null;
function base(){const raw=api.value.trim().replace(/\/+$/,"");const u=new URL(raw);if(u.protocol!=="https:")throw new Error("Runtime URL ต้องเป็น HTTPS");return raw}
function b64url(bytes){let s="";for(const b of new Uint8Array(bytes))s+=String.fromCharCode(b);return btoa(s).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"")}
function randomText(n=32){const b=new Uint8Array(n);crypto.getRandomValues(b);return b64url(b)}
function show(data){result.textContent=JSON.stringify(data,null,2)}
function feedback(text,kind=""){message.textContent=text;message.className="message "+kind}
function setAuth(text){$("auth-status").textContent=text}
async function formPost(path,fields,endpoint=base()){
 const body=new URLSearchParams(fields);
 const res=await fetch(endpoint+path,{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},body});
 const data=await res.json().catch(()=>({detail:"Runtime returned a non-JSON response"}));
 if(!res.ok)throw new Error("HTTP "+res.status+": "+(data.detail||res.statusText));
 return data;
}
async function authorize(){
 const b=$("authorize");b.disabled=true;
 try{
  const redirectUri=location.origin+location.pathname;
  const verifier=randomText(48),state=randomText(24);
  const digest=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(verifier));
  const challenge=b64url(digest);
  const reg=await fetch(base()+"/oauth/register",{method:"POST",headers:{"Content-Type":"application/json","Accept":"application/json"},body:JSON.stringify({client_name:"IRIS Mobile Console",redirect_uris:[redirectUri]})});
  const client=await reg.json();if(!reg.ok)throw new Error("ลงทะเบียน OAuth ไม่สำเร็จ: "+(client.detail||reg.status));
  sessionStorage.setItem("iris_pkce_verifier",verifier);
  sessionStorage.setItem("iris_oauth_state",state);
  sessionStorage.setItem("iris_oauth_client",client.client_id);
  const url=new URL(base()+"/oauth/authorize");
  Object.entries({client_id:client.client_id,redirect_uri:redirectUri,response_type:"code",state,code_challenge:challenge,code_challenge_method:"S256",scope:"iris:mcp"}).forEach(([k,v])=>url.searchParams.set(k,v));
  location.assign(url.toString());
 }catch(e){feedback(e.message,"error");setAuth("OAuth ยังไม่สำเร็จ")}
 finally{b.disabled=false}
}
async function handleOAuthCallback(){
 const params=new URLSearchParams(location.search),code=params.get("code"),state=params.get("state"),error=params.get("error");
 if(error){feedback("OAuth ถูกปฏิเสธ: "+error,"error");history.replaceState({},"",location.pathname);return}
 if(!code)return;
 try{
  const expected=sessionStorage.getItem("iris_oauth_state"),verifier=sessionStorage.getItem("iris_pkce_verifier");
  if(!expected||!verifier||!state||state!==expected)throw new Error("OAuth state ไม่ตรงกัน กรุณาเริ่มเชื่อมต่อใหม่");
  const redirectUri=location.origin+location.pathname;
  const data=await formPost("/oauth/token",{grant_type:"authorization_code",code,redirect_uri:redirectUri,client_id:sessionStorage.getItem("iris_oauth_client")||"",code_verifier:verifier});
  accessToken=data.access_token;refreshToken=data.refresh_token;token.value=accessToken;
  setAuth("เชื่อมต่อแล้วผ่าน OAuth · Token อยู่ในหน่วยความจำของหน้านี้เท่านั้น");
  feedback("อนุญาตการเข้าถึง IRIS สำเร็จ","success");
 }catch(e){feedback(e.message,"error");setAuth("เชื่อมต่อไม่สำเร็จ")}
 finally{["iris_pkce_verifier","iris_oauth_state","iris_oauth_client"].forEach(k=>sessionStorage.removeItem(k));history.replaceState({},"",location.pathname)}
}
async function request(path,body,retried=false,endpoint=base()){
 const key=accessToken||token.value.trim();if(!key)throw new Error("กดเชื่อมต่อบัญชี IRIS ผ่าน OAuth ก่อน");
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
 try{
  const res=await fetch(endpoint+path,{method:body?"POST":"GET",...(body?{}:{cache:"no-store"}),signal:controller.signal,headers:{"Authorization":"Bearer "+key,"Accept":"application/json",...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})});
  if(res.status===401&&!retried&&refreshToken){
   const refreshed=await formPost("/oauth/token",{grant_type:"refresh_token",refresh_token:refreshToken},endpoint);
   accessToken=refreshed.access_token;refreshToken=refreshed.refresh_token;token.value=accessToken;
   return await request(path,body,true,endpoint);
  }
  const data=await res.json();
  return {http_status:res.status,response:data,ok:res.ok};
 }catch(e){if(e.name==="AbortError")throw new Error("Runtime ใช้เวลาตอบสนองเกิน 30 วินาที");throw e}
 finally{clearTimeout(timer)}
}
async function health(){
 const b=$("check");b.disabled=true;
 try{
  const res=await fetch(base()+"/health",{headers:{Accept:"application/json"},cache:"no-store"});
  const data=await res.json();if(!res.ok)throw new Error("HTTP "+res.status);
  $("health").textContent="Runtime online";$("dot").style.background="var(--green)";
  show({http_status:res.status,endpoint:"/health",response:data});feedback("เชื่อมต่อ Runtime สำเร็จ","success");
 }catch(e){$("health").textContent="เชื่อมต่อไม่สำเร็จ";$("dot").style.background="var(--red)";feedback(e.message,"error");show({status:"health_check_failed",error:e.message})}
 finally{b.disabled=false}
}
const commandIdentities=new Map(), lastWorkByScope=new Map();
const stateKey=(endpoint,scopeId)=>JSON.stringify([endpoint,scopeId]);
const readOnlyCommands=new Set(["help","คำสั่ง","ช่วยเหลือ","วิธีใช้","ตรวจสถานะ","สถานะ","status","health","ตรวจระบบ","ดูเครื่องมือ","รายการเครื่องมือ","tools","เครื่องมือ","อ่านหลักฐาน","ตรวจหลักฐาน","อ่านสถานะ","state","evidence"]);
function showReadback(projection, original){
 show({original_response:original,readback:projection});
 if(projection.status==="RECORDED_DISPATCH_RESULT"){
  const [label,kind]=dispatchFeedback(projection.result);
  feedback("Receipt เดิมจากเจ้าของข้อมูล: "+label+" · Evidence ID: "+projection.evidence_id+" (ยังไม่ได้ดึงผลดิบ)",kind);
 }else feedback("สถานะ Receipt: "+projection.status+" · Evidence ID เดิม: "+projection.evidence_id+" · ไม่ได้สั่งงานใหม่","warning");
}
async function recoverOnce(endpoint,body,original){
 try{
  if(base()!==endpoint||(scope.value.trim()||"default")!==body.scope_id)return;
  const r=await request("/state/"+encodeURIComponent(body.scope_id)+"?limit=100",null,false,endpoint);
  if(r.ok)showReadback(IRISDispatchReadback.project(r.response,body.scope_id,body.evidence_id),original);
 }catch{/* Preserve original outcome; no automatic dispatch or repeated read. */}
}
function commandBinding(endpoint,text){return JSON.stringify([endpoint,scope.value.trim()||"default",text])}
function newWork(){
 if($("send").disabled)return;
 try{
  const text=command.value.trim();
  if(!text){feedback("พิมพ์คำสั่งก่อนเริ่มงานใหม่","error");return}
  commandIdentities.delete(commandBinding(base(),text));
  feedback("พร้อมเริ่มงานใหม่เมื่อกดส่ง (ไม่ได้ลบผลเดิม)");
 }catch(e){feedback(e.message,"error")}
}
function dispatchFeedback(body){
 if(body.recovery?.cause==="ROUTE_ACKNOWLEDGED_OUTPUT_UNAVAILABLE")
  return ["Route รับคำสั่งแล้ว แต่ยังไม่มีผลส่งกลับ ให้อ่านผลเดิมก่อนส่งซ้ำ","warning"];
 if(body.success===true){
  if(body.prior_effect_unresolved===true)return ["Route ล่าสุดรายงานสำเร็จ แต่ผลกระทบจากครั้งก่อนยังไม่ยืนยัน","warning"];
  if(body.prior_effect_unresolved!==false)return ["Route รายงานสำเร็จ แต่ระบบรุ่นนี้ไม่รายงานผลกระทบก่อนหน้า","warning"];
  if(body.output_retention?.status!=="RETAINED_LOCAL")return ["Route รายงานสำเร็จ แต่สถานะเก็บผล: "+(body.output_retention?.status||"ไม่ระบุ"),"warning"];
  return ["Route รายงานสำเร็จ และเก็บผลในพื้นที่เดิมแล้ว","success"];
 }
 return ["ยังไม่มี route รายงานสำเร็จ ให้ใช้หลักฐานเดิมเพื่อกู้ผล","warning"];
}
async function send(){
 const b=$("send"),text=command.value.trim();if(b.disabled)return;
 if(!text){feedback("พิมพ์คำสั่งก่อนส่ง","error");return}
 b.disabled=true;$("new-work").disabled=true;feedback("กำลังส่งคำสั่งและรอผลจาก Runtime…");
 let body,submitted=false,endpoint,isWork=false;
 try{
  endpoint=base();
  if(!(accessToken||token.value.trim()))throw new Error("กดเชื่อมต่อบัญชี IRIS ผ่าน OAuth ก่อน");
  const binding=commandBinding(endpoint,text);
  if(!commandIdentities.has(binding))commandIdentities.set(binding,"console-"+randomText(18));
  body={scope_id:scope.value.trim()||"default",command:text,evidence_id:commandIdentities.get(binding)};
  isWork=!readOnlyCommands.has(text.toLowerCase().trim().split(/\s+/).join(" "));
  if(isWork)lastWorkByScope.set(stateKey(endpoint,body.scope_id),body.evidence_id);
  submitted=true;
  const r=await request("/command",body,false,endpoint);
  show({http_status:r.http_status,scope_id:body.scope_id,evidence_id:body.evidence_id,response:r.response});
  if(!r.ok){
   feedback("HTTP "+r.http_status+" ยังยืนยันผลไม่ได้ · Evidence ID: "+body.evidence_id,"warning");
   if(isWork&&r.http_status>=500)await recoverOnce(endpoint,body,r);
   return
  }
  const mode=r.response?.mode;
  if(mode==="dispatch"){
   lastWorkByScope.set(stateKey(endpoint,body.scope_id),body.evidence_id);
   const [label,kind]=dispatchFeedback(r.response);
   feedback(label+" · Evidence ID: "+body.evidence_id,kind);
  }else if(["help","health","tools","evidence"].includes(mode)){
   feedback("Runtime ส่งข้อมูลกลับแล้ว","success");
   const id=lastWorkByScope.get(stateKey(endpoint,body.scope_id));
   if(mode==="evidence"&&id)showReadback(IRISDispatchReadback.project(r.response,body.scope_id,id),r);
  }else{
   feedback("Runtime ไม่ได้ระบุผลการทำงาน · Evidence ID: "+body.evidence_id,"warning");
  }
 }catch(e){
  feedback(submitted?"ยังไม่ทราบผล อ่านสถานะเดิมก่อนส่งซ้ำ · Evidence ID: "+body.evidence_id:e.message,submitted?"warning":"error");
  const original={status:submitted?"command_outcome_unknown":"request_not_submitted",...(submitted?{scope_id:body.scope_id,evidence_id:body.evidence_id}:{}),error:e.message};
  show(original);
  if(submitted&&isWork)await recoverOnce(endpoint,body,original);
 }
 finally{b.disabled=false;$("new-work").disabled=false}
}
$("new-work").addEventListener("click",newWork);
$("authorize").addEventListener("click",authorize);$("send").addEventListener("click",send);$("check").addEventListener("click",health);
command.addEventListener("keydown",e=>{if(e.key==="Enter"&&(e.metaKey||e.ctrlKey)){e.preventDefault();send()}});
document.querySelectorAll("[data-command]").forEach(b=>b.addEventListener("click",()=>{command.value=b.dataset.command;command.focus()}));
$("copy").addEventListener("click",async()=>{try{await navigator.clipboard.writeText(result.textContent);$("copy").textContent="คัดลอกแล้ว ✓"}catch{$("copy").textContent="คัดลอกไม่ได้"}});
$("install").addEventListener("click",async()=>{if(deferredInstallPrompt){deferredInstallPrompt.prompt();await deferredInstallPrompt.userChoice;deferredInstallPrompt=null;return} $("install-help").textContent="ติดตั้งบน iPhone/iPad: แตะปุ่มแชร์ใน Safari → “เพิ่มไปยังหน้าจอโฮม” → “เพิ่ม”"});
window.addEventListener("beforeinstallprompt",e=>{e.preventDefault();deferredInstallPrompt=e;$("install-help").textContent="พร้อมติดตั้ง: แตะ “เพิ่มหน้าจอหลัก”"});
if("serviceWorker" in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("./service-worker.js").catch(()=>{}));
handleOAuthCallback();

const actionsWorkflowUrl="https://github.com/prasong-me/iris-core-runtime/actions/workflows/autonomous-worker.yml";
let receiptImportGeneration=0;
async function importReceiptFile(file){
 const generation=++receiptImportGeneration;
 const notice=$("actions-receipt-status"),details=$("actions-receipt-details"),source=$("actions-receipt-source");
 $("actions-receipt-meta").textContent="";$("actions-receipt-value").value="";
 details.hidden=true;source.href=actionsWorkflowUrl;
 notice.textContent="ยังไม่ได้นำเข้า Receipt";
 if(!file)return;
 try{
  if(file.size>16384)throw new Error("size");
  const data=IRISDispatchReadback.importActionsReceipt(await file.text());
  if(generation!==receiptImportGeneration)return;
  $("actions-receipt-meta").textContent=JSON.stringify({
   source:"LOCAL_IMPORTED_METADATA_ONLY",workflow_status:data.workflow_status,
   independent_verifier:data.independent_verifier,action_sha256:data.action_sha256,
   count:data.count,head:data.head,commit:data.commit,run_url:data.run_url
  },null,2);
  $("actions-receipt-value").value=JSON.stringify(data.receipt);
  source.href=data.run_url;
  details.hidden=false;
  notice.textContent="นำเข้า Receipt แล้ว · ตรวจรูปแบบเท่านั้น ยังไม่ได้อ่านกลับจาก Storage Owner ในรอบนี้";
 }catch{
  if(generation!==receiptImportGeneration)return;
  notice.textContent="ไฟล์ไม่ตรงกับสัญญา iris-owner-receipt.json ของ IRIS GitHub Actions";
 }
}
$("actions-receipt-file").addEventListener("change",e=>importReceiptFile(e.target.files?.[0]));
$("actions-receipt-copy").addEventListener("click",async()=>{
 const field=$("actions-receipt-value");
 if(!field.value)return;
 try{await navigator.clipboard.writeText(field.value);$("actions-receipt-copy").textContent="คัดลอกแล้ว ✓"}
 catch{field.focus();field.select();$("actions-receipt-copy").textContent="เลือกข้อความแล้ว · คัดลอกด้วยเมนูเครื่อง"}
});


// A platform entry link is navigation, never a credential or a work request.
// Fixed public URL intentionally ignores location.search, token, command and receipt.
const iosNavigationUrl="https://prasong-me.github.io/iris-core-runtime/command.html#actions";
const iosNavigationField=$("ios-navigation-url"),
      iosNavigationNotice=$("ios-navigation-status"),
      iosNavigationShare=$("ios-navigation-share");
async function copyIosNavigation(){
 iosNavigationField.value=iosNavigationUrl;
 try{
  await navigator.clipboard.writeText(iosNavigationUrl);
  iosNavigationNotice.textContent="คัดลอก URL สาธารณะแล้ว · ใช้ใน Open URLs ของ Shortcuts";
 }catch{
  iosNavigationField.focus();
  iosNavigationField.select();
  iosNavigationNotice.textContent="เลือก URL สาธารณะแล้ว · คัดลอกด้วยเมนูของเครื่อง";
 }
}
async function shareIosNavigation(){
 if(iosNavigationShare.disabled)return;
 const data={title:"IRIS — GitHub Actions Console",url:iosNavigationUrl};
 try{
  if(typeof navigator.share!=="function"||(typeof navigator.canShare==="function"&&!navigator.canShare(data))){
   iosNavigationNotice.textContent="Share Sheet ไม่พร้อมใช้งาน · ใช้ปุ่มคัดลอก URL แทน";
   return;
  }
  iosNavigationShare.disabled=true;
  await navigator.share(data);
  iosNavigationNotice.textContent="ส่ง URL สาธารณะผ่าน Share Sheet แล้ว";
 }catch(error){
  iosNavigationNotice.textContent=error?.name==="AbortError"
    ?"ยกเลิกการแชร์แล้ว"
    :"Share Sheet ไม่พร้อมใช้งาน · ใช้ปุ่มคัดลอก URL แทน";
 }finally{iosNavigationShare.disabled=false}
}
$("ios-navigation-copy").addEventListener("click",copyIosNavigation);
iosNavigationShare.addEventListener("click",shareIosNavigation);
