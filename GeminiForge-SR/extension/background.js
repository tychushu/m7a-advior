// Session lives only while the explicitly armed Gemini document stays connected.
const BUILD = "1.4.4";
const HOST = "local.geminiforge.starrail";
const STOP_KEY = "gfsr_last_stop";
const read = new Set(["sr_observe","sr_battle","sr_wait","sr_lookup","sr_guide"]);
const input = new Set(["sr_action","sr_click","sr_drag","sr_move","sr_key"]);
// Modes. `advisor` is the push (M7A -> Gemini) mode: it never grants game input,
// so an advisor session cannot click, buy or settle anything by construction.
const MODES = ["view","ask","auto","test","advisor"];
let active = null, note = "未连接", lastStop = null;
function badge(text) {
  chrome.action.setBadgeBackgroundColor({color: text==="?" ? "#b54213" : "#16655c"});
  chrome.action.setBadgeText({text});
}
function stop(s, reason) {
  if (!s || s !== active) return;
  active = null;
  clearTimeout(s.timer);
  note = reason;
  lastStop = {
    reason,
    seq: s.seq,
    mode: s.mode,
    tab: s.tab,
    lastTool: s.lastTool || null,
    at: Date.now()
  };
  try { chrome.storage?.local?.set({[STOP_KEY]: lastStop}); } catch {}
  badge("");
  try { s.page.postMessage({kind:"stop",reason}); } catch {}
  try { s.page.disconnect(); } catch {}
  try { s.native.disconnect(); } catch {}
}
function expire(s, seconds=105) {
  clearTimeout(s.timer);
  s.timer = setTimeout(()=>stop(s,"已超时，结果未确认；重新观察"),seconds*1000);
}
function execute(s, call) {
  if (active !== s || s.busy) return;
  s.pending = null;
  s.busy = true;
  s.lastTool = call.gf_tool;
  expire(s,75);
  badge("…");
  s.native.postMessage({seq:++s.seq,tool:call.gf_tool,args:call.args});
}
function onPage(s,m) {
  if (active !== s) return;
  if (m.kind==="heartbeat") {
    if (!s.busy && !s.pending && Date.now() - s.turnStarted < 300000) expire(s,120);
    return;
  }
  // The page answered one pushed advise request. A reply for an unknown or
  // already-expired request is dropped silently: M7A has moved on already.
  if (m.kind==="advise_result") {
    if (s.mode!=="advisor" || !s.handedTo || s.handedTo!==m.req_id ||
        (m.session_epoch??0)!==s.epoch) return;
    s.handedTo=null;
    if (typeof m.rounds==="number") s.rounds=m.rounds;
    // Back to the long advisor idle window. Leaving the 90s per-request timer
    // armed killed the session whenever M7A sat in a battle for over a minute.
    badge("ADV");
    expire(s, 3600);
    s.native.postMessage({seq:++s.seq,tool:"advise_result",
      args:{req_id:m.req_id,session_epoch:s.epoch,decision:m.decision,error:m.error,...(m.model?{model:m.model}:{})}});
    return;
  }
  if (m.kind==="page_health") {
    if (s.mode!=="advisor") return;
    s.native.postMessage({seq:++s.seq,tool:"page_health",
      args:{probe_id:String(m.probe_id||""),page_ready:!!m.page_ready,reason:String(m.reason||"ok").slice(0,32)}});
    return;
  }
  if (m.kind==="stop") return stop(s,m.reason || "会话结束或已暂停，请检查页面");
  if (m.kind==="error") return stop(s,m.reason || "传图或对话异常，未重试");
  if (m.kind!=="call" || s.busy || s.pending || m.turn!==s.turn || s.seq>=200)
    return stop(s,"请求重复或达到轮数上限");
  const call=m.call;
  const permitted = s.mode==="advisor" ? false :
    s.mode==="test" ? s.seq===0 && call?.gf_tool==="sr_test" :
    read.has(call?.gf_tool) || input.has(call?.gf_tool);
  if (!permitted ||
      JSON.stringify(call).length>1024) return stop(s,"工具不在许可范围");
  s.turn = null;
  if (input.has(call.gf_tool)) {
    if (!s.frame || call.args?.frame!==s.frame || s.mode==="view")
      return stop(s,"无输入权限或画面码不符，未执行");
    s.frame = null;
    if (s.mode==="ask") {
      s.pending=call;
      s.approval=crypto.randomUUID();
      badge("?");
      expire(s,55);
      s.page.postMessage({kind:"pending"});
      return;
    }
  }
  execute(s,call);
}
// One pushed advise request from the host. Forwarded to the page, which owns
// the screenshot upload and the JSON parsing; the answer comes back as
// `advise_result` above and is handed to the host for the waiting M7A call.
function advise(s, m) {
  if (!s || s !== active || s.mode!=="advisor") return;
  if (typeof m.req_id!=="string" || m.req_id.length>64 || s.handedTo===m.req_id) return;
  if (typeof m.prompt!=="string" || !m.prompt || m.prompt.length>4000) return;
  if (m.image!==null && typeof m.image!=="string") return;
  const epoch=Number.isInteger(m.session_epoch) ? m.session_epoch : 0;
  if (s.handedTo) {
    s.native.postMessage({seq:++s.seq,tool:"advise_result",
      args:{req_id:m.req_id,session_epoch:epoch,error:"advisor_busy"}});
    return;
  }
  s.handedTo = m.req_id;
  s.epoch = epoch;
  s.lastTool = "advise";
  // The bridge enforces the real deadline; this only clears the badge if the
  // page never answers at all.
  expire(s, 200);
  badge("ADV");
  // `scene` must travel with the request: without it the page cannot tell an
  // advisory round from a pull-mode one and the first answer is thrown away.
  const fwd = {kind:"advise", req_id:m.req_id, prompt:m.prompt,
               image:m.image??null, scene:m.scene??null};
  if (m.protocol) fwd.protocol = m.protocol;
  if (m.intent) fwd.intent = m.intent;
  if (m.tag) fwd.tag = m.tag;
  if (m.state && typeof m.state === "object" && !Array.isArray(m.state)) fwd.state = m.state;
  if (Number.isInteger(m.turn)) fwd.turn = m.turn;
  if (typeof m.deadline_ms==="number") fwd.deadline_ms = m.deadline_ms;
  fwd.session_epoch = epoch;
  s.page.postMessage(fwd);
}
function begin(tab,mode,resume=false,opts={}) {
  if (active || !MODES.includes(mode) || !Number.isInteger(tab)) return;
  if (resume && mode==="test") return;
  const externalKnowledge=Boolean(opts && opts.externalKnowledge);
  const page=chrome.tabs.connect(tab,{name:"sr-session",frameId:0});
  const native=chrome.runtime.connectNative(HOST);
  const s=active={tab,mode,native,page,seq:0,turn:crypto.randomUUID(),frame:null,refusals:0,lastTool:null,resuming:!!resume,turnStarted:Date.now(),handedTo:null,rounds:0,armPending:false};
  badge(mode==="advisor" ? "ADV" : "SR");
  // Advisor mode has no idle expiry: M7A may sit in a battle for minutes. The
  // per-request deadline lives in the bridge instead of this timer.
  expire(s, mode==="advisor" ? 3600 : 180);
  page.onDisconnect.addListener(()=>{void chrome.runtime.lastError; stop(s,"页面已断开");});
  native.onDisconnect.addListener(()=>{
    const msg=chrome.runtime.lastError?.message;
    stop(s,msg || "本机服务已断开，请核对安装");
  });
  page.onMessage.addListener(m=>onPage(s,m));
  native.onMessage.addListener(result=>{
    if (active!==s) return;
    // A pushed advise task: no round of the pull protocol was consumed.
    if (result && result.kind==="advise") return advise(s,result);
    if (result && result.kind==="health_probe") {
      if (s.mode==="advisor" && typeof result.probe_id==="string" && result.probe_id.length<=32)
        page.postMessage({kind:"health_probe",probe_id:result.probe_id});
      return;
    }
    if (result?.kind==="cancel" && s.mode==="advisor") {
      if (!s.handedTo || result.req_id!==s.handedTo || result.session_epoch!==s.epoch) return;
      s.handedTo=null;
      expire(s,3600);
      page.postMessage({kind:"cancel",req_id:result.req_id,session_epoch:s.epoch});
      return;
    }
    // Advisor control replies (arm/stop/result) are host bookkeeping, not tool
    // results. Forwarding them to the page used to trip its "existing draft"
    // guard and kill the session ~50ms after connecting.
    if (s.mode==="advisor" && result && !("frame" in result) && !("image" in result) &&
        (result.status==="armed" || result.status==="disarmed" ||
         result.status==="resolved" || result.status==="stale" || result.fallback)) {
      if (s.armPending) {
        s.armPending=false; s.busy=false;
        if (!result.ok) return stop(s, result.error || "顾问模式建立失败，请检查本机服务");
        badge("ADV");
        expire(s, 3600);
        return;
      }
      // An advise_result receipt: only a real failure is worth ending the session.
      if (!result.ok) return stop(s, result.error || "顾问回执失败");
      return;
    }
    if (!s.busy) return;
    s.busy=false;
    if (result.ok) {
      s.refusals=0;
    } else if (result.status==="refused") {
      s.refusals=(s.refusals||0)+1;
      if (s.refusals>=3)
        return stop(s,"连续拒绝 3 次："+(result.error || "请检查页面"));
    } else {
      return stop(s,result.error || "请求失败，结果未确认，请重新观察");
    }
    s.turn=crypto.randomUUID();
    s.turnStarted=Date.now();
    if (!result.ok) s.frame=null;
    if (result.frame) s.frame=result.frame;
    const resumed=!!s.resuming;
    s.resuming=false;
    badge(s.mode==="advisor" ? "ADV" : "SR");
    expire(s, s.mode==="advisor" ? 3600 : 180);
    page.postMessage({kind:"result",result,turn:s.turn,seq:s.seq,resumed});
  });
  if (mode==="advisor") {
    // Arm the Unix socket only now: while no advisor session exists there is
    // no local endpoint advertising itself at all (plan §7.2).
    s.busy=true;
    s.armPending=true;
    s.native.postMessage({seq:++s.seq,tool:"advise_arm",args:{model_guard:"neon_medium"}});
  }
  page.postMessage({kind:resume?"resume":"start",turn:s.turn,mode,externalKnowledge});
}
// Only the extension popup can grant input privileges.
chrome.runtime.onMessage.addListener((m, sender, respond)=>{
  if (sender.url!==chrome.runtime.getURL("popup.html")) return;
  if (m.action==="start") begin(m.tab,m.mode,false,{externalKnowledge:!!m.externalKnowledge});
  if (m.action==="resume") begin(m.tab,m.mode,true);
  if (m.action==="stop") stop(active,"已停止并断开本机服务");
  if (m.action==="approve" && active?.pending && active.tab===m.tab && active.approval===m.approval)
    execute(active,active.pending);
  const reply=()=>respond({build:BUILD,...(active ? {active:true,tab:active.tab,mode:active.mode,seq:active.seq,
    rounds:active.rounds,pending:active.pending,approval:active.approval,busy:active.busy} : {
      note: (note==="未连接" && lastStop?.reason) ? lastStop.reason : note,
      lastStop
    })});
  if (!active && !lastStop && chrome.storage?.local) {
    chrome.storage.local.get(STOP_KEY, data=>{
      if (data?.[STOP_KEY]) lastStop=data[STOP_KEY];
      reply();
    });
    return true;
  }
  reply();
});
