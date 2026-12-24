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

el("recover").onclick=async()=>{
  const info=el("info");
  info.textContent="正在只读检查运行态…";
  try {
    const ins=await chrome.runtime.sendNativeMessage("local.geminiforge.starrail",
      {seq:1,tool:"sr_recover",args:{action:"inspect"}});
    if (!ins?.ok) { info.textContent="检查失败："+(ins?.error||"unknown"); return; }
    const d=ins.data||{};
    const lines=[
      `对局：${d.match_id||"无"} · 节点：${d.node||"未知"}`,
      `游戏连接：${d.game_connection?.ok?"在线":"离线"} · 顾问连接：${d.advisor_connection?.connected?"在线":"离线"}`,
      `控制权：${d.control?.explicit_pause?"显式暂停（需人工交还）":(d.control?.state||"未知")}`,
      `未决项：${(d.pending_unknowns||[]).length} · 下一步：${d.next_step||"未知"}`,
    ];
    if (d.remaining_budget) lines.push(`剩余预算：${d.remaining_budget.remaining_budget}金`);
    if (d.last_confirmed_action) lines.push(`最近确认：${d.last_confirmed_action.semantic_target||d.last_confirmed_action.attempt_id}`);
    info.textContent=lines.join("\n");
    if (!d.control?.explicit_pause && d.next_step && d.next_step!=="edge_game_offline_start_or_attach_9222") {
      const rec=await chrome.runtime.sendNativeMessage("local.geminiforge.starrail",
        {seq:2,tool:"sr_recover",args:{action:"recover"}});
      info.textContent+="\n恢复结果："+(rec?.data?.status||rec?.error||"unknown")+" · "+(rec?.data?.reason||"");
    }
  } catch(e){info.textContent="恢复异常："+e.message;}
};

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