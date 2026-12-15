const $=id=>document.getElementById(id);
const api=$("api"),token=$("token"),scope=$("scope"),command=$("command"),result=$("result"),message=$("message");
let deferredInstallPrompt=null,refreshToken=null,accessToken=null;
const enc=btoa(String.fromCharCode(...new Uint8Array(btoa(String.fromCharCode(...new Uint8Array(btoa("x").length))).length))).replace(/=+$/,"");
function base(){const raw=api.value.trim().replace(/\\/+$/,"");const u=new URL(raw);if(u.protocol!=="https:")throw new Error("Runtime URL ต้องเป็น HTTPS");return raw}
function b64url(bytes){let s="";for(const b of new Uint8Array(bytes))s+=String.fromCharCode(b);return btoa(s).replace(/\\+/g,"-").replace(/\\//g,"_").replace(/=+$/,"")}
function randomText(n=32){const b=new Uint8Array(n);crypto.getRandomValues(b);return b64url(b)}
function show(data){result.textContent=JSON.stringify(data,null,2)}
function feedback(text,kind=""){message.textContent=text;message.className="message "+kind}
function setAuth(text){$("auth-status").textContent=text}
async function formPost(path,fields){
 const body=new URLSearchParams(fields);
 const res=await fetch(base()+path,{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},body});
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
async function request(path,body,retried=false){
 const key=accessToken||token.value.trim();if(!key)throw new Error("กดเชื่อมต่อบัญชี IRIS ผ่าน OAuth ก่อน");
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
 try{
  const res=await fetch(base()+path,{method:body?"POST":"GET",signal:controller.signal,headers:{"Authorization":"Bearer "+key,"Accept":"application/json",...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})});
  const data=await res.json().catch(()=>({detail:"Runtime returned a non-JSON response"}));
  if(res.status===401&&!retried&&refreshToken){
   const refreshed=await formPost("/oauth/token",{grant_type:"refresh_token",refresh_token:refreshToken});
   accessToken=refreshed.access_token;refreshToken=refreshed.refresh_token;token.value=accessToken;
   return await request(path,body,true);
  }
  if(!res.ok)throw new Error("HTTP "+res.status+": "+(data.detail||res.statusText));
  return {http_status:res.status,response:data};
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
async function send(){
 const b=$("send"),text=command.value.trim();if(!text){feedback("พิมพ์คำสั่งก่อนส่ง","error");return}
 b.disabled=true;feedback("กำลังส่งคำสั่งและรอผลจาก Runtime…");
 try{
  const r=await request("/command",{scope_id:scope.value.trim()||"default",command:text});
  show(r);const mode=r.response.mode;
  feedback(mode==="dispatch"?(r.response.success?"คำสั่งทำงานสำเร็จ":"คำสั่งถูกประมวลผล แต่ route ไม่รายงานความสำเร็จ"):"Runtime ส่งผลกลับแล้ว","success");
 }catch(e){feedback(e.message,"error");show({status:"BLOCKED",error:e.message})}
 finally{b.disabled=false}
}
$("authorize").addEventListener("click",authorize);$("send").addEventListener("click",send);$("check").addEventListener("click",health);
command.addEventListener("keydown",e=>{if(e.key==="Enter"&&(e.metaKey||e.ctrlKey)){e.preventDefault();send()}});
document.querySelectorAll("[data-command]").forEach(b=>b.addEventListener("click",()=>{command.value=b.dataset.command;command.focus()}));
$("copy").addEventListener("click",async()=>{try{await navigator.clipboard.writeText(result.textContent);$("copy").textContent="คัดลอกแล้ว ✓"}catch{$("copy").textContent="คัดลอกไม่ได้"}});
$("install").addEventListener("click",async()=>{if(deferredInstallPrompt){deferredInstallPrompt.prompt();await deferredInstallPrompt.userChoice;deferredInstallPrompt=null;return} $("install-help").textContent="ติดตั้งบน iPhone/iPad: แตะปุ่มแชร์ใน Safari → “เพิ่มไปยังหน้าจอโฮม” → “เพิ่ม”"});
window.addEventListener("beforeinstallprompt",e=>{e.preventDefault();deferredInstallPrompt=e;$("install-help").textContent="พร้อมติดตั้ง: แตะ “เพิ่มหน้าจอหลัก”"});
if("serviceWorker" in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("./service-worker.js").catch(()=>{}));
handleOAuthCallback();
