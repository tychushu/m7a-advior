// Regression tests for the advisor wiring in background.js / content.js.
//
// These exist because the three P0 bugs (arm reply killing the session, dropped
// `scene`, 90s timer) were invisible to the Python and Node suites: they live in
// the message passing between the host, the service worker and the page. Each
// test below drives the real background.js against a stub `chrome` API and a
// fake port, and asserts on the exact frames that cross each boundary.
//
// Run: node tests/advisor_wiring_test.js
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const SRC = path.join(__dirname, "..", "extension", "background.js");
let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
  } catch (err) {
    console.error("FAIL " + name + "\n  " + (err && err.stack || err));
    process.exitCode = 1;
  }
}

// --------------------------------------------------------------------- stubs
function makePort() {
  const port = {
    name: "sr-session",
    sent: [],
    listeners: [],
    disconnectListeners: [],
    postMessage(msg) { port.sent.push(msg); },
    onMessage: { addListener: (fn) => port.listeners.push(fn) },
    onDisconnect: { addListener: (fn) => port.disconnectListeners.push(fn) },
    disconnect() { port.disconnected = true; },
    // Deliver a message as the page would.
    page(msg) { port.listeners.forEach((fn) => fn(msg)); },
  };
  return port;
}

function makeNative() {
  const native = {
    sent: [],
    listeners: [],
    disconnectListeners: [],
    postMessage(msg) { native.sent.push(msg); },
    onMessage: { addListener: (fn) => native.listeners.push(fn) },
    onDisconnect: { addListener: (fn) => native.disconnectListeners.push(fn) },
    disconnect() { native.disconnected = true; },
    // Deliver a message as the host would.
    host(msg) { native.listeners.forEach((fn) => fn(msg)); },
  };
  return native;
}

function loadBackground() {
  let port, native;
  const storage = {};
  const listeners = [];
  const timers = [];
  const chrome = {
    action: { setBadgeText() {}, setBadgeBackgroundColor() {} },
    storage: { local: { set(o) { Object.assign(storage, o); }, get(k, cb) { cb(storage); } } },
    runtime: {
      getURL: (p) => "chrome-extension://test/" + p,
      getManifest: () => ({ version: "1.3.0" }),
      connectNative: () => { native = native || makeNative(); return native; },
      onMessage: { addListener: (fn) => listeners.push(fn) },
      lastError: null,
    },
    tabs: { connect: () => { port = port || makePort(); return port; } },
  };
  const sandbox = {
    chrome,
    crypto: { randomUUID: () => "uuid-" + Math.random().toString(16).slice(2) },
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    clearTimeout: () => {},
    console,
    JSON,
    Date,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(SRC, "utf8"), sandbox, { filename: "background.js" });
  // The popup is the only sender allowed to start a session.
  const popupUrl = "chrome-extension://test/popup.html";
  const call = (msg) => {
    let reply = null;
    listeners.forEach((fn) => fn(msg, { url: popupUrl }, (r) => { reply = r; }));
    return reply;
  };
  return {
    call, storage, timers,
    get port() { return port; },
    get native() { return native; },
    start(mode = "advisor") { return call({ action: "start", tab: 7, mode }); },
  };
}

// ---------------------------------------------------------------- P0-1 tests
test("P0-1: advise_arm reply is consumed, never sent to the page", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const port = bg.port, native = bg.native;
  assert.strictEqual(native.sent[0].tool, "advise_arm", "arm should be sent to the host");
  const before = port.sent.length;
  native.host({ ok: true, status: "armed", seat: "gfsr-1" });
  const after = port.sent.slice(before);
  const toolResults = after.filter((m) => m.kind === "result");
  assert.deepStrictEqual(toolResults, [],
    "the arm reply must not reach the page as a tool result (that tripped its draft guard)");
});

test("P0-1: advisor session survives the arm reply (still active)", () => {
  const bg = loadBackground();
  bg.start("advisor");
  bg.native.host({ ok: true, status: "armed" });
  const status = bg.call({ action: "status" });
  assert.ok(status.active, "session must stay active after arming, got: " + JSON.stringify(status));
  assert.strictEqual(status.mode, "advisor");
});

