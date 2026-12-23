# M1 / M2 代码审查问题清单与修复要求

> **背景**：基于 `M1_M2_VERIFICATION.md` 复核 `GeminiForge-SR`（v1.3.0）与 `m7a_advisor/` 后，全部离线单测均通过，但发现 **3 个 P0 阻塞级 Bug**（扩展真机连上即断或首轮必败，因缺少扩展 `background.js ↔ content.js` 联调测试而未暴露）、**3 个 P1 隐患** 与 **1 个 P2 遗漏**。请在推进 M3 联调前优先修复以下 7 项，并补齐部署与回归验证。

---

## 一、P0 阻塞级 Bug（真机联调必挂）

### 1. 连接 `advisor` 模式后约 50ms 内被立刻 `halt`
- **位置**：
  - `GeminiForge-SR/extension/background.js`（L121–L152）
  - `GeminiForge-SR/extension/content.js`（L342–L344）
- **原因**：
  - `begin()` 在 `mode === "advisor"` 时设 `s.busy = true` 并发送 `advise_arm`。
  - `bridge.py` 返回 `{"ok": true, "status": "armed"}` 后，`background.js` 的 `native.onMessage` 把它当成普通工具结果，以 `{kind: "result", ...}` 转发给 `content.js`。
  - 此时 `content.js` 刚把 `[SR-ADV-SETUP]` 草稿插入输入框，L344 检查 `if (!editor() || draft() || previews()) return halt("已有草稿或附件，已暂停")`，会直接杀掉整个顾问会话。
- **修复建议**：
  - 在 `background.js` 的 `native.onMessage` 中，当 `s.mode === "advisor"` 时，收到 `advise_arm` / `advise_stop` / `advise_result` 的宿主回执（或 `result.status === "armed" / "disarmed" / "resolved" / "stale"`）应直接消费（`s.busy = false`，若 `!result.ok` 再 `stop()`），**不要**向 `page` 发送 `{kind: "result", ...}`。

### 2. `background.js` 丢弃了 `scene` 字段，导致首条顾问回复必定解析失败并断连
- **位置**：
  - `GeminiForge-SR/extension/background.js`（L103）
  - `GeminiForge-SR/extension/content.js`（L230–L248、L292）
- **原因**：
  - `bridge.py` 推送给扩展的帧包含 `scene`，但 `background.js` 的 `advise()` 转发给页面时只发了 `{kind: "advise", req_id: m.req_id, prompt: m.prompt, image: m.image ?? null}`，漏掉了 `scene`。
  - 导致 `content.js` L292 `arm(tag, msg.scene || null)` 将 `advScene` 置为 `null`。
  - 回复稳定后，`content.js` L230 `if (advScene !== null)` 不成立，直接跌落到 Pull 模式的 `parseReply(rLast)`（查找 `gf_tool`）并触发 `halt("本轮结束，未执行额外指令")`，永远不会回传 `advise_result`。
- **修复建议**：
  1. `background.js` L103 补上 `scene: m.scene || null`。
  2. `content.js` L230 改用 `if (advReq !== null)` 判断是否为顾问轮次（避免即使 `scene` 为空也绝不跌落到 Pull 模式），并在 `parseAdvice(rLast, advScene)` 中传入 `advScene`。

### 3. 首次决策完成后 90 秒会话必超时断连
- **位置**：
  - `GeminiForge-SR/extension/background.js`（L55–L62、L101）
- **原因**：
  - `advise()` 推送请求时将超时收紧为 `expire(s, 90)`。
  - 当 `onPage` 收到 `m.kind === "advise_result"` 回传时，只转发给了 `native.postMessage(...)`，**未将空闲计时器恢复回 `expire(s, 3600)`**（也未恢复 badge）。
  - 导致第一次顾问决策结束后，只要 M7A 进入战斗超过 90 秒，会话就会被 90s 定时器踢断。
- **修复建议**：
  - 在 `onPage` 的 `m.kind === "advise_result"` 分支中，将 `expire(s, 3600)` 与 `badge("ADV")` 恢复原位。

---

## 二、P1 隐患（影响联调准确性与稳定性）

### 4. `advisor` 初始化提示词自相矛盾，易诱导模型输出 `gf_tool`
- **位置**：`GeminiForge-SR/extension/content.js`（L313–L317）
- **原因**：
  - `msg.mode === "advisor"` 初始化时把 `prompt.txt`（Pull 模式指令，明确示例 `{"gf_tool":"sr_guide","args":{"name":"rules"}}`）拼进了 `[SR-ADV-SETUP]`。
  - 这与 `advisor.txt`（要求“严禁调用工具、只输出 `decision` JSON”）直接冲突，容易导致模型在初始化或首轮回答时误输出 `gf_tool`。
