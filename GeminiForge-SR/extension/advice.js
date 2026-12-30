// V4 advisor reply parser aligned with March7thAssistant/tools/currency_advisor/advice.js.
// Loaded before content.js in browsers and directly require()-able in Node.
(function (root) {
  const FENCE = /^```(?:json)?\s*/i;
  const TRAILING = /\s*```$/;
  const LEADING_WORD = /^json\s*(?=\{|$)/i;
  const isPlainObject = (x) => !!x && typeof x === "object" && !Array.isArray(x);

  // Exact V4 validator from March7thAssistant/tools/currency_advisor/advice.js.
  function validateAdvice(value, turn, allowed = ["b"]) {
    const object = x => x !== null && typeof x === "object" && !Array.isArray(x);
    const number = (n, low, high) => Number.isInteger(n) && n >= low && n <= high;
    const slot = s => typeof s === "string" && /^[FRB](?:[1-9]|1[0-9])$(?![\s\S])/.test(s);
    const name = s => typeof s === "string" && Array.from(s).length >= 1 &&
      Array.from(s).length <= 48 && !/[\p{C}\p{Z}]/u.test(s.replace(/ /g, ""));
    const tools = ["拆装扳手", "精密拆装扳手", "冶金炉", "投影仪"];
    const phase = {s: 0, b: 1, xp: 2, mv: 3, swap: 3, use: 4, eq: 4,
      craft: 4, rf: 5, pick: 5, reroll: 5, fight: 5, skip: 5};
    const validArg = (code, arg) => {
      if (code === "fight" || code === "skip") return arg === true;
      if (code === "s") return number(arg, 1, 19);
      if (code === "b") return number(arg, 1, 5);
      if (code === "xp") return number(arg, 1, 10);
      if (code === "pick") return number(arg, 1, 16);
      if (code === "reroll") return ["left", "right", "all"].includes(arg);
      if (!Array.isArray(arg)) return false;
      if (code === "use" && arg[0] === "冶金炉")
        return arg.length === 2 && name(arg[1]) && !slot(arg[1]) && !tools.includes(arg[1]);
      if (code === "mv" || code === "swap")
        return arg.length === 2 && arg.every(slot) && arg[0] !== arg[1];
      if (code === "rf")
        return arg.length >= 1 && arg.length <= 17 && number(arg[0], 1, 30) && arg.slice(1).every(name);
      if (code === "eq" || code === "craft" || code === "use")
        return arg.length === (code === "craft" ? 3 : 2) && slot(arg.at(-1)) &&
          arg.slice(0, -1).every(name) && (code !== "use" || tools.includes(arg[0]));
      return false;
    };
    if (!object(value) || !Number.isSafeInteger(turn) || turn < 0 || value.t !== turn ||
      !Array.isArray(allowed)) return false;
    if (Object.keys(value).length === 2 && value.image === true)
      return allowed.includes("image");
    if (Object.keys(value).length !== 4 || !number(value.ms, 0, 999) ||
      !number(value.rg, 0, 999) || !Array.isArray(value.ops) || value.ops.length > 32) return false;

    const seen = new Set();
    let terminal = 0, xp = 0, exclusive = false;
    for (const op of value.ops) {
      if (!object(op) || Object.keys(op).length !== 1) return false;
      const [code] = Object.keys(op);
      if (!Object.hasOwn(phase, code) || !allowed.includes(code) || !validArg(code, op[code])) return false;
      if (code === "b" || code === "s") {
        const key = code + op[code];
        if (seen.has(key)) return false;
        seen.add(key);
      }
      if (phase[code] === 5) terminal++;
      if (code === "xp") xp++;
      if (["pick", "reroll", "skip"].includes(code)) exclusive = true;
    }
    return terminal <= 1 && xp <= 1 && (!exclusive || value.ops.length === 1);
  }

  function strip(raw) {
    return String(raw || "").trim().replace(FENCE, "").replace(TRAILING, "")
      .replace(LEADING_WORD, "");
  }

  function parseObject(text) {
    const body = strip(text);
    if (!body.startsWith("{")) return null;
    try {
      const obj = JSON.parse(body);
      return isPlainObject(obj) ? obj : null;
    } catch {
      return null;
    }
  }

  function checkV4(obj, wantTurn, allowed) {
    if (!isPlainObject(obj)) return null;
    const t = Number.isSafeInteger(wantTurn) ? wantTurn : obj.t;
    // Normalize only observed numeric shorthands, then validate the whole plan.
    if (Array.isArray(obj.ops) && obj.ops.length <= 32) {
      obj = {...obj, ops: obj.ops.map((op, index) => {
        if (!isPlainObject(op)) return op;
        const keys = Object.keys(op);
        if (keys.length !== 1 || op[keys[0]] !== 1) return op;
        if (keys[0] === "rf") return {rf: [1]};
        if (keys[0] === "fight" && index === obj.ops.length - 1) return {fight: true};
        return op;
      })};
    }
    return validateAdvice(obj, t, allowed) ? obj : null;
  }

  function parseAdviceV4(raw, wantTurn, allowed) {
    return checkV4(parseObject(raw), wantTurn, allowed);
  }

  function check(obj, wantTurn, allowed) {
    return checkV4(obj, wantTurn, allowed);
  }

  function pick(candidates, wantTurn, allowed) {
    for (const raw of candidates) {
      const found = checkV4(parseObject(raw), wantTurn, allowed);
      if (found) return found;
    }
    return null;
  }

  // Return only bounded protocol labels, never model-supplied text or executable steps.
  function diagnose(raw, turn, allowed) {
    const value=parseObject(raw);
    if (!value) return "json";
    if (Number.isSafeInteger(value.t) && value.t!==turn) return null;
    if (!Number.isSafeInteger(value.t)) return "turn";
    if (Object.keys(value).length!==4 || !["ms","rg","ops"].every(k=>Object.hasOwn(value,k))) return "fields";
    for (const k of ["ms","rg"])
      if (!Number.isInteger(value[k]) || value[k]<0 || value[k]>999) return k;
    if (!Array.isArray(value.ops) || value.ops.length>32) return "ops";
    const seen=new Set();
    let terminal=false;
    for (const [i,op] of value.ops.entries()) {
      if (!isPlainObject(op) || Object.keys(op).length!==1) return "entry:"+i;
      const k=Object.keys(op)[0];
      if (!Array.isArray(allowed) || !allowed.includes(k)) return "unavailable:"+i;
      if (!checkV4({...value,ops:[op]},turn,allowed)) {
        if (k==="craft" && Array.isArray(op[k]) && op[k].length===2) return "craft_target:"+i;
        return k+":"+i;
      }
      if (["pick","skip","reroll"].includes(k) && value.ops.length!==1) return "exclusive:"+i;
      if (["fight","rf"].includes(k)) {
        if (terminal) return "terminal:"+i;
        terminal=true;
      }
      if (["s","b","xp"].includes(k)) {
        const key=k==="xp"?k:k+op[k];
        if (seen.has(key)) return "duplicate:"+i;
        seen.add(key);
      }
    }
    return "fields";
  }

  const api = { diagnose, pick, check, checkV4, parseAdviceV4, parseObject, strip, validateAdvice };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.__gfParseAdvice = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
