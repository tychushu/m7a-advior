"use strict";

// 可见槽位、价格、余额及动作合法性由 Python 根据当前画面再次核验。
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

if (typeof module !== "undefined") module.exports = { validateAdvice };
