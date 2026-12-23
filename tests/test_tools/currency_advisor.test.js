"use strict";

const { test } = require("node:test");
const assert = require("node:assert/strict");
const { validateAdvice } = require("../../tools/currency_advisor/advice.js");
const cases = require("../test_tasks/fixtures/currency_advisor_v4.json");

for (const [valid, decision] of cases) {
    test(JSON.stringify(decision), () => assert.equal(validateAdvice(decision, 7), valid));
}

const decision = ops => ({t: 7, ms: 20, rg: 5, ops});
const all = ["s", "b", "xp", "mv", "swap", "eq", "craft", "use", "rf",
    "pick", "reroll", "fight", "skip", "image", "unknown"];

test("all supported actions validate with permission", () => {
    const plans = [
        [{s: 19}, {b: 5}, {xp: 10}, {mv: ["B1", "F2"]}, {swap: ["B2", "R1"]},
            {eq: ["装备", "F1"]}, {craft: ["甲", "乙", "R2"]}, {use: ["精密拆装扳手", "B1"]},
            {rf: [30, "目标"]}],
        [{use: ["冶金炉", "轮滑鞋"]}], [{pick: 16}], [{reroll: "all"}], [{fight: true}], [{skip: true}], [{rf: [1]}]
    ];
    for (const ops of plans) {
        assert.equal(validateAdvice(decision(ops), 7, all), true);
        assert.equal(validateAdvice(decision(ops), 7), false);
    }
});

test("reject invalid fields, combinations and unknown actions", () => {
    const plans = [
        [{s: 0}], [{s: 1}, {s: 1}], [{xp: 2}, {xp: 3}], [{rf: [1]}, {fight: true}],
        [{pick: 1}, {b: 2}], [{reroll: "left"}, {b: 1}], [{skip: true}, {b: 1}],
        [{mv: ["F1", "F1"]}], [{mv: ["F0", "B1"]}], [{mv: ["F1\n", "B1"]}],
        [{use: ["冶金炉", "F1"]}], [{use: ["冶金炉", "投影仪"]}], [{eq: ["", "F1"]}], [{use: ["未知", "F1"]}], [{craft: ["甲", "F1"]}],
        [{rf: [0]}], [{rf: [1, ...Array(17).fill("目标")]}], [{fight: 1}],
        [{reroll: "up"}], [{pick: 17}], [{unknown: true}], [{image: true}],
        [{eq: ["坏\n名称", "F1"]}]
    ];
    for (const ops of plans) assert.equal(validateAdvice(decision(ops), 7, all), false, JSON.stringify(ops));
    assert.equal(validateAdvice(decision([{s: 1}]), 7, ["b"]), false);
});

test("image request is separate and explicitly allowed", () => {
    const request = {t: 7, image: true};
    assert.equal(validateAdvice(request, 7), false);
    assert.equal(validateAdvice(request, 7, ["image"]), true);
    assert.equal(validateAdvice(request, 8, ["image"]), false);
    assert.equal(validateAdvice({...request, ops: []}, 7, ["image"]), false);
    assert.equal(validateAdvice({t: 7, image: false}, 7, ["image"]), false);
});
