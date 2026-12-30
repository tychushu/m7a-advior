// Tests for two-level Neon Medium selection and page-aware health probe wiring.
// Run: node tests/advisor_model_health_test.js
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const EXT = path.join(__dirname, "..", "extension");
let passed = 0;
async function test(name, fn) {
  try {
    await fn();
    passed++;
  } catch (err) {
    console.error("FAIL " + name + "\n  " + (err && err.stack || err));
    process.exitCode = 1;
  }
}

function makePort() {
  const port = {
    name: "sr-session", sent: [], listeners: [],
    postMessage(m) { port.sent.push(m); },
    onMessage: { addListener: f => port.listeners.push(f) },
    onDisconnect: { addListener() {} },
    disconnect() { port.disconnected = true; },
    page(m) { port.listeners.forEach(f => f(m)); },
  };
  return port;
}
function makeNative() {
  const n = {
    sent: [], listeners: [],
    postMessage(m) { n.sent.push(m); },
    onMessage: { addListener: f => n.listeners.push(f) },
    onDisconnect: { addListener() {} },
    disconnect() { n.disconnected = true; },
    host(m) { n.listeners.forEach(f => f(m)); },
  };
  return n;
}
function loadBackground() {
  let port, native;
  const listeners = [];
  const chrome = {
    action: { setBadgeText() {}, setBadgeBackgroundColor() {} },
    storage: { local: { set() {}, get(k, cb) { cb({}); } } },
    runtime: {
      getURL: p => "chrome-extension://test/" + p,
      getManifest: () => ({ version: "1.4.0" }),
      connectNative: () => native || (native = makeNative()),
      onMessage: { addListener: f => listeners.push(f) },
      lastError: null,
    },
    tabs: { connect: () => port || (port = makePort()) },
  };
  const sandbox = {
    chrome, crypto: { randomUUID: () => "id-" + Math.random() },
    setTimeout: () => 1, clearTimeout() {}, console, JSON, Date,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(EXT, "background.js"), "utf8"), sandbox);
  const url = "chrome-extension://test/popup.html";
  const call = m => { listeners.forEach(f => f(m, { url }, () => {})); };
  return {
    call, port: () => port, native: () => native,
    start: () => call({ action: "start", tab: 7, mode: "advisor" }),
  };
}

function loadAdvisorPage() {
  let connect, receive;
  const page = { sent: [], queries: [], attachments: [], stopButtons: [], clicks: 0 };
  const box = { querySelectorAll: s => s === "button" ? page.attachments : [] };
  const ed = page.editor = {
    innerText: "", closest: () => box, focus() {},
    replaceChildren(...nodes) { this.innerText = nodes.map(n => n.textContent || "").join("\n"); },
    dispatchEvent(e) {
      if (e.type === "geminiforge-insert") this.innerText = JSON.parse(e.detail).text;
      if (e.type === "geminiforge-clear") this.innerText = "";
      return false;
    },
  };
  const send = { getAttribute: () => null, click() { page.clicks++; page.queries.push({ innerText: ed.innerText }); ed.innerText = ""; } };
  const context = {
    window: { getSelection: () => ({ removeAllRanges() {}, addRange() {} }) },
    location: { pathname: "/app/original" },
    document: {
      querySelector: s => s === "rich-textarea .ql-editor" ? ed : s === "button.send-button" ? send : null,
      querySelectorAll: s => s.startsWith("user-query,") ? page.queries
        : s === "uploader-file-preview" ? page.attachments
        : s === "button" ? page.stopButtons : [],
      createElement: () => ({ dataset: {}, style: {}, textContent: "" }),
      documentElement: { append() {} },
      createRange: () => ({ selectNodeContents() {}, collapse() {} }),
    },
    chrome: { runtime: { onMessage: { addListener() {} }, onConnect: { addListener: f => { connect = f; } }, getURL: s => s } },
    CustomEvent: class { constructor(type, opts) { Object.assign(this, opts, { type }); } },
    InputEvent: class { constructor(type, opts) { Object.assign(this, opts, { type }); } },
    setTimeout: fn => queueMicrotask(fn), clearTimeout() {}, setInterval: () => 1, clearInterval() {},
    fetch: async url => ({ text: async () => url === "advisor.txt" ? "V4 {{SESSION_TIME}}" : "" }),
  };
  vm.runInNewContext(fs.readFileSync(path.join(EXT, "content.js"), "utf8"), context);
  connect({ name: "sr-session", onMessage: { addListener: f => { receive = f; } }, onDisconnect: { addListener() {} }, postMessage: m => page.sent.push(m) });
  page.receive = receive;
  return page;
}

