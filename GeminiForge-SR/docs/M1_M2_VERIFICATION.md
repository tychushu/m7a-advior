# M1 / M2 阶段验证记录

对应 [M7A_GEMINI_WEB_PLAN.md](M7A_GEMINI_WEB_PLAN.md) 的 M1（GeminiForge-SR 双向推送改造）
与 M2（`m7a_advisor/` 决策客户端与知识库融合）。本记录只写实际跑过的命令与结果；
凡是未在本机验证的内容，都在第 5 节明确列出。

日期：2026-12-17 · 版本：GeminiForge-SR v1.3.0 · 环境：macOS Apple Silicon，Python 3.13.15，Node v26.8.1

---

## 1. 测试结果

| 套件 | 命令（工作目录） | 结果 |
|---|---|---|
| 原有 `GeminiForge-SR` 测试 | `P -m unittest discover -s tests -q`（`GeminiForge-SR/`） | **38 通过**（原 9 + 新增顾问 29） |
| 上级项目回归 | `P -m unittest discover -q`（`starrail/`） | **42 通过**（与改造前一致，未受影响） |
| `m7a_advisor` 离线测试 | `P -m unittest discover -s m7a_advisor/tests -q`（`starrail/`） | **37 通过**（M2 期间为 36，加 1 项异常分支后 37） |
| 顾问回复解析 | `node tests/advice_test.js`（`GeminiForge-SR/`） | **17 通过** |
| 全部 JS 语法 | `node --check extension/*.js` | 通过 |

`P = /Volumes/MX5002T/data/venvs/sr-venv/bin/python`

回归基线：改造前 `GeminiForge-SR` 为 9 项、上级项目为 42 项，均通过；改造后两者仍通过。

## 2. 阶段产出

### M2 · `m7a_advisor/`
- `__init__.py` — 唯一对外入口 `advise(scene, state, image, ...)`；任何失败都返回 `fallback: True`，不抛异常。
- `client.py` — `advisor.sock` 客户端：连接探测、45s 默认 / 60s 上限硬超时、断线即刻回退。
- `schemas.py` — 4 类决策的严格校验与越界过滤，丢弃项写入 `dropped` 供日志追溯。
- `context_builder.py` — 复用 `../cw_lookup.py` 与 `../play_journal.md`，单次文本硬上限 1500 字。
- `fallback.py` — 各场景的中性回退结果。
- `tests/test_advisor.py` — 37 项，全部离线（Mock socket / 真实 AF_UNIX 往返，不需要 M7A 或游戏）。

### M1 · `GeminiForge-SR` v1.3.0
- `bridge.py` — 新增 `Adviser` 经纪人：`advisor.sock`（`0600`，仅顾问会话激活时存在）、推送队列、硬超时、失败即回退；`advise_arm` / `advise_stop` / `advise_result` 三个控制消息不触碰游戏驱动、不取游戏租约。
- `extension/background.js` — `advisor` 模式：长连接、推送转发、`advised_result` 回传；**顾问会话的游戏输入许可恒为 false**。
- `extension/content.js` — 上传截图 → 发送 `[SR-ADV-<req_id>]` → 等待回复稳定 → 解析严格 JSON → 回传。
- `extension/advice.js`（新增）— 顾问回复解析器，纯函数、可在 Node 中单测；不在 `content.js` 内联。
- `extension/advisor.txt`（新增）— 顾问系统指令与四类 JSON 格式。
- `extension/popup.html` / `popup.js` — 新增「M7A 决策顾问」选项与说明。
- `install.py` — 部署清单加入 `advice.js`、`advisor.txt`（35 个文件全部存在，已校验）。

## 3. 关键行为验证（端到端链路）

以真实 `m7a_advisor.advise()` → Unix socket → 真实 `bridge.Adviser` → 模拟网页 应答的链路实测：

