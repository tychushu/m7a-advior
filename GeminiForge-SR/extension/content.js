// GeminiForge SR. Quill, selectors and JPEG uploader adapted from Fluxenith/GeminiForge (MIT).
(() => {
  if (window.__gfSR) return;
  window.__gfSR = true;
  const $ = (s,root=document)=>root.querySelector(s), $$ = s=>Array.from(document.querySelectorAll(s));
  const sleep=ms=>new Promise(r=>setTimeout(r,ms));
  const t=k=>({noEditor:"未找到输入框",consent:"请先手动同意图片上传",noUpload:"未找到上传按钮",
    noImageInput:"未找到图片选择器",missingImage:"图片上传未确认"})[k] || k;
  async function waitFor(fn, timeout = 5000, every = 150) {
    const end = Date.now() + timeout;
    for (;;) {
      const v = fn();
      if (v) return v;
      if (Date.now() >= end) return null; // checked once more after a sleep that ran late
      await sleep(every);
    }
  }

  // ------------------------------------------------------------ Gemini page
  const editor = () => $('[data-test-id="prompt-input"][contenteditable="true"]') || $("rich-textarea .ql-editor")
    || $('div[contenteditable="true"][role="textbox"]')
    || $('rich-textarea div[contenteditable="true"]');
  const queriesOnPage = () => $$('user-query, section.user-query, section[data-testid="user-query"], section[data-test-id="user-query"], section[data-message-author-role="user-query"]');
  const responses = () => $$('model-response, section.model-response, section[data-testid="model-response"], section[data-test-id="model-response"], section[data-message-author-role="model-response"]');
  // A virtual list recycles sections. Only accept the latest matched request/reply pair.
  function latestExchange() {
    const latest=$$('[data-testid="latest-turn-exchange"]');
    if (latest.length!==1) return null;
    const q=latest[0].querySelector('section[data-test-id="user-query"]');
    const r=q?.nextElementSibling;
    const body=r?.querySelector('[data-model-response-turn-id]');
    if (!q || r?.getAttribute("data-test-id")!=="model-response" ||
        r.getAttribute("data-turn-status")!=="settled" || !body?.getAttribute("data-model-response-turn-id")) return null;
    return {query:q.querySelector('[data-testid="user-prompt-content"]')?.textContent?.trim()||"",
      reply:body, id:body.getAttribute("data-model-response-turn-id")};
  }
  function knownAdvisorThread(pair) {
    const m=pair?.query.match(/^\[SR-ADV-[a-f0-9]{32}\]\s*V4[^\n]*?\bt=(\d+)[。.\s]/i);
    if (!m) return false;
    const answer=window.__gfParseAdvice?.parseObject(messageText(pair.reply));
    return answer?.t===Number(m[1]) && Array.isArray(answer.ops) &&
      Number.isInteger(answer.ms) && Number.isInteger(answer.rg);
  }
  const form = () => editor()?.closest("form, input-area-v2, input-container");
  const buttons = () => [...(form()?.querySelectorAll("button") || [])];
  const stopButton = () =>
    $$("button").find((b) => /停止|中止|중지|중단|stop/i.test(b.getAttribute("aria-label") || "") && b.offsetParent !== null);
  // Only read visible controls. Never search the answer text or click coordinates.
  const visibleControl = el => el?.getClientRects?.().length && !el.disabled &&
    el.getAttribute("aria-disabled")!=="true" && el.getAttribute("aria-hidden")!=="true";
  function modelLabel(el) {
    const aria=(el.getAttribute("aria-label")||"").trim();
    const selected=aria.match(/^(?:Selected model:|Open mode picker, currently)\s*(?:Gemini\s+)?(Neon|Helium)(?:\s+(Low|Medium|High|Fast|Extra High))?$/i);
    const text=(el.innerText||"").trim() || aria || el.title || "";
    if (selected) {
      const family=selected[1].toLowerCase(), level=selected[2]?.toLowerCase();
      const shown=text.match(/^(neon|helium)(?:\s+(low|medium|high|fast|extra high))?\b/i);
      if (shown && (shown[1].toLowerCase()!==family || (level && shown[2] && shown[2].toLowerCase()!==level))) return "conflict";
      return family+(level?" "+level:"");
    }
    return text.toLowerCase().replace(/keyboard_arrow_down|arrow_drop_down|expand_more|check_circle/g," ")
      .replace(/[▾▼⌄✓·]/g," ").replace(/\s+/g," ").trim();
  }
  const modelTarget = "neon medium";
  function modelButton() {
    const primary=$$('button[data-test-id="bard-mode-menu-button"],button[aria-label^="Selected model:"],button[aria-label^="Open mode picker, currently"]')
      .filter(el=>el.getClientRects().length && !el.closest("article, [role=menu], [role=dialog]"));
    if (primary.length) return primary.length===1 ? primary[0] : null;
    const candidates=$$('button, [role="button"]').filter(el=>el.getClientRects?.().length &&
      el.getAttribute("aria-hidden")!=="true" &&
      !el.closest('user-query, model-response, [role="menu"], [role="listbox"], [role="dialog"]') &&
      /^(neon|helium)( (low|medium|high|fast|extra high))?$/.test(modelLabel(el)));
    return candidates.length===1 ? candidates[0] : null;
  }
  function currentModel() {
    const button=modelButton();
    return button ? modelLabel(button) : "";
  }
  function modelOptions() {
    return $$('[role="menuitem"],[role="menuitemradio"],[role="option"],[role="radio"],[role="menu"] button,[role="listbox"] button,.cdk-overlay-pane button')
      .filter(el=>visibleControl(el) && !el.closest('model-response, user-query'));
  }
  const optionFirstLine = el => (el.innerText || "").trim().split("\n")[0].trim().toLowerCase();
  const isThinkingRow = el => {
    const text = (el.innerText || "").trim();
    return modelLabel(el).startsWith("thinking level") || /^思考(程度|级别|等级)/.test(text);
  };
  const modelMenuOpen = () => modelOptions().some(el => isThinkingRow(el) ||
    modelLabel(el)===modelTarget || modelLabel(el)==="neon" || modelLabel(el).endsWith(" neon"));
  function findMediumOption() {
    const m = modelOptions().filter(el => !isThinkingRow(el) &&
      (modelLabel(el)==="medium" || optionFirstLine(el)==="medium" || optionFirstLine(el)==="中等"));
    return m.length===1 ? m[0] : null;
  }
  async function openThinkingSubmenu(safe) {
    if (findMediumOption()) return true;
    const rows = modelOptions().filter(isThinkingRow);
    if (rows.length!==1 || !visibleControl(rows[0])) return false;
    try { rows[0].dispatchEvent(new MouseEvent("mouseover", {bubbles:true})); } catch {}
    rows[0].click();
    for (let poll=0;poll<10;poll++) {
      await sleep(100);
      if (!safe()) return false;
      if (findMediumOption()) return true;
    }
    return false;
  }
  async function selectNeon(safe) {
    for (let pass=0;pass<2;pass++) {
      const button=modelButton();
      if (!button || !safe() || !visibleControl(button)) return false;
      if (currentModel()===modelTarget) return true;
      if (!modelMenuOpen()) button.click();
      for (let poll=0;poll<10 && !modelMenuOpen();poll++) {
        await sleep(100);
        if (!safe()) return false;
      }
      if (!modelMenuOpen()) continue;
      const activeFamily = modelButton();
      if (activeFamily && !modelLabel(activeFamily).startsWith("neon")) {
        const family = modelOptions().filter(el => !isThinkingRow(el) &&
          (modelLabel(el)==="neon" || modelLabel(el).endsWith(" neon")));
        if (family.length===1 && visibleControl(family[0])) {
          family[0].click();
          await sleep(150);
          if (!safe()) return false;
          if (currentModel()===modelTarget) return true;
          if (findMediumOption()) {
            findMediumOption().click();
            await sleep(150);
            return !!safe() && currentModel()===modelTarget;
          }
          const reopened = modelButton();
          if (reopened && currentModel()!==modelTarget && !modelMenuOpen()) reopened.click();
          for (let poll=0;poll<10 && !modelMenuOpen();poll++) {
            await sleep(100);
            if (!safe()) return false;
          }
        }
      }
      // 新版菜单：模型族 Neon + Thinking level 子菜单 Medium；旧版单层 Neon Medium 作为回退
      if (currentModel().startsWith("neon") && await openThinkingSubmenu(safe)) {
        const medium = findMediumOption();
        if (!medium || !safe() || !visibleControl(medium)) return false;
        medium.click();
      } else {
        const direct = modelOptions().filter(el => modelLabel(el)===modelTarget);
        if (direct.length!==1 || !safe() || !visibleControl(direct[0])) return false;
        direct[0].click();
      }
      for (let poll=0;poll<12;poll++) {
        await sleep(120);
        if (!safe()) return false;
        if (currentModel()===modelTarget) return true;
      }
    }
    return false;
  }
  function sendButton() {
    return $('button[data-test-id="send-button"]') || $('button[aria-label="Send"]') || $("button.send-button") || $('button[aria-label*="Send message"]') ||
      buttons().find(b=>/^(send|submit|傳送|发送|送信|보내기|전송)/i.test(b.ariaLabel||b.title||"") && b.getClientRects().length);
  }
  function uploadMenuButton() {
    return buttons().find((b) => /upload|add file|上傳|上传|アップロード|업로드/i.test(b.getAttribute("aria-label") || ""));
  }

  function caretAt(ed, atStart) {
    ed.focus();
    const sel = window.getSelection();
    const range = document.createRange();
    const target = !draft() && ed.firstElementChild ? ed.firstElementChild : ed;
    range.selectNodeContents(target);
    range.collapse(atStart);
    sel.removeAllRanges();
    sel.addRange(range);
  }
  // execCommand("insertText") lays the page out again for every line it
  // inserts: a 300-line tool result froze the tab for four seconds. page.js,
  // in the page's own world, puts the text in through Quill in one step and
  // cancels this event once it is in. (A simulated paste is no substitute:
  // Gemini takes it later and turns "1. " and "- " lines into lists.)
  // Otherwise the text is typed in as before.
  function insertText(text, atStart = false) {
    const ed = editor();
    if (!ed) throw new Error(t("noEditor"));
    caretAt(ed, atStart);
    const request = new CustomEvent("geminiforge-insert", { detail: JSON.stringify({ text, atStart }), bubbles: true, cancelable: true });
    if (!ed.dispatchEvent(request)) return;
    document.execCommand("insertText", false, text);
  }
  function insertTextDom(text) {
    const ed = editor();
    if (!ed) throw new Error(t("noEditor"));
    ed.focus();
    const lines = String(text).split("\n");
    if (typeof ed.replaceChildren === "function" && typeof document.createElement === "function") {
      const nodes = lines.map(line => {
        const p = document.createElement("p");
        p.textContent = line;
        return p;
      });
      ed.replaceChildren(...nodes);
      if (typeof InputEvent === "function") {
        ed.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertText" }));
      }
    } else {
      insertText(text);
    }
  }

  class UploadConsentError extends Error {}

  async function openFileInput(matchFn) {
    let input = matchFn();
    if (input) return input;
    const btn = uploadMenuButton();
    if (!btn) throw new Error(t("noUpload"));
    btn.click();
    input = await waitFor(matchFn, 2500);
    if (input) return input;
    const item = $$('button, [role="menuitem"], .mat-mdc-menu-item').find(
      (el) => el.offsetParent !== null && /upload files?|上传文件|上傳檔案|ファイル.*アップロード/i.test(
        (el.innerText || "") + " " + (el.getAttribute("aria-label") || "")
      )
    );
    if (item) {
      item.click();
      input = await waitFor(matchFn, 2500);
      if (input) return input;
    }
    closeOverlays();
    await sleep(250);
    const retryBtn = uploadMenuButton();
    if (retryBtn) {
      retryBtn.click();
      input = await waitFor(matchFn, 4000);
    }
    return input;
  }

  async function uploadImage(b64, active, owner) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    const file = new File([bytes], `screenshot_${Date.now()}.jpg`, { type: "image/jpeg" });

    const before = previews();
    const imageInput=()=>$$('input[type=file]').find(i=>!i.disabled && /image/.test(i.accept));
    const input = await openFileInput(imageInput);
    if (!input) { closeOverlays(); throw new Error(t("noImageInput")); }
    const dt = new DataTransfer();
    dt.items.add(file);
    if (!active()) throw new Error("会话已切换");
    if (owner) owner.filename=file.name;
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await sleep(300);
    if (consentDialogOpen()) {
      throw new UploadConsentError(t("consent"));
    }
    closeOverlays();
    const ok = await waitFor(() => {
      if (uploadError()) throw new Error("advisor_upload_failed");
      return previews() > before;
    }, 12000);
    if (!ok) throw new Error(t("missingImage"));
    await sleep(1200); // let the upload finish
    if (uploadError()) throw new Error("advisor_upload_failed");
  }

  async function uploadTextFile(filename, text, active) {
    const file = new File([text], filename, { type: "text/plain" });
    const before = previews();
    const fileInput = () => $$('input[type=file]').find((i) => !i.disabled && (!i.accept || /text|plain|\*|\.(txt|md)/i.test(i.accept)))
      || $$('input[type=file]').find((i) => !i.disabled);
    const input = await openFileInput(fileInput);
    if (!input) { closeOverlays(); throw new Error(t("noImageInput")); }
    const dt = new DataTransfer();
    dt.items.add(file);
    if (!active()) throw new Error("会话已切换");
    input.files = dt.files;
    input.dispatchEvent(new Event("change", { bubbles: true }));
    await sleep(300);
    if (consentDialogOpen()) throw new UploadConsentError(t("consent"));
    closeOverlays();
    const ok = await waitFor(() => {
      if (uploadError()) throw new Error("advisor_upload_failed");
      return previews() > before;
    }, 12000);
    if (!ok) throw new Error("advisor_upload_timeout");
    await sleep(800);
    if (uploadError()) throw new Error("advisor_upload_failed");
  }

  const UPLOAD_ERR_RE=/couldn'?t upload|upload failed|无法上传|上传失败/i;
  function uploadError() {
    const box=form();
    if (box && UPLOAD_ERR_RE.test(box.innerText||"")) return true;
    return $$(".cdk-overlay-pane, mat-dialog-container, [role='alert']").some(
      el=>el.offsetParent!==null && UPLOAD_ERR_RE.test(el.innerText||"")
    );
  }
  function isOwnDraft(owner, current = draft()) {
    if (!owner || !owner.text || !current) return false;
    if (owner.clicked && owner.raw) return editor()?.innerText===owner.raw && canonical(current)===canonical(owner.text);
    if (current === owner.text) return true;
    const cur = canonical(current), full = canonical(owner.text);
    return Boolean(owner.startedEmpty && cur.length >= 16 && cur.length < full.length && full.includes(cur));
  }
  async function clearOwnAdvisorDraft(owner) {
    // Never clear a human draft, setup message, or an unidentified attachment.
    const ed=editor();
    if (!ed || !owner || (draft() && !isOwnDraft(owner))) return;
    if (owner.filename) {
      const remove=buttons().find(b=>{
        const preview=b.closest("uploader-file-preview, [data-testid*='attachment'], [class*='preview'], [class*='attachment']");
        return preview && /remove|delete|clear|移除|删除|清除/i.test(b.ariaLabel||b.title||"") &&
          [preview.innerText,preview.title,b.ariaLabel,b.title].some(v=>v?.includes(owner.filename));
      });
      remove?.click();
    }
    if (isOwnDraft(owner)) {
      const clearReq = new CustomEvent("geminiforge-clear", { bubbles: true, cancelable: true });
      ed.dispatchEvent(clearReq);
      if (draft()) {
        ed.focus();
        try {
          document.execCommand("selectAll", false, null);
          document.execCommand("delete", false, null);
        } catch {}
      }
      if (draft()) {
        ed.replaceChildren();
        ed.dispatchEvent(new InputEvent("input", { bubbles: true }));
      }
    }
    await sleep(100);
  }

  function consentDialogOpen() {
    return $$("mat-dialog-container, .cdk-overlay-pane").some((d) => d.offsetParent !== null && /同意|동의|agree/i.test(d.innerText) && /上傳|上传|アップロード|업로드|upload/i.test(d.innerText));
  }
  function closeOverlays() {
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", code: "Escape", keyCode: 27, bubbles: true }));
    $(".cdk-overlay-backdrop")?.click();
  }

  const draft=()=>editor()?.innerText?.trim() || "";
  const chat=()=>location.pathname.replace(/\/$/,"");
  const isExternalKnowledgePage=()=>/^\/(u\/\d+\/)?(notebook|gem)\b/i.test(location.pathname);
  function previews() {
    const legacy=$$("uploader-file-preview").length;
    const box=form();
    if (legacy || !box) return legacy;
    if (uploadError()) return 0;
    const remove=[...box.querySelectorAll("button")].filter(
      b=>/remove (file|image|attachment|upload)|delete|clear|移除|删除|清除/i.test(b.ariaLabel||b.title||"")
        && (b.closest("uploader-file-preview, [data-testid*='attachment'], [class*='preview'], [class*='attachment']")
          || /remove (file|image|attachment|upload)|删除附件|移除图片/i.test(b.ariaLabel||""))
    );
    return remove.length || box.querySelectorAll('img[src^="blob:"],img[src^="data:image/"],[data-testid="attachment-preview"],[data-testid*="attachment"] img').length;
  }
  const canonical=s=>s.replace(/\s+/g,"");
  // Real Gemini wraps the answer next to an action bar (thumb_up / copy / ...);
  // a section's innerText ends with those labels, which broke JSON parsing on
  // the live page (advisor_bad_json). Drop the controls before reading text.
  function messageText(node) {
    const clone = node.cloneNode(true);
    clone.querySelectorAll('[data-testid="chat-response-action-bar"], button, [role="button"]').forEach(e => e.remove());
    return (clone.textContent || "").trim();
  }
  // V4 advisor reply parser (handles action objects and {"t":N,"image":true}).
  function parseAdvice(node, scene, protoMeta) {
    const body = $("message-content", node) || node;
    const blocks = [...body.querySelectorAll("code,pre,code-block,.code-container,.code-block-decoration + div")]
      .map(x => x.textContent)
      .reverse();
    // Gemini can append this footer directly to the JSON even after buttons are removed.
    const text = messageText(body).replace(/Gemini is AI and can make mistakes\.$/, "");
    const raws = blocks.concat([text, body.innerText]);
    const api = window.__gfParseAdvice;
    if (!api || typeof api.parseAdviceV4 !== "function") return null;
    const wantTurn = protoMeta && Number.isInteger(protoMeta.turn) ? protoMeta.turn : undefined;
    const allowed = protoMeta && Array.isArray(protoMeta.allowed) ? protoMeta.allowed : undefined;
    for (const raw of raws) {
      const obj = api.parseAdviceV4(raw, wantTurn, allowed);
      if (obj) return obj;
    }
    return null;
  }
  function parseReply(node) {
    const body = $("message-content", node) || node;
    const blocks = [...body.querySelectorAll("code,pre,code-block,.code-container,.code-block-decoration + div")]
      .filter(x=>x.textContent.includes('"gf_tool"'));
    if ((body.textContent.match(/"gf_tool"/g)||[]).length!==1) return null;
    for (const block of [...blocks.reverse(), body]) {
      const raws = block === body ? [block.textContent, block.innerText, messageText(block)]
        : [block.textContent, block.innerText];
      for (const raw of raws) {
        const text=(raw||"").trim().replace(/^```(?:json)?\s*/i,"").replace(/\s*```$/,"")
          .replace(/^json\s*(?=\{)/i,"");
        try {
          const obj=JSON.parse(text);
          if (obj && Object.keys(obj).sort().join()==="args,gf_tool" &&
              typeof obj.gf_tool==="string" && obj.args && !Array.isArray(obj.args) &&
              typeof obj.args==="object") return obj;
        } catch {}
      }
    }
    return null;
  }
  chrome.runtime.onMessage.addListener((m,sender,respond)=>{
    if (m.action!=="diagnose" || sender.url!==chrome.runtime.getURL("popup.html")) return;
    const q=queriesOnPage(), r=responses(), n=r.at(-1);
    const b=n?.querySelector("message-content")||n;
    const code=b?.querySelectorAll("code")||[];
    const parsed=n && parseReply(n);
    respond({sections:$$("article section").slice(-2).map(x=>[x.dataset.testid,x.dataset.testId,x.getAttribute("role")]), queries:q.length,replies:r.length,codeBlocks:code.length,
      parsed:parsed?.gf_tool?.match(/^sr_[a-z]+$/)?.[0]||"无",
      editor:!!editor(),send:!!sendButton(),upload:!!uploadMenuButton(),
      attachments:previews(),draft:!!draft(),
      controls:buttons().map(x=>x.ariaLabel||x.type).filter(Boolean).map(t=>t.slice(0,40)).slice(-8)});
  });

  chrome.runtime.onConnect.addListener(port=>{
    if (port.name!=="sr-session") return;
    let url=chat(), turn, waiting=false, dead=false, timer, observer, baseline=0, queryCount=0;
    let last="", expected="", lastBeat=0, lastQueryNode=null, lastReplyNode=null;
    let lastChange=0, settleTimer=null, lastObs=0;
    // Advisor state: which request we are waiting on, and whether the strict
    // JSON arrived. Advisory rounds are independent of `turn`/`seq`.
    let advReq=null, advScene=null, advRounds=0, advStarted=0;
    let activeRequest=null, advReqEpoch=0, advTimeoutMs=50000, advGen=0;
    let advProtoMeta=null, previousExchange=null;
    document.querySelectorAll("[data-gfsr-notice]").forEach(n=>n.remove());
    const notice=document.createElement("div");
    notice.dataset.gfsrNotice="1";
    notice.style.cssText="position:fixed;right:20px;top:75px;background:#12243c;color:#bcffec;z-index:2147483647;padding:10px 15px;border-radius:12px;font:13px system-ui;pointer-events:none;max-width:340px;box-shadow:0 4px 16px rgba(0,0,0,.35)";
    document.documentElement.append(notice);
    const status=text=>{notice.textContent="星铁 · "+text;};
    function current() {
      if (dead) return false;
      const cur=chat();
      if (url===cur) return true;
      if (baseline===0 && queryCount===0) {
        if (/^\/(u\/\d+\/)?app$/.test(url) && cur.startsWith(url+"/")) {
          url=cur; return true;
        }
        if (/^\/(u\/\d+\/)?(notebook|gem)\/[^/]+$/i.test(url) &&
            (cur.startsWith(url+"/") || /^\/(u\/\d+\/)?app\/[^/]+$/i.test(cur))) {
          url=cur; return true;
        }
      }
      return false;
    }
    function startWatchers() {
      if (!timer) timer=setInterval(tick,700);
      if (!observer && document.body) {
        observer=new MutationObserver(()=>{
          // Mutations wake us synchronously: hidden tabs throttle timers to
          // seconds (or a minute), which used to stall the settle detection.
          if (!waiting || dead) return;
          const now=Date.now();
          if (now-lastObs<120) return;
          lastObs=now;
          try {tick();} catch {}
        });
        observer.observe(document.body,{childList:true,subtree:true,characterData:true});
      }
    }
    function halt(message,kind="error") {
      if (dead) return;
      dead=true;clearInterval(timer);clearTimeout(settleTimer);
      try {observer?.disconnect();} catch {}
      notice.style.pointerEvents="auto";
      notice.style.cursor="pointer";
      notice.style.border=kind==="error"?"1px solid #ff8a75":"1px solid #86e7d2";
      notice.textContent="星铁 · "+message+"（点击关闭）";
      notice.onclick=()=>notice.remove();
      try {port.postMessage({kind,reason:message});} catch {}
    }
    port.onDisconnect.addListener(()=>halt("连接已关闭"));
    function arm(tag, scene=null) {
      const q=queriesOnPage(), r=responses();
      previousExchange=latestExchange()?.id;
      baseline=r.length;queryCount=q.length;
      lastQueryNode=q.at(-1)||null;lastReplyNode=r.at(-1)||null;
      expected=tag;waiting=true;last="";lastBeat=Date.now();lastChange=Date.now();
      advScene=scene;
      advStarted=advReq?Date.now():0;
    }
    function clampDeadline(v) {
      const n=Number(v);
      if (!Number.isFinite(n)) return 50000;
      return Math.min(180000, Math.max(5000, Math.trunc(n)));
    }
    function clearAdviseWait() {
      clearTimeout(settleTimer);settleTimer=null;
      waiting=false;
      advReq=null;advScene=null;advStarted=0;advReqEpoch=0;advProtoMeta=null;
    }
    // A virtual list can replace every DOM node while the last exchange stays put.
    // Only expire the exact text captured before this click, never a partial match.
    function expiredDraft(owner) {
      if (!owner?.clicked || !current() || stopButton() || previews() || owner.filename ||
          !owner.raw || editor()?.innerText!==owner.raw || !owner.text.startsWith("[SR-ADV-"+owner.id+"] ")) return false;
      const queries=queriesOnPage();
      if (queries.some(q=>(q.textContent||q.innerText||"").includes("[SR-ADV-"+owner.id+"]"))) return false;
      if (owner.virtual) {
        const pair=latestExchange();
        return !!owner.previous && pair?.id===owner.previous && pair.query===owner.previousQuery &&
          !!pair.query && !pair.query.includes("[SR-ADV-"+owner.id+"]");
      }
      return queries.length===queryCount && (queries.at(-1)||null)===lastQueryNode;
    }
    function resetStaleAdvise(maxAgeMs=advTimeoutMs) {
      if (!waiting || advReq===null || !advStarted) return false;
      if (Date.now()-advStarted < maxAgeMs) return false;
      const staleId=advReq, staleEpoch=advReqEpoch;
      const owner=activeRequest;
      if (owner && owner.id===staleId && owner.epoch===staleEpoch) {
        advGen++;
        activeRequest=null;
        if (expiredDraft(owner)) void clearOwnAdvisorDraft(owner);
      }
      clearAdviseWait();
      status("顾问等待超时，已自动复位");
      try {port.postMessage({kind:"advise_result",req_id:staleId,session_epoch:staleEpoch,error:"advisor_stale_reset"});} catch {}
      return true;
    }
    function tick() {
      if (!current()) return halt("对话已切换","stop");
      if (!waiting) return;
      if (advReq) {
        const observed=currentModel();
        if (observed && observed!==modelTarget) {
          if (observed==="neon low" || observed==="neon") advProtoMeta.reset=true;
          else advProtoMeta.drift=true;
        }
      }
      if (resetStaleAdvise()) return;
      const queries=queriesOnPage(), replies=responses();
      const qLast=queries.at(-1);
      const virtual=advReq && ($('[data-chat-scrollport]') || $('[data-testid="latest-turn-exchange"]'));
      const pair=virtual ? latestExchange() : null;
      const rLast=virtual ? pair?.reply : replies.at(-1);
      if (waiting && stopButton() && Date.now()-lastBeat>=20000) {
        lastBeat=Date.now();
        try {port.postMessage({kind:"heartbeat"});} catch {}
      }
      if (virtual) {
        if (!pair || pair.id===previousExchange || !pair.query.startsWith(expected+" ")) return;
      } else {
        if (!qLast || !rLast || qLast===lastQueryNode || rLast===lastReplyNode) return;
        if (queries.length>queryCount+1 || replies.length>baseline+1 ||
            !qLast.textContent.includes(expected)) return halt("对话发生变化，请重新连接","stop");
      }
      const text=rLast.innerText.trim();
      const now=Date.now();
      if (!text || stopButton() || text!==last) {last=text;lastChange=now;return;}
      if (now-lastChange<1200) {
        // Settled text, but only just. Re-check once more even if the DOM
        // goes quiet and timers are throttled.
        if (!settleTimer) settleTimer=setTimeout(()=>{settleTimer=null;if(waiting&&!dead){try{tick();}catch{}}},1250);
        return;
      }
      waiting=false;
      if (advReq!==null) {
        // Advisory round: any prose instead of the decision is a failure the
        // bridge must see, because M7A would otherwise wait for its timeout.
        const reqId=advReq, reqEpoch=advReqEpoch, reqScene=advScene;
        const reqProtoMeta=advProtoMeta;
        const nowModel=currentModel();
        const reset=!!(pair && reqProtoMeta.reset && ["neon","neon low",modelTarget].includes(nowModel));
        if (reqProtoMeta.drift || (!reset && (reqProtoMeta.reset || nowModel!==modelTarget))) {
          clearAdviseWait();
          port.postMessage({kind:"advise_result",req_id:reqId,session_epoch:reqEpoch,error:"advisor_model_changed"});
          return status("模型已变化或不可确认，已丢弃本轮回复，请核对 Neon Medium");
        }
        const advice=parseAdvice(rLast, reqScene, reqProtoMeta);
        clearAdviseWait();
        const model=reset?"neon_medium_submit_only":reqProtoMeta.switched?"neon_medium_restored":"neon_medium";
        if (!advice) {
          const body=$("message-content",rLast)||rLast;
          const raw=messageText(body).replace(/Gemini is AI and can make mistakes\.$/,"");
          const issue=window.__gfParseAdvice?.diagnose?.(raw,reqProtoMeta.turn,reqProtoMeta.allowed);
          status(issue?"顾问格式错误，已回传纠错原因":"回合不符或解析器不可用，已停止");
          port.postMessage({kind:"advise_result",req_id:reqId,session_epoch:reqEpoch,
            ...(issue?{model,error:"advisor_format:"+issue}:{error:"advisor_bad_json"})});
          return;
        }
        advRounds++;
        status(reset?"提交时 Medium，提交后档位变化，生成模型未核实":"顾问决策已回传");
        try {port.postMessage({kind:"advise_result",req_id:reqId,session_epoch:reqEpoch,
          decision:advice,rounds:advRounds,model});} catch {}
        return;
      }
      const call=parseReply(rLast);
      if (!call) return halt(text.includes("gf_tool")?"工具格式未识别，请检查是否仅有一条 JSON":"本轮结束，未执行额外指令","stop");
      if (draft() || previews()) return halt("检测到现有草稿，请检查");
      status("请求 "+call.gf_tool);
      port.postMessage({kind:"call",turn,call});
    }

    port.onMessage.addListener(async msg=>{
      try {
        if (msg.kind==="health_probe") {
          const probeId=typeof msg.probe_id==="string" ? msg.probe_id : "";
          let reason="ok", pageReady=true;
          if (!current()) { pageReady=false; reason="page_changed"; }
          else if (!editor()) { pageReady=false; reason="no_editor"; }
          else if (stopButton()) { pageReady=false; reason="generating"; }
          else if (draft()) { pageReady=false; reason=draft().startsWith("[SR-ADV-SETUP ") ? "draft_setup" : "draft"; }
          else if (previews()) { pageReady=false; reason="attachments"; }
          port.postMessage({kind:"page_health",probe_id:probeId,page_ready:pageReady,reason});
          return;
        }
        if (msg.kind==="cancel") {
          const owner=activeRequest;
          if (!owner || msg.req_id!==owner.id || msg.session_epoch!==owner.epoch) return;
          advGen++;
          activeRequest=null;
          if (!current()) return halt("对话已切换","stop");
          // A click may leave the exact draft unsent. Never touch a new or
          // edited draft, even if Gemini has not finished answering yet.
          const unsent=waiting && expiredDraft(owner);
          clearAdviseWait();
          if (!owner.clicked || unsent) await clearOwnAdvisorDraft(owner);
          if (!activeRequest) status("顾问请求已取消");
          return;
        }
        if (msg.kind==="stop") return halt(msg.reason,"stop");
        if (!current()) return halt("对话已切换","stop");
        if (msg.kind==="pending") return status("点击浏览器扩展图标确认操作");
        turn=msg.turn;
        if (msg.kind==="advise") {
          // Push mode: M7A asked a question. One screenshot, one prompt, one
          // strict JSON answer -- no tool loop, no game input.
          resetStaleAdvise();
          const reqEpoch=Number.isInteger(msg.session_epoch) ? msg.session_epoch : 0;
          if (waiting || stopButton()) {
            const code=waiting?"advisor_busy":"advisor_not_ready";
            try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:code});} catch {}
            return status(waiting?"顾问仍在等待上一请求，本次已回退":"页面未就绪，本次已回退");
          }
          if (!editor() || draft() || previews() || stopButton()) {
            const why=!editor()?"noEditor":draft()?"draft":previews()?"previews":"stopButton";
            try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:"advisor_not_ready"});} catch {}
            if (why==="draft" && draft().startsWith("[SR-ADV-SETUP ")) {
              return status("初始化草稿尚未发送，请在原对话核对并手动发送，等待「顾问就绪」");
            }
            return status(`页面未就绪(${why})，本次已回退`);
          }
          const owner={id:msg.req_id,epoch:reqEpoch};
          activeRequest=owner;
          const gen=++advGen;
          advTimeoutMs=clampDeadline(msg.deadline_ms);
          const tag="[SR-ADV-"+msg.req_id+"]";
          const safe=()=>gen===advGen && current() && editor() && !draft() && !previews() && !stopButton();
          const switched=currentModel()!==modelTarget;
          if (switched) {
            const ok=await selectNeon(safe).catch(()=>false);
            if (gen!==advGen) return;
            if (!ok || !safe() || currentModel()!==modelTarget) {
              port.postMessage({kind:"advise_result",req_id:msg.req_id,session_epoch:reqEpoch,error:"advisor_model_unavailable"});
              return status("无法确认 Neon Medium，已停止发送，请核对模型菜单");
            }
          }
          if (msg.image) {
            status("上传顾问截图");
            try {
              await uploadImage(msg.image,()=>gen===advGen&&current()&&!draft()&&!previews(),owner);
            } catch (err) {
              if (gen!==advGen) return;
              if (!current()) return halt("对话已切换","stop");
              await clearOwnAdvisorDraft(owner);
              const code=err instanceof UploadConsentError ? "advisor_upload_consent" : "advisor_upload_failed";
              try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
                session_epoch:reqEpoch,error:code});} catch {}
              return status("截图上传失败，本次已回退");
            }
          }
          if (gen!==advGen) return;
          if (!current()) return halt("对话已切换","stop");
          if (waiting || stopButton()) {
            try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:"advisor_busy"});} catch {}
            return status("页面正在等待上一回复，本次已回退");
          }
          if (draft() || (msg.image ? previews()!==1 : previews()!==0))
            return halt("草稿或附件已变化，请检查");
          const text=tag+" "+msg.prompt;
          owner.text=text.trim();
          owner.startedEmpty=true;
          insertText(text);
          await sleep(350);
          if (gen===advGen && current() && canonical(draft())!==canonical(text) && (!draft() || isOwnDraft(owner))) {
            await clearOwnAdvisorDraft(owner);
            if (gen===advGen && current() && !draft()) {
              insertTextDom(text);
              await sleep(350);
            }
          }
          const ready=()=>gen===advGen&&current() && canonical(draft())===canonical(text) &&
            (msg.image ? previews() === 1 : previews() === 0);
          let btn=null;
          try {
            btn=await waitFor(()=>{
              if (!ready()) throw new Error("草稿发生变化");
              if (waiting || stopButton()) return null;
              const b=sendButton();
              return b && !stopButton() && !b.disabled && b.getAttribute("aria-disabled")!=="true" ? b:null;
            },15000);
          } catch {
            btn=null;
          }
          if (gen!==advGen) return;
          if (!current()) return halt("对话已切换","stop");
          if (!btn || !ready()) {
            await clearOwnAdvisorDraft(owner);
            try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:"advisor_send_failed"});} catch {}
            return status("未能发送顾问请求，请检查草稿");
          }
          if (waiting || stopButton()) {
            try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:"advisor_busy"});} catch {}
            return status("页面正在等待上一回复，本次已回退");
          }
          if (currentModel()!==modelTarget) {
            await clearOwnAdvisorDraft(owner);
            if (gen===advGen) port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:"advisor_model_changed"});
            return status("提交前模型变化，请核对 Neon Medium");
          }
          advReq=msg.req_id;
          advReqEpoch=reqEpoch;
          advProtoMeta={switched,drift:false,
            protocol: typeof msg.protocol==="string" ? msg.protocol : null,
            intent: typeof msg.intent==="string" ? msg.intent : null,
            tag: typeof msg.tag==="string" ? msg.tag : null,
            turn: Number.isInteger(msg.turn) ? msg.turn : null,
            allowed: msg.state && Array.isArray(msg.state.allowed) ? msg.state.allowed : null,
          };
          arm(tag, msg.scene || null);
          status("等待顾问决策");
          owner.virtual=!!($('[data-chat-scrollport]') || $('[data-testid="latest-turn-exchange"]'));
          owner.previous=previousExchange;
          owner.previousQuery=latestExchange()?.query;
          owner.raw=editor()?.innerText;
          owner.clicked=true;
          btn.click(); // primary submit
          const stillUnsent = () => gen===advGen && current() && waiting && !stopButton() &&
            queriesOnPage().length===queryCount && canonical(draft())===canonical(text);
          await waitFor(() => !stillUnsent(), msg.image ? 3000 : 800, 250);
          const maxRetries = $('[data-chat-scrollport]') ? 0 : msg.image ? 2 : 1;
          for (let attempt = 0; attempt < maxRetries && stillUnsent(); attempt++) {
            const ed=editor();
            if (ed) {
              ed.focus();
              ed.dispatchEvent(new InputEvent("input", { bubbles: true }));
            }
            if (!stillUnsent() || currentModel()!==modelTarget || advProtoMeta?.drift) break;
            const retryBtn=sendButton();
            if (retryBtn && !retryBtn.disabled && retryBtn.getAttribute("aria-disabled")!=="true") {
              retryBtn.click();
            } else if (ed) {
              ed.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", code: "Enter", keyCode: 13, bubbles: true, cancelable: true }));
            }
            await waitFor(() => !stillUnsent(), msg.image ? 2000 : 800, 250);
          }
          if (stillUnsent() && expiredDraft(owner)) {
            clearAdviseWait();
            await clearOwnAdvisorDraft(owner);
            try {port.postMessage({kind:"advise_result",req_id:msg.req_id,
              session_epoch:reqEpoch,error:"advisor_send_failed"});} catch {}
            return status("草稿未能发送，请检查页面");
          }
          return;
        }
        if (msg.kind==="resume") {
          if (!current() || !editor() || draft() || previews() || stopButton() || queriesOnPage().length===0)
            return halt("当前页面无可续接的对话，或存在未发送草稿/附件");
          startWatchers();
          status("续接对话，正在获取最新画面");
          port.postMessage({kind:"call",turn,call:{gf_tool:"sr_observe",args:{}}});
          return;
        }
        if (msg.kind==="start") {
          const formatSessionTime=(d=new Date())=>{
            const pad=n=>String(n).padStart(2,"0");
            return `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
          };
          const renderPromptTemplate=(text,sessionTime)=>String(text||"").replace(/\{\{SESSION_TIME\}\}/g,sessionTime);
          const sessionTime=formatSessionTime();
          const testing=msg.mode==="test";
          if (msg.mode==="advisor") {
            // Insert the advisor system instruction only; M7A's questions are
            // pushed later, so nothing is sent until the operator asks for a
            // decision (or the popup sends a handshake).
            if (!current() || !editor() || draft() || previews() || stopButton())
              return halt("请清空草稿或附件，并等待对话空闲");
            const safe=()=>current() && editor() && !draft() && !previews() && !stopButton();
            if (currentModel()!==modelTarget && !await selectNeon(safe).catch(()=>false))
              return halt("未确认 Neon Medium，请核对模型后重新连接");
            if (!safe() || currentModel()!==modelTarget) return halt("顾问模型或页面已变化");
            // Only advisor.txt: splicing prompt.txt in here contradicted it
            // (prompt.txt shows {"gf_tool":...} examples) and invited the model
            // to answer with tool calls instead of a decision.
            const sys=renderPromptTemplate(await (await fetch(chrome.runtime.getURL("advisor.txt"))).text(), sessionTime);
            const skipKnowledge=msg.externalKnowledge!==false || isExternalKnowledgePage();
            // A reconnect to the same visible, initialized chat needs no extra setup round.
            const prior=queriesOnPage().filter(q=>q.innerText?.includes("[SR-ADV-SETUP ")).at(-1);
            const normalizedSetup=text=>canonical(text.replace(/\d{4}-\d{2}-\d{2} \d{2}:\d{2}/g,""));
            if (skipKnowledge && !prior && knownAdvisorThread(latestExchange()) && current() && !draft()) {
              status("已根据最近的 V4 请求和同回合回复续接，未重复初始化");
              startWatchers();
              return;
            }
            if (!prior && $('[data-chat-scrollport]') && (queriesOnPage().length || /^\/app\/.+/.test(chat()))) {
              return halt("已有虚拟对话，未确认顾问历史，不自动插入初始化草稿");
            }
            if (skipKnowledge && prior?.innerText.includes("本对话已挂载 Notebook 外部知识库") &&
                current() && sys.trim() && normalizedSetup(prior.innerText).includes(normalizedSetup(sys))) {
              status("已续接当前顾问对话");
              startWatchers();
              return;
            }
            let knowledge="";
            if (!skipKnowledge) {
              try {
                knowledge=await (await fetch(chrome.runtime.getURL("advisor_knowledge.md"))).text();
              } catch {}
            }
            let attached=false;
            if (!skipKnowledge && knowledge) {
              try {
                status("上传知识表附件 cw_knowledge.txt");
                await uploadTextFile("cw_knowledge.txt", knowledge, ()=>current()&&!draft()&&!previews());
                attached=true;
              } catch {
                closeOverlays();
              }
            }
            if (!current() || draft() || currentModel()!==modelTarget) return halt("对话或模型状态已变化");
            const setupNote = skipKnowledge
              ? "\n本对话已挂载 Notebook 外部知识库 `starrail_cw_notebook_kb.md` 与 `s2add.md`（含 S2 全角色、羁绊、装备配方、高费转阵、主流体系与账号别名「键山雏=开拓者」），请全程结合外部知识库与以上协议作答。"
              : attached
                ? "\n已附带知识表 cw_knowledge.txt（含 S2 全角色站位/羁绊、羁绊阈值、主流体系与核心规则），请全程据此决策。"
                : "";
            insertText(`[SR-ADV-SETUP ${sessionTime}] 顾问模式初始化\n`+sys+setupNote+
              "\n仅本条初始化消息回复「顾问就绪」。后续备战请求只返回 V4 JSON，不调用工具。\n",true);
            const modeNote=skipKnowledge?"外部知识库模式，":attached?"已附知识表，":"";
            status(modeNote+"请核对并手动发送初始化草稿，收到「顾问就绪」后再启动任务");
            startWatchers();
            return;
          }
          if (testing && queriesOnPage().length===1 && responses().length===1 &&
              !draft() && !previews() && !stopButton() &&
              /^SR-[0-9a-f]{8} 这是只读插件连通性测试/.test(queriesOnPage()[0].innerText.trim()) &&
              parseReply(responses()[0])?.gf_tool==="sr_test") {
            status("只读测试，准备合成图");
            startWatchers();
            port.postMessage({kind:"call",turn,call:{gf_tool:"sr_test",args:{}}});
            return;
          }
          const prompt=testing ? '这是只读插件连通性测试。请先只输出一个 JSON 代码块，内容严格为 {"gf_tool":"sr_test","args":{}}。等我发来合成图后，请只回复图中数字，不要猜测，不调用其他工具。' :
            renderPromptTemplate(await (await fetch(chrome.runtime.getURL("prompt.txt"))).text(), sessionTime);
          if (!current() || !editor() || (testing && (draft() || queriesOnPage().length)) || previews() || stopButton() || draft().includes("GeminiForge SR 工具模式"))
            return halt("请清空旧工具提示或附件，等待对话空闲");
          const tag="SR-"+turn.slice(0,8);
          arm(tag);
          insertText(testing ? tag+" "+prompt : tag+"\n"+prompt+"\n权限模式 "+msg.mode+"（view 只观察，ask 逐次确认，auto 自动）。\n我的任务：",true);
          status("添加任务，手动发送第一条消息");
          startWatchers();
          return;
        }
        if (msg.kind!=="result" || (!msg.result.ok && msg.result.status!=="refused"))
          return halt(msg.result?.error || "请求失败，请先重新观察");
        if (!editor() || draft() || previews()) return halt("已有草稿或附件，已暂停");
        const {image,...data}=msg.result;
        const tag="SR-"+turn.slice(0,8);
        let text;
        if (data.status==="synthetic") {
          text=tag+" 请只回复测试图里的数字。";
        } else if (!data.ok && data.status==="refused") {
          text=tag+" [GeminiForge SR 拒绝（未执行输入）]\n"+JSON.stringify(data)+"\n本次未执行游戏操作，请先调用 sr_observe 刷新画面或修正参数后再继续。";
        } else if (msg.resumed) {
          text=tag+" [GeminiForge SR 续接观察]\n"+JSON.stringify(data)+"\n会话已重新连接，请依据最新实测画面继续当前任务，不要重复已完成的步骤。";
        } else {
          text=tag+" [GeminiForge SR 结果]\n"+JSON.stringify(data)+"\n依据实测画面决定下一步，不重复未核实操作。";
        }
        if (msg.seq>=40 && msg.seq%10===0 && data.status!=="synthetic") {
          text+=`\n[提示：本对话已达 ${msg.seq} 轮，上下文较长；建议在当前安全节点输出交接摘要，便于用户新开对话继续。]`;
        }
        if (image) {
          status("上传游戏画面");
          await uploadImage(image,()=>current()&&!draft()&&!previews());
        }
        if (!current() || draft() || previews()!==(image?1:0)) return halt("对话或附件变化");
        insertText(text);
        await sleep(350);
        const ready=()=>current() && canonical(draft())===canonical(text) && previews()===(image?1:0);
        const btn=await waitFor(()=>{
          if (!ready()) throw new Error("草稿发生变化");
          const b=sendButton();
          return b && !stopButton() && !b.disabled && b.getAttribute("aria-disabled")!=="true" ? b:null;
        },15000);
        if (!btn || !ready()) return halt("未能发送，请核对草稿");
        arm(tag);
        status("等待 Gemini");
        btn.click(); // never retransmit a result, even if delivery is uncertain
      } catch(e) {halt(e.message);}
    });
  });
})();