test("P0-1: failed arm stops the session with the host's reason", () => {
  const bg = loadBackground();
  bg.start("advisor");
  bg.native.host({ ok: false, status: "advisor", fallback: true, error: "顾问通道不可用" });
  const status = bg.call({ action: "status" });
  assert.ok(!status.active, "a failed arm must not leave a half-open session");
  assert.match(status.lastStop.reason, /顾问通道不可用/);
});

// ---------------------------------------------------------------- P0-2 tests
test("P0-2: pushed advise frame keeps `scene`", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const port = bg.port;
  bg.native.host({ ok: true, status: "armed" });
  bg.native.host({ kind: "advise", req_id: "req12345", scene: "shop_decision",
                   prompt: "买哪些", image: null });
  const pushed = port.sent.filter((m) => m.kind === "advise");
  assert.strictEqual(pushed.length, 1);
  assert.strictEqual(pushed[0].scene, "shop_decision",
    "dropping scene made the page lose the advisory round on the first answer");
  assert.strictEqual(pushed[0].req_id, "req12345");
});

test("P0-2: missing scene is forwarded as null, not undefined", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const port = bg.port;
  bg.native.host({ ok: true, status: "armed" });
  bg.native.host({ kind: "advise", req_id: "r2", prompt: "p", image: null });
  const pushed = port.sent.filter((m) => m.kind === "advise")[0];
  assert.strictEqual(pushed.scene, null);
});

test("P0-2: advise_result is forwarded to the host with its req_id", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const native = bg.native, port = bg.port;
  native.host({ ok: true, status: "armed" });
  native.host({ kind: "advise", req_id: "abc12345", scene: "choice_pick", prompt: "p", image: null });
  port.page({ kind: "advise_result", req_id: "abc12345",
              decision: { decision: "choice_pick", index: 2 } });
  const results = native.sent.filter((m) => m.tool === "advise_result");
  assert.strictEqual(results.length, 1);
  assert.deepStrictEqual(results[0].args.decision, { decision: "choice_pick", index: 2 });
});

test("P0-2: duplicate advise_result for the same req_id is not resent", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const native = bg.native, port = bg.port;
  native.host({ ok: true, status: "armed" });
  native.host({ kind: "advise", req_id: "dup00001", scene: "choice_pick", prompt: "p", image: null });
  port.page({ kind: "advise_result", req_id: "dup00001", decision: { decision: "choice_pick", index: 1 } });
  port.page({ kind: "advise_result", req_id: "dup00001", decision: { decision: "choice_pick", index: 1 } });
  const results = native.sent.filter((m) => m.tool === "advise_result");
  assert.strictEqual(results.length, 1);
  assert.strictEqual(new Set(native.sent.map((m) => m.seq)).size, native.sent.length,
    "every host frame must carry a unique seq");
});

// ---------------------------------------------------------------- P0-3 tests
test("P0-3: a reply restores the long advisor idle window", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const native = bg.native, port = bg.port;
  native.host({ ok: true, status: "armed" });
  bg.timers.length = 0;
  native.host({ kind: "advise", req_id: "t1", scene: "shop_decision", prompt: "p", image: null });
  const duringRequest = bg.timers.map((t) => t.ms);
  assert.ok(duringRequest.includes(200000), "per-request timer should be 200s, got " + duringRequest);
  bg.timers.length = 0;
  port.page({ kind: "advise_result", req_id: "t1", decision: { decision: "shop_decision", buy_slots: [1] } });
  const afterReply = bg.timers.map((t) => t.ms);
  assert.ok(afterReply.includes(3600000),
    "after a reply the session must wait 3600s, not stay on the 150s request timer; got " + afterReply);
  assert.ok(!afterReply.includes(150000), "the 150s timer must be replaced, not added to");
});

test("P0-3: session is still active after a completed decision", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const native = bg.native, port = bg.port;
  native.host({ ok: true, status: "armed" });
  native.host({ kind: "advise", req_id: "t2", scene: "shop_decision", prompt: "p", image: null });
  port.page({ kind: "advise_result", req_id: "t2", decision: { decision: "shop_decision", buy_slots: [1] } });
  native.host({ ok: true, status: "resolved" });
  assert.ok(bg.call({ action: "status" }).active);
});

