# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R6y`）已清理，需要追溯可查看 git 历史。

## R6z 3afdf20a 与 f708bd82 实机验证通过进 3-2 棋盘，放宽顾问超时至 90s/120s 并补齐随便骰子·特权模板与未知成品拦截

- 日志包为 `R6z_2e8bd04b_3afdf20a实机验证tx170自动no_effect清锁_tx171-174通过回3-2棋盘51金_turn89prep_plan_exchange超时_20261225_0743.zip`，实测 `2e8bd04b`。SHA-256 为 `0265816f1f58cef48ea43cd21dd76af5dbb4c1f730f1edd1ae92b95b434c372f`。
- **`3afdf20a` 与 `f708bd82` 实机验证通过**：
  - `tx170`（`3-2 GARDEN pick:1`）在 `-1022` 重连丢失高亮后，自动只读 `recover` 第 3 轮（`6240ms`、`trigger=garden_unselected_unchanged`）结案为 `no_effect` 并清空 `pending`；
  - 随后 `tx171`（奇兽花园努努斯双步点击）、`tx172`（机心巧匠）、`tx173`（投资策略右重选）、`tx174`（`精密拆装·彩`）全部 `verified`，回到 `3-2` 备战棋盘（HP94、金币 51、Lv.9 14/84、9/9、`pending=[]`、`interrupted_swap=false`、174 条）。
- 阻塞根因（经 R6z 日志、`bridge.log` 与 `error_2026-12-25_07-40-09_414835.png` 复核）：
  1. **`turn 89 prep_plan` 60s `exchange` 超时取消**：`bridge.log` 记录 `2026-12-25T07:40:09 prep_plan ok=False ms=60001 err=advisor_cancelled`，而 Chrome 页面随后已出现合法 JSON 回复（`{"t":89,"ms":2,"rg":50,...}`）；M7A `protocol.py`/`session.py`/`controller.py` 与 `GeminiForge-SR` `bridge.py`/`content.js` 均卡在 `60s` 上限，`background.js` 仅 `90s`。
  2. **下一轮必然被拒的 `{"eq":["未知成品","R3"]}`**：`error_2026-12-25_07-40-09_414835.png` 右侧背包第 1 格 `(1844, 248)` 为 `精密拆装·彩` 刚给出的 `随便骰子·特权`，此前缺少实时模板，在 `a820=True` 下识别为 `None` → `"未知成品"`（第 2 格 `(1844, 325)` 为 `蓝钻`）。同时 `protocol.py` 未提示 `"未知成品"` 不可用于 `eq/craft/use`，`planner.py` 在 `craft` 配方查询之后才拦截 `"未知成品"`。
- 修复 `95f88a61`（已同步 `March7thAssistant/GeminiForge-SR/`、顶层 `GeminiForge-SR/` 并部署至本机 `runtime/adapter/`）：
  1. **端到端放宽长对话顾问超时至 `90s` 请求 / `120s` 硬上限**：
     - `tasks/weekly/currency_advisor/protocol.py`：`timeout <= 60` → `timeout <= 120`；
     - `tasks/weekly/currency_advisor/session.py`：`min(60, timeout)` → `min(120, timeout)`；
     - `tasks/weekly/currency_advisor/controller.py`：非 `single_step` `SocketAdvisor` 的 `prep_plan`/`choice_pick` 请求由 `60s` 放宽至 `90s`（`shop_decision`/`single_step` 仍限 `45s`，`analyze()` 仍限 `60s`）；
     - `GeminiForge-SR/bridge.py`：`ADVISOR_TIMEOUT_MAX = 120.0`；`extension/content.js`：`clampDeadline` 上限 `120000`；`extension/background.js`：单请求 `expire(s, 150)`；同步更新 `tests/test_advisor.py` 与 `tests/advisor_wiring_test.js`。
  2. **补齐 `随便骰子·特权` 模板与 `"未知成品"` 拦截**：
     - 新增 `assets/images/screen/currency_wars/s2_live_privileged_dice.png`（从 `error_2026-12-25_07-40-09_414835.png` 裁切 `(1844±24, 248±24)`），并在 `tasks/weekly/currency_wars_ui.py` `_equipment_icon_patterns()` 注册 `("随便骰子·特权", "s2_live_privileged_dice.png")`；
     - `tasks/weekly/currency_advisor/protocol.py`：当 `inventory` 含 `"未知成品"` 且开放 `eq`/`craft`/`use` 时（受 UTF-16 `4000` 长度保护），附加提示 `未知成品不可用于 eq/craft/use。`；
     - `tasks/weekly/currency_advisor/planner.py`：在 `craft` 配方查询前显式拒绝 `"未知成品"`（报 `未知成品不可用于 eq/craft/use`）。
  3. **已清理已闭环历史包**：移除已被 `R6z` 实机验证闭环的 `R6t`–`R6y` 共 6 份 ZIP 日志包。
- 离线验证：
  - M7A 顾问与 S2 测试集（`test_advisor_*.py`、`test_advisor_input.py`、`test_currency_wars_s2.py`）：首次运行 `2077 passed, 1 failed`（新增 `test_planner_rejects_unknown_item_with_explicit_reason` 暴露 `planner.py` 顺序问题）；调整 `planner.py` 后复测 `test_advisor_runtime.py` **`132 passed in 0.94s`**（合并全部 `2078` 项通过）。
  - `GeminiForge-SR` 测试集（顶层目录运行）：Python `48 tests OK`，`advisor wiring: 24 tests passed`，`advice.js: 2 tests passed`。
  - R6z 1080p 原图离线回放（`error_2026-12-25_07-40-09_414835.png`，`edge_perception.Frame.from_ocr` + `a820=True`）：`page=Page.BOARD stage=3-2 gold=51 hp=94 level=9 exp=(14, 84) cap=(9, 9)`，`inventory_raw=(((1844, 248), '随便骰子·特权'), ((1844, 325), '蓝钻'))`，`enriched.inventory=('随便骰子·特权', '蓝钻', '冶金炉')`（零 `"未知成品"`），`enriched.tools=(('冶金炉', 3),)`（注：离线回放中未命中 `拆装扳手`/`精密拆装扳手` 模板，与本次改动范围无关，留作后续观察）。
  - 已执行 `install.py dedicated` 部署至 `~/Library/Application Support/GeminiForge-SR/runtime/adapter/`，并 `diff -q` 校验 `bridge.py`、`content.js`、`background.js`、`manifest.json`、`advisor.txt`、`popup.html`、`popup.js` 全部一致。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本机仓库与 `runtime/adapter/` 均已包含 `95f88a61`；**请在 Chrome 9333 中重载 GeminiForge-SR 扩展并重连同一个 Notebook 标签页**（自动显示「已续接当前顾问对话」，**不要**新建对话或重发初始化），使在运行的 `bridge.py` 与 `content.js` 生效 `120s` 上限；
  2. 保持 Edge 窗口可见（`visibilityState === "visible"`），确认原局 `3-2` 棋盘现场（HP94、金币 51、Lv.9 14/84、9/9、`pending=[]`、`interrupted_swap=false`、174 条）；
  3. 直接运行 `resume` 推进 `3-2` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