function loadModelTools(initialFamily = "neon", initialThinking = "low", legacy = false) {
  const src = fs.readFileSync(path.join(EXT, "content.js"), "utf8");
  const start = src.indexOf("  function modelLabel(el)");
  const end = src.indexOf("  function sendButton()");
  assert.ok(start >= 0 && end > start, "model block found");
  const block = src.slice(start, end);
  const cap = s => s[0].toUpperCase() + s.slice(1);
  const state = {
    menuOpen: false, subOpen: false,
    family: initialFamily, thinking: initialThinking,
    buttonLabel: initialFamily === "neon"
      ? (initialThinking === "medium" ? "Neon Medium" : "Neon")
      : "Helium",
    itemClicks: {}, buttonClicks: 0,
  };
  function item(label, key, onClick) {
    return {
      innerText: label, disabled: false, title: "",
      getClientRects: () => [{ width: 10 }],
      getAttribute: () => null, closest: () => null,
      dispatchEvent() {},
      click() { state.itemClicks[key] = (state.itemClicks[key] || 0) + 1; onClick(); },
    };
  }
  function menuItems() {
    if (!state.menuOpen) return [];
    if (legacy) {
      return [
        item("Helium", "legacy_helium", () => { state.menuOpen = false; state.buttonLabel = "Helium"; }),
        item("Neon Medium", "legacy_medium", () => { state.menuOpen = false; state.buttonLabel = "Neon Medium"; }),
      ];
    }
    const list = [
      item("Auto\nAdapts to your needs", "auto", () => { state.menuOpen = false; state.family = "auto"; }),
      item("Everyday help\nHelium", "family_helium", () => { state.menuOpen = false; state.subOpen = false; state.family = "helium"; state.buttonLabel = "Helium"; }),
      item("Deeper analysis\nNeon", "family_neon", () => {
        state.menuOpen = false; state.subOpen = false; state.family = "neon";
        state.buttonLabel = state.thinking === "medium" ? "Neon Medium" : "Neon";
      }),
      item("Code & complex work\nCarbon", "carbon", () => { state.menuOpen = false; }),
      item("Thinking level\n" + cap(state.thinking), "thinking_row", () => { state.subOpen = !state.subOpen; }),
    ];
    if (state.subOpen) {
      for (const lvl of ["low", "medium", "high"]) {
        list.push(item(cap(lvl), "level_" + lvl, () => {
          state.thinking = lvl;
          state.menuOpen = false; state.subOpen = false;
          if (state.family === "neon") state.buttonLabel = lvl === "medium" ? "Neon Medium" : lvl === "high" ? "Neon High" : "Neon";
        }));
      }
    }
    return list;
  }
  const button = {
    innerText: "", disabled: false, title: "",
    getClientRects: () => [{ width: 10 }],
    getAttribute: () => null, closest: () => null,
    click() {
      state.buttonClicks++;
      state.menuOpen = !state.menuOpen;
      if (state.menuOpen) state.subOpen = false;
    },
  };
  Object.defineProperty(button, "innerText", { get: () => state.buttonLabel });
  const $$ = sel => sel.includes("menuitem") ? menuItems() : sel === "button, [role=\"button\"]" ? [button] : [];
  const sandbox = {
    $$, $: () => null,
    visibleControl: el => !!(el && el.getClientRects().length && !el.disabled),
    sleep: () => new Promise(r => setTimeout(r, 1)),
    MouseEvent: class { constructor(type, opts) { Object.assign(this, opts, { type }); } },
  };
  vm.createContext(sandbox);
  const selectNeon = vm.runInContext(block + "\nselectNeon;", sandbox);
  const currentModel = vm.runInContext("currentModel;", sandbox);
  return { selectNeon, currentModel, state };
}