// ------------------------------------------------------- isolation / safety
test("advisor mode never permits game input", () => {
  const bg = loadBackground();
  bg.start("advisor");
  const port = bg.port, native = bg.native;
  native.host({ ok: true, status: "armed" });
  const before = native.sent.length;
  // A reply that tries to drive the game must be refused outright.
  port.page({ kind: "call", turn: "x", call: { gf_tool: "sr_click", args: { x: 1, y: 2, frame: "f" } } });
  const forwarded = native.sent.slice(before).filter((m) => m.tool === "sr_click");
  assert.deepStrictEqual(forwarded, [], "advisor mode must not forward game input");
});

test("pull modes still work (no regression)", () => {
  const bg = loadBackground();
  bg.start("view");
  const port = bg.port, native = bg.native;
  assert.strictEqual(native.sent.length, 0, "view mode must not arm the advisor socket");
  const turn = port.sent.find((m) => m.kind === "start").turn;
  port.page({ kind: "call", turn, call: { gf_tool: "sr_observe", args: {} } });
  const sent = native.sent.filter((m) => m.tool === "sr_observe");
  assert.strictEqual(sent.length, 1, "read tool should still reach the host");
  native.host({ ok: true, status: "observed", frame: "abc", state: {}, image: "aGk=" });
  const results = port.sent.filter((m) => m.kind === "result");
  assert.strictEqual(results.length, 1, "tool results must still reach the page in pull mode");
});

// ------------------------------------------------------ content.js v3 wiring
function extractFunction(src, signature) {
  const start = src.indexOf(signature);
  assert.ok(start >= 0, "missing " + signature);
  let depth = 0;
  let i = src.indexOf("{", start);
  for (; i < src.length; i++) {
    const ch = src[i];
    if (ch === '"' || ch === "'" || ch === "`") {
      const q = ch;
      for (i++; i < src.length && src[i] !== q; i++) {
        if (src[i] === "\\") i++;
      }
    } else if (ch === "{") {
      depth++;
    } else if (ch === "}") {
      depth--;
      if (depth === 0) return src.slice(start, i + 1);
    }
  }
  throw new Error("unterminated " + signature);
}

function loadContentParseAdvice() {
  const contentSrc = fs.readFileSync(
    path.join(__dirname, "..", "extension", "content.js"), "utf8");
  const fnSrc = extractFunction(contentSrc, "function parseAdvice(");
  const api = require("../extension/advice.js");
  const sandbox = {
    window: { __gfParseAdvice: api },
    $: (sel, root) => (sel === "message-content" && root && root.__mc) || null,
    messageText: (body) => (body.textContent || "").trim(),
  };
  vm.createContext(sandbox);
  return vm.runInContext("(" + fnSrc + ")", sandbox, { filename: "content.js" });
}

function makeMessageNode(text) {
  const body = {
    textContent: text,
    innerText: text,
    querySelectorAll: () => [],
  };
  return {
    __mc: body,
    textContent: text,
    innerText: text,
    querySelectorAll: () => [],
  };
}

test("content.js accepts the R5a Gemini footer only at the end of a valid reply", () => {
  const parseAdvice = loadContentParseAdvice();
  const reply = { t: 34, ms: 0, rg: 30, ops: [{ fight: true }] };
  const json = JSON.stringify(reply);
  const footer = "Gemini is AI and can make mistakes.";
  const meta = { turn: 34, allowed: ["xp", "s", "mv", "swap", "fight", "use", "b", "rf"] };
  const parse = (text, overrides) => parseAdvice(makeMessageNode(text), "prep_plan", { ...meta, ...overrides });
  assert.deepStrictEqual(parse(json + footer), reply);
  assert.deepStrictEqual(parse(json + "\n\n" + footer), reply);
  assert.strictEqual(parse(json + footer, { turn: 35 }), null);
  assert.strictEqual(parse(json + footer, { allowed: ["xp"] }), null);
  for (const text of [json + "extra", footer + json, json + footer + "extra",
                      json + json + footer, json.slice(0, -1) + footer]) {
    assert.strictEqual(parse(text), null);
  }
});

