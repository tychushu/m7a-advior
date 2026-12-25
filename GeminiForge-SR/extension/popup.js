const el=id=>document.getElementById(id);
const MODE_KEY="gfsr_mode";
const EXT_KB_KEY="gfsr_ext_kb";
const MODES={test:"收发测试",ask:"逐次确认",view:"仅观察",auto:"自动操作",advisor:"M7A 顾问"};
let tab,approval,isGemini=false,isExternalKbUrl=false;
function syncResumeState() {
  const mode=el("mode").value;
  // Advisor mode has no observe step to resume: M7A pushes the questions.
  el("resume").disabled=!isGemini || mode==="test" || mode==="advisor";
  el("advnote").hidden=mode!=="advisor";
  el("extkbwrap").hidden=mode!=="advisor";
  el("extkbwrap").style.display=mode==="advisor"?"flex":"none";
}
function formatStop(ls) {
  if (!ls) return "";
  const when=ls.at ? new Date(ls.at).toLocaleTimeString() : "";
  const mode=MODES[ls.mode] || ls.mode || "";
  const tool=ls.lastTool ? (" · "+ls.lastTool) : "";
  return `上次停止（${when} · ${mode} · ${ls.seq||0} 轮${tool}）：\n${ls.reason}`;
}
async function update(action="status") {
  const s=await chrome.runtime.sendMessage({action,tab,mode:el("mode").value,approval,externalKnowledge:!!el("extkb")?.checked});
  if (s.build!==chrome.runtime.getManifest().version) {
    el("start").disabled=true;
    el("resume").disabled=true;
    el("status").textContent="后台版本已过期，退出专用浏览器后重新启动";
    return;
  }
  const here=s.active && tab===s.tab;
  el("setup").hidden=!!s.active;
  el("stop").hidden=!s.active;
  el("approve").hidden=!(here && s.pending);
  approval=s.approval;
  el("status").textContent=!s.active?s.note:!here?"另一标签页正在使用":s.pending?"等待批准":
    s.busy?"本机执行中":("已连接 · "+(MODES[s.mode]||s.mode)+" · "+s.seq+" 轮");
  el("detail").textContent=here?(s.pending?JSON.stringify(s.pending,null,2):
    s.mode==="advisor"?"如有初始化草稿，请手动发送。就绪后由 M7A 发起决策请求。":
    "添加任务并手动发送。工具栏出现 ? 时在此核对操作。"):formatStop(s.lastStop);
}
(async()=>{
  const [t]=await chrome.tabs.query({active:true,currentWindow:true});
  tab=t?.id;
  isGemini=!!t?.url?.startsWith("https://gemini.google.com/");
  isExternalKbUrl=/^https:\/\/gemini\.google\.com\/(u\/\d+\/)?(notebook|gem)\b/i.test(t?.url || "");
  if (!isGemini) {
    el("start").disabled=true;
    el("start").textContent="请先打开网页版 Gemini";
  }
  try {
    const saved=await chrome.storage?.local?.get([MODE_KEY, EXT_KB_KEY]);
    if (saved?.[MODE_KEY] && MODES[saved[MODE_KEY]]) el("mode").value=saved[MODE_KEY];
    el("extkb").checked=isExternalKbUrl || saved?.[EXT_KB_KEY]!==false;
  } catch {
    el("extkb").checked=true;
  }
  syncResumeState();
  el("mode").onchange=()=>{
    syncResumeState();
    try { chrome.storage?.local?.set({[MODE_KEY]: el("mode").value}); } catch {}
  };
  el("extkb").onchange=()=>{
    try { chrome.storage?.local?.set({[EXT_KB_KEY]: !!el("extkb").checked}); } catch {}
  };
  for(const action of ["start","resume","stop","approve"]) el(action).onclick=()=>update(action);
  await update();
  setInterval(()=>update(),800);
})();

el("diag").onclick=async()=>{
  const info=el("info");
  info.textContent="正在检查";
  try {
    const d=await chrome.tabs.sendMessage(tab,{action:"diagnose"},{frameId:0});
    const host=await chrome.runtime.sendNativeMessage("local.geminiforge.starrail",
      {seq:1,tool:"sr_guide",args:{name:"rules"}});
    info.textContent="护栏读取 "+(host.ok && host.data?.length>0?"通过":"失败")+"\n"+JSON.stringify(d,null,2);
  } catch(e){info.textContent=e.message;}
};