const $=id=>document.getElementById(id);
const api=$("api"),token=$("token"),scope=$("scope"),command=$("command"),result=$("result"),message=$("message");
let deferredInstallPrompt=null;
function base(){const raw=api.value.trim().replace(/\\/+$/,"");const u=new URL(raw);if(u.protocol!=="https:")throw new Error("Runtime URL ต้องเป็น HTTPS");return raw}
function show(data){result.textContent=JSON.stringify(data,null,2)}
function feedback(text,kind=""){message.textContent=text;message.className="message "+kind}
async function request(path,body){
  const key=token.value.trim();if(!key)throw new Error("กรุณาใส่ Operator Bearer Token ก่อน");
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
  try{
    const res=await fetch(base()+path,{method:body?"POST":"GET",signal:controller.signal,headers:{"Authorization":"Bearer "+key,"Accept":"application/json",...(body?{"Content-Type":"application/json"}:{})},...(body?{body:JSON.stringify(body)}:{})});
    const data=await res.json().catch(()=>({detail:"Runtime returned a non-JSON response"}));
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
  }catch(e){
    $("health").textContent="เชื่อมต่อไม่สำเร็จ";$("dot").style.background="var(--red)";
    feedback(e.message,"error");show({status:"health_check_failed",error:e.message});
  }finally{b.disabled=false}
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
$("send").addEventListener("click",send);$("check").addEventListener("click",health);
command.addEventListener("keydown",e=>{if(e.key==="Enter"&&(e.metaKey||e.ctrlKey)){e.preventDefault();send()}});
document.querySelectorAll("[data-command]").forEach(b=>b.addEventListener("click",()=>{command.value=b.dataset.command;command.focus()}));
$("copy").addEventListener("click",async()=>{try{await navigator.clipboard.writeText(result.textContent);$("copy").textContent="คัดลอกแล้ว ✓"}catch{$("copy").textContent="คัดลอกไม่ได้"}});
$("install").addEventListener("click",async()=>{
  if(deferredInstallPrompt){deferredInstallPrompt.prompt();await deferredInstallPrompt.userChoice;deferredInstallPrompt=null;return}
  $("install-help").textContent="ติดตั้งบน iPhone/iPad: แตะปุ่มแชร์ (สี่เหลี่ยมมีลูกศรขึ้น) ใน Safari → เลือก “เพิ่มไปยังหน้าจอโฮม” → แตะ “เพิ่ม”";
});
window.addEventListener("beforeinstallprompt",e=>{e.preventDefault();deferredInstallPrompt=e;$("install-help").textContent="พร้อมติดตั้ง: แตะ “เพิ่มหน้าจอหลัก”"});
if("serviceWorker" in navigator){window.addEventListener("load",()=>navigator.serviceWorker.register("./service-worker.js").catch(()=>{}))}