(async () => {
  await test("background forwards health_probe to page and page_health to host without stopping session", () => {
    const bg = loadBackground();
    bg.start();
    const port = bg.port(), native = bg.native();
    native.host({ ok: true, status: "armed", seat: "g" });
    const before = port.sent.length;
    native.host({ kind: "health_probe", probe_id: "p-1" });
    assert.deepStrictEqual(JSON.parse(JSON.stringify(port.sent.slice(before))), [{ kind: "health_probe", probe_id: "p-1" }]);
    port.page({ kind: "page_health", probe_id: "p-1", page_ready: false, reason: "draft_setup" });
    const toolMsg = native.sent.at(-1);
    assert.strictEqual(toolMsg.tool, "page_health");
    assert.strictEqual(toolMsg.args.probe_id, "p-1");
    assert.strictEqual(toolMsg.args.page_ready, false);
    assert.strictEqual(toolMsg.args.reason, "draft_setup");
    native.host({ ok: true, status: "resolved" });
    assert.strictEqual(port.disconnected, undefined);
    assert.strictEqual(native.disconnected, undefined);
  });

  await test("content health_probe reports idle, setup draft, user draft and generating states", async () => {
    const p1 = loadAdvisorPage();
    await p1.receive({ kind: "health_probe", probe_id: "h1" });
    assert.deepStrictEqual(JSON.parse(JSON.stringify(p1.sent.at(-1))), { kind: "page_health", probe_id: "h1", page_ready: true, reason: "ok" });

    const p2 = loadAdvisorPage();
    p2.editor.innerText = "[SR-ADV-SETUP 2026-12-29] init draft";
    await p2.receive({ kind: "health_probe", probe_id: "h2" });
    assert.strictEqual(p2.sent.at(-1).page_ready, false);
    assert.strictEqual(p2.sent.at(-1).reason, "draft_setup");

    const p3 = loadAdvisorPage();
    p3.editor.innerText = "manual draft";
    await p3.receive({ kind: "health_probe", probe_id: "h3" });
    assert.strictEqual(p3.sent.at(-1).reason, "draft");

    const p4 = loadAdvisorPage();
    p4.stopButtons.push({ getAttribute: a => a === "aria-label" ? "Stop response" : null, offsetParent: {} });
    await p4.receive({ kind: "health_probe", probe_id: "h4" });
    assert.strictEqual(p4.sent.at(-1).reason, "generating");
  });

  await test("selectNeon opens Thinking level submenu from Neon/Low without re-clicking family", async () => {
    const m = loadModelTools("neon", "low");
    const ok = await m.selectNeon(() => true);
    assert.strictEqual(ok, true);
    assert.strictEqual(m.currentModel(), "neon medium");
    assert.strictEqual(m.state.itemClicks.family_neon || 0, 0);
    assert.strictEqual(m.state.itemClicks.thinking_row, 1);
    assert.strictEqual(m.state.itemClicks.level_medium, 1);
  });

  await test("selectNeon switches family from Helium to Neon before setting Medium", async () => {
    const m = loadModelTools("helium", "low");
    const ok = await m.selectNeon(() => true);
    assert.strictEqual(ok, true);
    assert.strictEqual(m.currentModel(), "neon medium");
    assert.strictEqual(m.state.itemClicks.family_neon, 1);
    assert.strictEqual(m.state.itemClicks.level_medium, 1);
  });

  await test("selectNeon supports legacy single-level Neon Medium item", async () => {
    const m = loadModelTools("neon", "low", true);
    m.state.buttonLabel = "Neon";
    const ok = await m.selectNeon(() => true);
    assert.strictEqual(ok, true);
    assert.strictEqual(m.currentModel(), "neon medium");
  });

  await test("selectNeon stops and returns false when safe() becomes false", async () => {
    const m = loadModelTools("neon", "low");
    let calls = 0;
    const ok = await m.selectNeon(() => ++calls < 3);
    assert.strictEqual(ok, false);
    assert.notStrictEqual(m.currentModel(), "neon medium");
  });
  if (!process.exitCode) console.log("advisor model & health: " + passed + " tests passed");
})();