test("content.js parseAdvice validates M7A V4 payloads with allowed, image requests, and forwards state", () => {
  const parseAdvice = loadContentParseAdvice();
  const reply = {
    t: 7, ms: 16, rg: 30,
    ops: [{ xp: 7 }, { mv: ["B1", "F2"] }, { rf: [4, "银狼"] }],
  };
  const node = makeMessageNode(JSON.stringify(reply));
  const got = parseAdvice(node, "prep_plan", { protocol: "v4", turn: 7, allowed: ["xp", "mv", "rf"] });
  const numericFight = makeMessageNode(JSON.stringify({...reply, ops: [{fight: 1}]}));
  assert.deepStrictEqual(parseAdvice(numericFight, "prep_plan", {turn: 7, allowed: ["fight"]}),
    {...reply, ops: [{fight: true}]});
  assert.strictEqual(parseAdvice(numericFight, "prep_plan", {turn: 7, allowed: ["rf"]}), null);
  assert.deepStrictEqual(got, reply, "v4 reply must parse via validateAdvice");
  assert.strictEqual(parseAdvice(node, "prep_plan", { protocol: "v4", turn: 8, allowed: ["xp", "mv", "rf"] }), null,
    "mismatched turn must be dropped");
  assert.strictEqual(parseAdvice(node, "prep_plan", { protocol: "v4", turn: 7, allowed: ["b"] }), null,
    "disallowed ops must be rejected");
  const imgReq = { t: 7, image: true };
  assert.deepStrictEqual(parseAdvice(makeMessageNode(JSON.stringify(imgReq)), "prep_plan", { protocol: "v4", turn: 7, allowed: ["b", "image"] }), imgReq);
  assert.strictEqual(parseAdvice(makeMessageNode(JSON.stringify(imgReq)), "prep_plan", { protocol: "v4", turn: 7, allowed: ["b"] }), null);
  const legacy = { v: 3, decision: "prep_plan", tag: "q9", candidate_set: "prep-w1",
    max_spend: 12, reserve_gold: 4, steps: [{ id: "s1" }], hold: [], reason: "old" };
  assert.strictEqual(parseAdvice(makeMessageNode(JSON.stringify(legacy)), "prep_plan", { protocol: "v4", turn: 7, allowed: ["b"] }), null,
    "legacy v3 payload must be rejected");

  const bg = loadBackground();
  bg.start("advisor");
  bg.native.host({ ok: true, status: "armed" });
  bg.native.host({
    kind: "advise",
    req_id: "r4turn7",
    scene: "prep_plan",
    prompt: "V4 prep_plan t=7",
    image: null,
    state: { allowed: ["b", "mv", "rf", "image"] },
    protocol: "v4",
    turn: 7,
    rotate_session: true,
  });
  const advMsg = bg.port.sent.find((m) => m.kind === "advise");
  assert.ok(advMsg);
  assert.strictEqual(advMsg.protocol, "v4");
  assert.strictEqual(advMsg.turn, 7);
  assert.ok(!("rotate_session" in advMsg));
  assert.deepStrictEqual(advMsg.state, { allowed: ["b", "mv", "rf", "image"] });
});

test("one armed tab handles 150 requests including legacy rotation flags", () => {
  const bg = loadBackground();
  bg.start();
  const { native, port } = bg;
  native.host({ ok: true, status: "armed" });
  for (let turn=1; turn<=150; turn++) {
    const epoch = Math.ceil(turn/50);
    const req = {kind:"advise", req_id:"r"+turn, session_epoch:epoch, turn,
      prompt:"prep_plan "+epoch+"-1", image:null};
    if (turn%3) req.rotate_session = turn%3 === 1;
    native.host(req);
    const m = port.sent.at(-1);
    assert.strictEqual(m.req_id, req.req_id);
    assert.ok(!("rotate_session" in m));
    port.page({kind:"advise_result",req_id:m.req_id,session_epoch:epoch,
      decision:{t:turn,ms:0,rg:0,ops:[]}});
    assert.strictEqual(native.sent.at(-1).args.session_epoch,epoch);
    native.host({ok:true,status:"resolved"});
  }
  assert.strictEqual(port.sent.filter(m=>m.kind==="start").length,1);
  assert.strictEqual(native.sent.filter(m=>m.tool==="advise_result").length,150);
  assert.strictEqual(bg.call({action:"status"}).tab,7);
  const content=fs.readFileSync(path.join(__dirname,"..","extension","content.js"),"utf8");
  assert.doesNotMatch(content,/rotate_session|rotateNotebookSession|findNotebookNewChatButton|新开对话初始化/);
});