- **修复建议**：
  - 顾问模式初始化只插入 `advisor.txt`（加一条简短就绪确认指令即可），不要拼接 `prompt.txt`。

### 5. 页面未空闲时直接 `halt()` 杀掉长连接，而非单次快速回退
- **位置**：`GeminiForge-SR/extension/content.js`（L268–L269）
- **原因**：
  - 收到 `msg.kind === "advise"` 时，如果当前输入框有残留草稿/附件，或者 Gemini 仍在回复上一条（比如用户刚点完发送 `[SR-ADV-SETUP]` 初始化消息还没回复完，`stopButton()` 存在），`content.js` 直接调用 `halt()` 销毁整个连接，而不是仅对本次请求返回回退错误。
- **修复建议**：
  - 改为向 `background.js` 回传 `{kind: "advise_result", req_id: msg.req_id, error: "advisor_not_ready"}`，让 M7A 本次自动走回退规则，同时保持 `advisor` 长连接不中断。

### 6. `schemas.py` 与 `advisor.txt` 的槽位正则和 `choice_pick` 索引边界不一致
- **位置**：
  - `m7a_advisor/schemas.py`（L31、L145）
  - `GeminiForge-SR/extension/advisor.txt`（L25、L28）
  - `m7a_advisor/context_builder.py`（L156）
- **原因**：
  1. `_SLOT_RE = re.compile(r"^[fbn]\d{1,2}$")` 漏掉了后台槽位 `r`（`r1..r9`，参见 `cw_play.py` 与 `AGENT_PLAYBOOK.md`），导致模型给出后台换位或穿装备指令时会被 `schemas.py` 过滤丢弃；`advisor.txt` L28 也未说明 `r1～r9`。
  2. `choice_pick` 中 `schemas.py` L145 校验 `range(0, 8)` 允许 `0`，但 `advisor.txt` L25 写明 `index 从 1 开始`，且 `context_builder.py` L156 生成的选项编号也是从 `1` 开始（`1.选项`）。两者相差 1，M3 接入时极易出现 off-by-one 误选。
- **修复建议**：
  1. `_SLOT_RE` 改为 `^[fbrn]\d{1,2}$`（或按实际 M7A 槽位命名明确 `f/b/r`），并在 `advisor.txt` 补齐 `r1～r9 后台`。
  2. 将 `choice_pick` 统一为 **1-based**（`range(1, 9)`），与 `advisor.txt` 和 `context_builder.py` 保持一致，并更新对应单测。

---

## 三、P2 遗漏

### 7. `client.py` 未透传 `timeout_sec` 参数到 `bridge.py`
- **位置**：
  - `m7a_advisor/client.py`（L105–L107）
  - `GeminiForge-SR/bridge.py`（L271）
- **原因**：
  - `bridge.py` 支持读取 `req.get("timeout_sec", ADVISOR_TIMEOUT)`，但 `client.py` 构造 `payload` 时没有携带 `"timeout_sec": budget`，导致调用方传入自定义 `timeout`（如 `15s` 或 `60s`）时，`bridge.py` 端仍按固定 `45s` 等待。
- **修复建议**：
  - 在 `client.py` L105–L107 的 `payload` 中加入 `"timeout_sec": budget`。

---

## 四、修复后验收要求

1. **重新部署到专用浏览器运行目录**：
   - 运行 `/Volumes/MX5002T/data/venvs/sr-venv/bin/python GeminiForge-SR/install.py dedicated`
   - 确认 `diff -rq GeminiForge-SR/extension "$HOME/Library/Application Support/GeminiForge-SR/runtime/adapter/extension"` 无差异（包含新增的 `advice.js` 与 `advisor.txt`）。
2. **补齐测试并全部通过**：
   - 建议在 `GeminiForge-SR/tests/` 中补充覆盖上述 P0 场景的回归测试（`advise_arm` 后不向页面发 `result`、转发帧含 `scene`、`advise_result` 后恢复 3600s 计时器、`content.js` 的 `advisor` 链路）。
   - 重新运行：
     - `/Volumes/MX5002T/data/venvs/sr-venv/bin/python -m unittest discover -s GeminiForge-SR/tests -q`
     - `/Volumes/MX5002T/data/venvs/sr-venv/bin/python -m unittest discover -s m7a_advisor/tests -q`
     - `/Volumes/MX5002T/data/venvs/sr-venv/bin/python -m unittest discover -q`（在 `starrail/` 根目录）
     - `node GeminiForge-SR/tests/advice_test.js && node --check GeminiForge-SR/extension/*.js`
