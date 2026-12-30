// Node-only tests for V4 advisor reply parser aligned with M7A currency_advisor.
// Run: node tests/advice_test.js
const assert = require("assert");
const { pick, check, parseAdviceV4, parseObject, validateAdvice } = require("../extension/advice.js");

let passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
  } catch (err) {
    console.error("FAIL " + name + "\n  " + err.message);
    process.exitCode = 1;
  }
}

const makeV4 = (ops, over = {}) => Object.assign({ t: 7, ms: 20, rg: 5, ops }, over);
const all = ["s", "b", "xp", "mv", "swap", "eq", "craft", "use", "rf",
  "pick", "reroll", "fight", "skip", "image"];

test("accepts valid V4 single-key op payloads, fenced JSON, empty ops and image request", () => {
  const base = makeV4([{ b: 2 }, { xp: 7 }, { mv: ["B1", "F2"] }, { craft: ["甲", "乙", "R2"] }, { rf: [3, "飞霄"] }]);
  assert.deepStrictEqual(parseAdviceV4(JSON.stringify(base), 7, all), base);
  assert.deepStrictEqual(check(parseObject("```json\n" + JSON.stringify(base) + "\n```"), 7, all), base);
  assert.strictEqual(validateAdvice(makeV4([{ b: 1 }]), 7), true, "default allowed=[b] accepts b");
  assert.strictEqual(validateAdvice(makeV4([{ s: 1 }]), 7), false, "default allowed=[b] rejects s");
  const imgReq = { t: 7, image: true };
  assert.deepStrictEqual(parseAdviceV4(JSON.stringify(imgReq), 7, ["b", "image"]), imgReq);
  assert.strictEqual(parseAdviceV4(JSON.stringify(imgReq), 7, ["b"]), null);
  assert.deepStrictEqual(pick(["prose", JSON.stringify(makeV4([]))], 7, all).ops, []);
});

test("normalizes only one refresh before validating the entire response", () => {
  const shorthand = makeV4([{b: 2}, {rf: 1}]);
  const expected = makeV4([{b: 2}, {rf: [1]}]);
  assert.deepStrictEqual(parseAdviceV4(JSON.stringify(shorthand), 7, all), expected);
  assert.deepStrictEqual(check(shorthand, 7, all), expected);
  assert.strictEqual(shorthand.ops[1].rf, 1);
  assert.strictEqual(check(shorthand, 8, all), null);
  assert.strictEqual(check(shorthand, 7, ["b"]), null);
  for (const rf of [true, "1", 0, 2, -1, 1.5, 31, null])
    assert.strictEqual(check(makeV4([{rf}]), 7, all), null);
  for (const ops of [[{rf: 1, b: 2}], [{rf: 1}, {fight: true}], [{rf: 1}, {rf: 1}]])
    assert.strictEqual(check(makeV4(ops), 7, all), null);
});

test("only numeric one on a final allowed fight becomes true", () => {
  const raw = makeV4([{xp: 7}, {fight: 1}]);
  assert.deepStrictEqual(check(raw, 7, all), makeV4([{xp: 7}, {fight: true}]));
  assert.strictEqual(raw.ops[1].fight, 1);
  assert.strictEqual(validateAdvice(raw, 7, all), false);
  assert.strictEqual(check(raw, 7, ["xp"]), null);
  assert.strictEqual(check(raw, 8, all), null);
  for (const fight of [0, -1, 2, "1", "true", false, null, [1]])
    assert.strictEqual(check(makeV4([{fight}]), 7, all), null);
  for (const ops of [[{fight: 1, b: 1}], [{rf: 1}, {fight: 1}], [{fight: 1}, {b: 2}],
                     [{skip: 1}], [{fight: true}, {fight: 1}]])
    assert.strictEqual(check(makeV4(ops), 7, all), null);
});

test("rejects legacy V1/V2/V3, old string-op V4, turn mismatch, disallowed ops and bad shape", () => {
  assert.strictEqual(parseAdviceV4(JSON.stringify(makeV4([{ b: 1 }])), 8, all), null);
  for (const bad of [
    { decision: "choice_pick", index: 1, reason: "v1" },
    { v: 2, tag: "q", decision: "choice_pick", intent: "choice", pick: ["C1"], reason: "v2" },
    { v: 3, decision: "prep_plan", tag: "q", candidate_set: "c", max_spend: 0, steps: [], reason: "v3" },
    { v: 4, t: 7, ms: 20, rg: 5, ops: ["b:B1"], r: "old string format" },
    makeV4([{ s: 0 }]),
    makeV4([{ b: 6 }]),
    makeV4([{ b: 1 }, { b: 1 }]),
    makeV4([{ xp: 2 }, { xp: 3 }]),
    makeV4([{ pick: 1 }, { b: 2 }]),
    makeV4([{ mv: ["F1", "F1"] }]),
    makeV4([{ use: ["冶金炉", "F1"] }]),
    makeV4([{ unknown: true }]),
    { t: 7, ms: -1, rg: 0, ops: [] },
    { t: 7, ms: 0, rg: 0, ops: [], extra: 1 },
  ]) {
    assert.strictEqual(parseAdviceV4(JSON.stringify(bad), 7, all), null, JSON.stringify(bad));
    assert.strictEqual(pick([JSON.stringify(bad)], 7, all), null);
  }
});

test("turn980 and other malformed replies expose only safe diagnostics", () => {
  const {diagnose}=require("../extension/advice.js");
  const turn980={t:980,ms:16,rg:25,ops:[{craft:["以太钻头","轮滑鞋"]},{b:5},{rf:[6,"风堇","雪衣","寒鸦","飞霄"]}]};
  assert.strictEqual(diagnose(JSON.stringify(turn980),980,all),"craft_target:0");
  assert.strictEqual(diagnose(JSON.stringify(turn980),981,all),null);
  assert.strictEqual(diagnose("invalid JSON",7,all),"json");
  for (const [ops,reason] of [
    [[{s:[4]}],"s:0"], [[{b:1},{b:1}],"duplicate:1"], [[{rf:[1]},{fight:true}],"terminal:1"],
    [[{unknown:"private"}],"unavailable:0"], [[{b:1,s:2}],"entry:0"], [[{b:2},{eq:["a"]}],"eq:1"]
  ]) assert.strictEqual(diagnose(JSON.stringify(makeV4(ops)),7,all),reason);
});

if (passed) console.log("advice.js: " + passed + " tests passed");