test("cancel and late replies must match the active request and epoch", () => {
  const bg=loadBackground();
  bg.start();
  const {native,port}=bg;
  native.host({ok:true,status:"armed"});
  const req={kind:"advise",req_id:"r",session_epoch:8,prompt:"p",image:null};
  native.host(req);
  native.host({kind:"cancel",req_id:"r",session_epoch:7});
  assert.strictEqual(port.sent.at(-1).kind,"advise");
  native.host({kind:"cancel",req_id:"r",session_epoch:8});
  assert.strictEqual(port.sent.at(-1).kind,"cancel");
  native.host({...req,session_epoch:9});
  port.page({kind:"advise_result",req_id:"r",session_epoch:8,error:"late"});
  assert.strictEqual(native.sent.length,1);
  port.page({kind:"advise_result",req_id:"r",session_epoch:9,decision:{t:1}});
  assert.strictEqual(native.sent.at(-1).args.session_epoch,9);
});

test("externalKnowledge flag is forwarded by background.js and skips upload in content.js", () => {
  const bg = loadBackground();
  bg.call({ action: "start", tab: 7, mode: "advisor", externalKnowledge: true });
  const startMsg = bg.port.sent.find((m) => m.kind === "start");
  assert.ok(startMsg, "start message must be sent to page");
  assert.strictEqual(startMsg.externalKnowledge, true);

  const src = fs.readFileSync(path.join(__dirname, "..", "extension", "content.js"), "utf8");
  assert.ok(src.includes('const isExternalKnowledgePage=()=>/^\\/(u\\/\\d+\\/)?(notebook|gem)\\b/i.test(location.pathname);'));
  assert.ok(src.includes('(notebook|gem)\\/[^/]+$/i.test(url)'));
  assert.ok(src.includes('const skipKnowledge=msg.externalKnowledge!==false || isExternalKnowledgePage();'));
  assert.match(src, /if\s*\(!skipKnowledge\s*&&\s*knowledge\)/);
});

// Exercise real content.js without sending messages to a browser or a model.
function loadAdvisorPage() {
  let connect, receive;
  const page = {sent:[], queries:[], attachments:[], clicks:0, removed:0};
  page.model = {innerText:"Neon Medium",getClientRects:()=>[1],closest:()=>null,getAttribute:()=>null};
  page.options=[];
  page.replies=[];
  page.clock=100;
  page.tick=()=>{};
  const box = {querySelectorAll: s => s==="button" ? page.attachments : []};
  const ed = page.editor = {
    innerText:"", closest:()=>box, focus(){},
    replaceChildren(...nodes) {
      this.innerText = page.onReplaceChildren
        ? page.onReplaceChildren(nodes)
        : nodes.map(n=>n.textContent||"").join("\n");
    },
    dispatchEvent(e) {
      if (e.type==="geminiforge-insert") {
        const detail = JSON.parse(e.detail).text;
        this.innerText = page.onInsert ? page.onInsert(detail) : detail;
      }
      if (e.type==="geminiforge-clear") this.innerText="";
      return false;
    },
  };
  const send = {getAttribute:()=>null, click() {
    page.clicks++;
    if (page.onClick) return page.onClick();
    page.queries.push({innerText:ed.innerText});
    ed.innerText="";
  }};
  const context = {
    Date:class extends Date {static now(){ return page.clock; }},
    window:{__gfParseAdvice:require("../extension/advice.js"),getSelection:()=>({removeAllRanges(){},addRange(){}})},
    location:{pathname:"/app/original"},
    document:{
      querySelector:s=>s==="[data-chat-scrollport]"?page.virtual:s==="rich-textarea .ql-editor"?ed:s==="button.send-button"?send:null,
      querySelectorAll:s=>s.includes("latest-turn-exchange")?(page.virtual?[page.virtual]:[]):s.includes("bard-mode-menu-button")?(page.virtual?[page.model]:[]):s.startsWith("button,")?[page.model]:s.startsWith('[role="menuitem"]')?page.options:s.startsWith("user-query,")?page.queries:s.startsWith("model-response,")?page.replies:s==="uploader-file-preview"?page.attachments:[],
      createElement:()=>({dataset:{},style:{},textContent:""}), documentElement:{append(node){page.notice=node;}},
      createRange:()=>({selectNodeContents(){},collapse(){}}),
    },
    chrome:{runtime:{onMessage:{addListener(){}},onConnect:{addListener:f=>{connect=f;}},getURL:s=>s}},
    CustomEvent:class {constructor(type,opts){Object.assign(this,opts,{type});}},
    InputEvent:class {constructor(type,opts){Object.assign(this,opts,{type});}},
    setTimeout:fn=>queueMicrotask(fn), clearTimeout(){}, setInterval:fn=>{page.tick=fn;return 1;}, clearInterval(){},
    fetch:async url=>({text:async()=>url==="advisor.txt"?"V4 {{SESSION_TIME}}":""}),
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname,"..","extension","content.js"),"utf8"), context);
  connect({name:"sr-session",onMessage:{addListener:f=>{receive=f;}},onDisconnect:{addListener(){}},
    postMessage:m=>page.sent.push(m)});
  page.receive=receive;
  page.attach=()=>page.attachments.push({ariaLabel:"Remove file",closest:()=>({innerText:"my file"}),
    click:()=>page.removed++});
  return page;
}