| 场景 | 结果 |
|---|---|
| 正常决策 | 0.09s 返回 `fallback: False`，`buy_slots: [1]` |
| 完整上下文往返 | 0.05s 返回，`index: 2` |
| 模型给越界值（`buy_slots: [9,0]`） | `fallback: True`，`error: invalid_decision:shop_decision 无有效动作` |
| 网页回普通文字（非 JSON） | `fallback: True`，`error: advisor_not_json` |
| 网页一直不回复（timeout=1s） | 1.02s 返回 `fallback: True`，`error: timeout` |
| 无顾问会话（socket 不存在） | 0.05s 返回 `fallback: True`，`error: advisor_not_connected`，`unattempted: True` |

另有 `serve()` 级集成测试：`advise_arm` 建立 socket → M7A 经 socket 提问 → 推送帧完整出现在扩展侧管道 → `advise_result` 回填 → socket 调用方拿到决策。该测试同时覆盖「顾问线程与主循环共写 stdout 不串帧」。

## 4. 护栏核对

- **无新增监听端口**：`grep -nE 'AF_INET|listen\(|HTTPServer'` 在 `bridge.py`、`m7a_advisor/*.py` 中仅命中 `server.listen(4)`（AF_UNIX）。CDP 9222 未改动。
- **socket 权限**：实测 `oct(st_mode & 0o777) == 0o600`；`stop()` 后文件消失。
- **顾问模式不能操作游戏**：`background.js` 中 `permitted` 对 `advisor` 恒为 `false`；`bridge.py` 的顾问控制消息不进入 `GameDriver` / `_operation` 路径（有测试以 `AssertionError` 桩验证未被调用）。
- **截图仍经 `prepare()`**：转发图实测被重编码为 1280×720 且底部遮黑；1024×768 或非图片二进制被拒（`advisor_image_rejected`），不外发。
- **`bridge.log` 不落图像与正文**：仅记录 `req_id` / 场景 / 耗时 / 结果，沿用原有 `_log_call` 白名单字段。
- **`AGENTS.md` 写入边界**：本次未改动 `play_journal.md`、`strategy_memory.md`、`AGENTS.md`、`knowledge/`；`context_builder` 只读引用 `cw_lookup` 与 `play_journal` 的「目标」行，不写入。

## 5. 尚未验证（明确列出，不作为已达成）

1. **真实网页版 Gemini 交互**：未登录真实 Gemini，未验证 `parseAdvice` 在 Gemini 真实 DOM（`section[data-test-id="model-response"]`）上的表现，也未验证真实的图片上传许可弹窗流程。
2. **浏览器端到端**：本机未安装 Playwright，`tests/browser_smoke.py` 未运行；新增的顾问链路目前由 Python 层与 Node 纯函数测试覆盖。
3. **真实 M7A 联调（M3）**：Hook 尚未埋入 M7A；上游已克隆到 `March7thAssistant/`（`c0e3d55`）并核对了真实数据模型（`Zone = front|back|bench`、商店 5 槽位、`Offer.column`、`Board.exp` 为二元组），但**未做任何 M7A 侧改动**，`patches/m7a_hooks.patch` 未生成。
4. **Game/Browser 驱动选型（M0）**：未验证 Edge/Integrated Chrome 下的登录态、OCR、截图与输入兼容性。
5. **实局验收（M4）**：未在真实对局中统计调用次数、耗时、回退率。
6. **计划中的字段名与实际 M7A 模型的差异**：计划 §3.3 的 `state` 示例（如 `"xp": "4/10"`、`shop_cards[].slot`）按计划实现了，但真实 M7A 的 `Board` 用 `exp: tuple[int,int]`、`Offer.column`。M3 接入时需要一层适配（属计划允许的 `m7a_advisor` 职责），届时再按实际签名调整 `context_builder`。

## 6. 下一步（M3 起）

1. 在 `tasks/weekly/currency_wars*.py` 定位 4 个决策点，埋入受 `M7A_GEMINI_ADVISOR` 控制的 Thin Hook（总改动 < 100 行），并生成 `patches/m7a_hooks.patch`。
2. 联调顺序：`opening_goal` → `choice_pick` → `shop_decision` → `roster_adjust`。
3. 异常注入回归：运行中关闭标签页、断网、非 JSON 回复、超 45 秒不回，确认 M7A 100% 回退且不重复买/卖。