async function testContent() {
  const ask = {kind:"advise",req_id:"r1",session_epoch:8,prompt:"prep",rotate_session:true};
  const cancel = {kind:"cancel",req_id:"r1",session_epoch:8};
  {
    const p=loadAdvisorPage();
    p.model.innerText="Helium";
    p.model.click=()=>{p.options=[{...p.model,innerText:"Neon",click:()=>{
      p.options=[{...p.model,innerText:"Medium",click:()=>{p.model.innerText="Neon Medium";}}];
    }}];};
    await p.receive(ask);
    assert.strictEqual(p.clicks,1);
    assert.strictEqual(p.model.innerText,"Neon Medium");
    passed++;
  }
  for (const outcome of ["ok","low","helium","wrong","generating","badcraft"]) {
    const p=loadAdvisorPage();
    p.model.innerText="Neon";
    p.model.getAttribute=k=>k==="aria-label"?"Selected model: Neon Medium":null;
    const q={textContent:"[SR-ADV-"+"a".repeat(32)+"] V4货币战争备战 t=976。"};
    const body=makeMessageNode('{"t":976,"ms":0,"rg":0,"ops":[]}');
    let id="previous", settled=true;
    body.getAttribute=()=>id;
    body.cloneNode=()=>body;
    body.querySelector=()=>null;
    q.querySelector=()=>q;
    q.nextElementSibling={querySelector:()=>body,getAttribute:k=>k==="data-test-id"?"model-response":settled?"settled":"streaming"};
    p.virtual={querySelector:()=>q};
    p.queries.push(q);
    await p.receive({kind:"start",mode:"advisor",externalKnowledge:true});
    assert.strictEqual(p.editor.innerText,"");
    await p.receive({...ask,turn:977,state:{allowed:["rf","craft"]}});
    assert.strictEqual(p.clicks,1);
    // Same virtual sections, new content, and unrelated rows loaded by scrolling.
    p.queries.push({}, {});
    q.textContent=outcome==="wrong"?"[SR-ADV-other] prep":"[SR-ADV-r1] prep";
    body.textContent=body.innerText='{"t":977,"ms":2,"rg":0,"ops":[{"rf":[1]}]}';
    if (outcome==="badcraft") body.textContent=body.innerText=JSON.stringify({t:977,ms:0,rg:0,ops:[{craft:["甲","乙"]}]});
    id="new"; settled=outcome!=="generating";
    if (outcome==="low") p.model.getAttribute=()=>"Selected model: Neon Low";
    if (outcome==="helium") {p.model.innerText="Helium";p.model.getAttribute=()=>null;}
    p.tick(); p.clock+=1500; p.tick();
    if (["wrong","generating"].includes(outcome)) assert.strictEqual(p.sent.length,0);
    else if (outcome==="badcraft") {
      assert.strictEqual(p.sent.at(-1).error,"advisor_format:craft_target:0");
      assert.strictEqual(p.sent.at(-1).model,"neon_medium");
      assert.ok(!p.sent.at(-1).decision);
    }
    else if (outcome==="helium") assert.strictEqual(p.sent.at(-1).error,"advisor_model_changed");
    else {
      assert.strictEqual(p.sent.at(-1).model,outcome==="ok"?"neon_medium":"neon_medium_submit_only");
      assert.strictEqual(p.sent.at(-1).decision.t,977);
    }
    passed++;
  }
  for (const drift of [false,true]) {
    const p=loadAdvisorPage();
    await p.receive({kind:"start",mode:"advisor",externalKnowledge:true});
    p.editor.innerText="";
    await p.receive({...ask,turn:7,state:{allowed:["rf"]}});
    p.queries.at(-1).textContent=p.queries.at(-1).innerText;
    const text=JSON.stringify({t:7,ms:6,rg:2,ops:[{rf:[3,"甲"]}]});
    p.replies.push({innerText:text,textContent:text,querySelector:()=>null,querySelectorAll:()=>[],
                    cloneNode(){return this;}});
    if (drift) p.model.innerText="Helium";
    p.tick();
    p.model.innerText="Neon Medium";
    p.clock+=1500;
    p.tick();
    const result=p.sent.at(-1);
    if (drift) {
      assert.strictEqual(result.error,"advisor_model_changed");
      assert.ok(!result.decision);
    } else {
      assert.strictEqual(result.model,"neon_medium");
      assert.strictEqual(result.decision.ops[0].rf[0],3);
    }
    passed++;
  }
  for (const scenario of ["select","missing","disabled","cancel","drift","ambiguous","unknown"]) {
    const p=loadAdvisorPage();
    p.model.innerText=scenario==="unknown"?"Other":"Helium";
    let selected=0;
    p.model.click=()=>{
      if (scenario==="cancel") p.receive(cancel);
      const option={...p.model,innerText:"Neon Medium",disabled:scenario==="disabled",
        click:()=>{selected++;p.model.innerText="Neon Medium";}};
      p.options=scenario==="missing"?[]:scenario==="ambiguous"?[option,option]:[option];
    };
    if (scenario==="drift") p.onInsert=text=>{p.model.innerText="Helium";return text;};
    await p.receive(ask);
    assert.strictEqual(selected,["select","drift"].includes(scenario)?1:0);
    assert.strictEqual(p.clicks,scenario==="select"?1:0);
    if (scenario==="cancel") assert.deepStrictEqual(p.sent,[]);
    else if (scenario!=="select") assert.strictEqual(p.sent.at(-1).error,
      scenario==="drift"?"advisor_model_changed":"advisor_model_unavailable");
    passed++;
  }
  for (const edit of [false,true]) {
    const page=loadAdvisorPage();
    const pending=page.receive(ask);
    assert.strictEqual(page.editor.innerText,"[SR-ADV-r1] prep");
    if (edit) page.editor.innerText+=" user edit";
    await page.receive(cancel);
    await pending;
    assert.strictEqual(page.editor.innerText,edit?"[SR-ADV-r1] prep user edit":"");
    assert.strictEqual(page.clicks,0);
    assert.deepStrictEqual(page.sent,[]);
    passed++;
  }
  // live-12: the editor is still populated after the virtual list recycles rows.
  for (const mode of ["cancel","stale","edited","partial","attachment","new","sent","missing"]) {
    const p=loadAdvisorPage();
    await p.receive({kind:"start",mode:"advisor",externalKnowledge:true});
    p.editor.innerText="";
    let id="turn1212";
    const body={getAttribute:()=>id};
    const q={textContent:"[SR-ADV-old] t=1212",querySelector:()=>q,
      nextElementSibling:{querySelector:()=>body,getAttribute:k=>k==="data-test-id"?"model-response":"settled"}};
    p.virtual={querySelector:()=>q};
    p.queries.push(q);
    p.onInsert=t=>t.replace(" prep","  prep");
    p.onClick=()=>{
      p.queries.unshift({innerText:"older"});
      if (mode==="edited") p.editor.innerText+=" ";
      if (mode==="partial") p.editor.innerText=p.editor.innerText.slice(0,-1);
      if (mode==="attachment") p.attach();
      if (mode==="new") id="turn1213";
      if (mode==="sent") p.queries.push({innerText:"[SR-ADV-r1] prep"});
      if (mode==="missing") p.virtual=null;
    };
    await p.receive(ask);
    assert.strictEqual(p.clicks,1);
    if (mode==="stale") { p.clock+=190000; p.tick(); }
    else await p.receive(cancel);
    const clean=mode==="cancel" || mode==="stale";
    assert.strictEqual(p.editor.innerText==="",clean,mode);
    await p.receive({kind:"health_probe",probe_id:"probe"});
    assert.strictEqual(p.sent.at(-1).page_ready,clean,mode);
    assert.strictEqual(p.removed,0);
    passed++;
  }
  // The send button can ignore the first click. A cancel in that window
  // must stop retries without leaving a stale draft that blocks the next turn.
  for (const edit of [false,true]) {
    const p=loadAdvisorPage();
    p.onClick=()=>{
      if (edit) p.editor.innerText+=" user edit";
      queueMicrotask(()=>p.receive(cancel));
    };
    await p.receive(ask);
    assert.strictEqual(p.clicks,1);
    assert.strictEqual(p.editor.innerText,edit?"[SR-ADV-r1] prep user edit":"");
    p.onClick=null;
    await p.receive({...ask,req_id:"r2"});
    assert.strictEqual(p.clicks,edit?1:2);
    if (edit) assert.strictEqual(p.sent.at(-1).error,"advisor_not_ready");
    else assert.strictEqual(p.queries[0].innerText,"[SR-ADV-r2] prep");
    passed++;
  }
  const page=loadAdvisorPage();
  const pending=page.receive(ask);
  await page.receive({...cancel,session_epoch:7});
  await pending;
  assert.strictEqual(page.clicks,1);
  page.attach();
  await page.receive(cancel);
  await page.receive({...ask,req_id:"r2"});
  assert.strictEqual(page.removed,0);
  assert.strictEqual(page.sent.at(-1).error,"advisor_not_ready");
  assert.strictEqual(page.clicks,1);
  passed++;

  for (const [externalKnowledge,previous,skip] of [[true,"V4",true],[false,"V4",false],[true,"V3",false]]) {
    const p=loadAdvisorPage();
    p.queries.push({innerText:"[SR-ADV-SETUP 2026-12-22 07:10] "+previous+" 2026-12-22 07:10 本对话已挂载 Notebook 外部知识库"});
    await p.receive({kind:"start",mode:"advisor",externalKnowledge});
    assert.strictEqual(p.editor.innerText.startsWith("[SR-ADV-SETUP "),!skip);
    assert.deepStrictEqual(p.sent,[]);
    assert.strictEqual(p.clicks,0);
    if (!skip) {
      const draft=p.editor.innerText;
      assert.match(draft,/仅本条初始化消息回复「顾问就绪」/);
      assert.match(p.notice.textContent,/手动发送初始化草稿/);
      assert.doesNotMatch(p.notice.textContent,/已就绪/);
      await p.receive(ask);
      assert.match(p.notice.textContent,/初始化草稿尚未发送/);
      assert.strictEqual(p.clicks,0);
      assert.strictEqual(p.editor.innerText,draft);
      assert.strictEqual(p.sent.at(-1).error,"advisor_not_ready");
    }
    passed++;
  }

  // R7f: Quill dropping Line 1 before '\n' recovers cleanly via DOM insert fallback.
  {
    const p=loadAdvisorPage();
    const prompt='V4货币战争备战 t=96。观测（全量）\n{"stage":"3-4","gold":83}';
    const expected="[SR-ADV-r96] "+prompt;
    p.onInsert=text=>text.split("\n").slice(1).join("\n");
    await p.receive({kind:"advise",req_id:"r96",session_epoch:8,prompt});
    assert.strictEqual(p.clicks,1);
    assert.strictEqual(p.queries[0].innerText,expected);
    assert.strictEqual(p.editor.innerText,"");
    passed++;
  }
  // If DOM fallback also leaves a truncated suffix of our own draft, clear it before reporting failure.
  {
    const p=loadAdvisorPage();
    const prompt='V4货币战争备战 t=96。观测（全量）\n{"stage":"3-4","gold":83}';
    p.onInsert=text=>text.split("\n").slice(1).join("\n");
    p.onReplaceChildren=nodes=>nodes.slice(1).map(n=>n.textContent||"").join("\n");
    await p.receive({kind:"advise",req_id:"r96b",session_epoch:8,prompt});
    assert.strictEqual(p.clicks,0);
    assert.strictEqual(p.editor.innerText,"");
    assert.strictEqual(p.sent.at(-1).error,"advisor_send_failed");
    passed++;
  }
}
testContent().then(()=>console.log("advisor wiring: "+passed+" tests passed"))
  .catch(err=>{console.error(err);process.exitCode=1;});
