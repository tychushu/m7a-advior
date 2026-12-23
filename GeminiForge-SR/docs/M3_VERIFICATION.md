# M3 阶段验证记录（M7A 薄钩子埋点与联调）

对应 [M7A_GEMINI_WEB_PLAN.md](M7A_GEMINI_WEB_PLAN.md) 的 M3：在 M7A 的货币战争流程中埋入
受 `M7A_GEMINI_ADVISOR` 控制的 Thin Hook，并固化 `patches/m7a_hooks.patch`。

日期：2026-12-17 · 上游基线：`moesnow/March7thAssistant@c0e3d55`（2026-12-16）
环境：macOS Apple Silicon，Python 3.13.15，Node v26.8.1

---

## 1. 成果概览

| 项目 | 结果 |
|---|---|
| M7A 仓库改动 | **1 个文件**：`tasks/weekly/currency_wars.py`，**99 行**（96 增 / 3 删） |
| 计划预算 | `< 100` 行（plan §4）——**已满足** |
| 补丁固化 | `patches/m7a_hooks.patch`（166 行），`git apply --check` 通过，可在一棵干净的树上完整重放 |
| 逻辑位置 | 所有适配/校验/回退在 `m7a_advisor/`（`hooks.py`、`thin.py`），M7A 内只有调用点 |

## 2. 四类决策点落位（按真实代码，不是按计划假设）

计划 §4 只给了文件名，实际位置以上游 `c0e3d55` 为准，逐点核对后落位如下：

| 场景 | M7A 真实落点 | 钩子 |
|---|---|---|
| `opening_goal` | `_set_strategy_for_mode()` — 阵容来自 `strategy.LINEUPS`，本不是运行期选择 | `_adv` 在配置阵容之上按羁绊改选，只接受 `LINEUPS` 里已存在的 key |
| `shop_decision` | `_shop()` 内 `strategy.shop_purchase(...)` | `_adv_shop_purchase()`：顾问选栏目 → `pick_offer()` 复核余额 |
| `choice_pick` | `_choice_option()`（6 处调用共用） | 原实现重命名为 `_choice_option_native()`，外层包一层；`_adv_choice_option()` 只在标签能精确匹配时采用 |
| `roster_adjust` | `strategy.deployment()`（L3695）、`equipment_order()`（L3096） | `_adv_deployment()`、`_adv_equipment_order()` |

**与计划的差异（重要）**：计划 §3.3 假设 `state` 里有 `xp: "4/10"`、`shop_cards[].slot`、`f/b` 两套槽位；
真实 M7A 是 `exp: tuple[int,int]`、`Offer.column`、`Zone = front|back|bench` 三套槽位。
适配层在 `m7a_advisor/hooks.py` 里消化这些差异（`slot_name()` 把 `back` 映射为 `r`），M7A 侧不含任何映射代码。

## 3. 测试结果

| 套件 | 命令 | 结果 |
|---|---|---|
| GeminiForge-SR | `-m unittest discover -s GeminiForge-SR/tests -q`（`starrail/`） | **38 通过** |
| m7a_advisor + M7A 钩子 | `-m unittest discover -s m7a_advisor/tests -q`（`starrail/`） | **69 通过**（41 + 钩子 11 + 复审回归 17） |
| 上级项目回归 | `-m unittest discover -q`（`starrail/`） | **42 通过**（与基线一致） |
| 顾问回复解析 | `node tests/advice_test.js` | **17 通过** |
| 后台/页面联调 | `node tests/advisor_wiring_test.js` | **11 通过** |
| JS 语法 | `node --check extension/*.js` | 通过 |

P = `/Volumes/MX5002T/data/venvs/sr-venv/bin/python`

## 4. 三条硬性保证与其验证方式

### 4.1 开关关闭时与上游完全一致
- 子进程验证：未设 `M7A_GEMINI_ADVISOR` 时导入 `currency_wars`，`sys.modules` 中 **没有任何 `m7a_advisor` 模块**（`test_advisor_package_is_not_imported_without_the_flag`）。
- 只有字面量 `"1"` 生效：`""`/`"0"`/`"true"`/`"yes"`/`"2"` 均不启用（`test_only_the_literal_one_enables_it`）。
- 四个钩子在关闭时返回与上游**逐字段相等**的结果（`test_shop_purchase_matches_upstream` 等 4 项）。
- `_choice_option` 关闭时确认只调用一次 `_choice_option_native`（`test_choice_option_uses_the_native_branch`）。

### 4.2 顾问不回话时逐点回退
- 开关打开但顾问返回 `None`：钩子结果与上游相等（`test_every_hook_falls_back_when_the_bridge_is_silent`）。
- 顾问给出**无法核实**的移动（如不存在的槽位）：`resolve_moves()` 返回 `None`，钩子退回 `strategy.deployment()`（`test_advisor_moves_are_used_only_when_resolvable`）。
- 每次 `advise()` 失败都带 `fallback: True`，`thin.py` 的 `_guard()` 再把任何异常吞成 `None`——钩子不会把异常抛进对局循环。

### 4.3 改动预算与范围
- `test_hook_diff_is_within_budget`：断言 `git diff` 总行数 ≤ 100（当前 90）。
- `test_only_the_intended_file_is_touched`：断言 M7A 内只有 `tasks/weekly/currency_wars.py` 被改。
  （测试文件放在 `m7a_advisor/tests/`，**不向 M7A 仓库添加任何测试目录**。）

## 5. M1/M2 审查问题修复（`M1_M2_REVIEW_FIXES.md` 全部 7 项）

| # | 问题 | 修复 | 回归测试 |
|---|---|---|---|
| P0-1 | `advise_arm` 回执被当成工具结果转发给页面，约 50ms 内 `halt` | `background.js` 单独消费 `armed/disarmed/resolved/stale` 回执，不再下发页面 | `advisor_wiring_test.js` P0-1 ×3 |
| P0-2 | 转发丢 `scene`，首条顾问回复必失败 | 转发帧补 `scene`；`content.js` 改用 `advReq` 判定顾问轮次 | P0-2 ×3 |
| P0-3 | 首条决策后 90s 定时器未恢复，必断连 | `advise_result` 分支恢复 `badge("ADV")` + `expire(s,3600)` | P0-3 ×2 |
| P1-4 | 初始化提示词混入 `prompt.txt`，诱导输出 `gf_tool` | 只插 `advisor.txt` + 一句就绪指令 | 代码审查 |
| P1-5 | 页面忙时 `halt()` 杀掉长连接 | 改为回传 `advisor_not_ready`，本次回退不中断连接 | 代码审查 |
| P1-6 | 槽位正则漏 `r`；`choice_pick` 允许 `0`（配 1-based 会选错项） | `_SLOT_RE` 改 `^[frb]`；`range(1,9)`；`advisor.txt` 补 `r1～r9` | `test_backend_slots_are_accepted`、`test_choice_pick_index_bounds`、`test_choice_pick_first_and_last_option_are_distinct` |
| P2-7 | `client.py` 未传 `timeout_sec` | payload 增加 `timeout_sec: budget` | `test_request_payload_carries_the_budget` 等 2 项 + 真实链路实测 |

**P0 修复的有效性用「变异测试」证明过**：把每个 P0 修复单独回退后，对应测试立刻失败
（P0-1 → 1 项失败，P0-2 → 2 项失败，P0-3 → 1 项失败），说明这些测试确实能抓住原 Bug，而不是恰好通过。

`choice_pick` off-by-one 的实测：修复前 `index=0` 被接受，适配层会取到**最后一个**选项；
修复后 `0` 被拒，`1` 取第一个、`3` 取第三个（两项单测覆盖）。

## 5b. M3 复审 4 项问题修复

复审针对 M3 的 `hooks.py` 与补丁，4 项全部核实为真并已修复（`m7a_advisor/tests/test_m3_review.py`，17 项）：

| # | 问题 | 修复 | 验证 |
|---|---|---|---|
| P1-1 | 商店槽位用数组下标编号；买走 1 栏后 `offers` 少一张，编号与截图栏位错位，会买错牌 | 新增 `_wire_slot()` = `offer.column + 1`；`pick_offer()` 按同一口径匹配；提示词里的 `slot` 也用它 | `test_purchase_after_a_sale_does_not_shift_the_numbering`、`test_prompt_cards_use_column_numbers` |
| P1-2 | `_shop()` 每买一张就重问一次；且 `buy_slots:[]` + `roll:true` 会跌回 `shop_purchase()`，既丢刷新建议又误买 | 决策按**节点**缓存（不是按牌面列表，否则每次买完 key 都变）；`choose_purchase()` 不再把空 `buy_slots` 当"没答复"；M7A 侧用 `False`/`None` 双哨兵区分"没接通"与"顾问说不买" | `test_one_question_per_node_across_purchases`、`test_empty_buy_slots_is_a_decision_not_a_decline` |
| P1-3 | 同节点换位与配装各问一次 `roster_adjust`；实局可达 30～50+ 次请求 | `choose_roster()` 按棋盘指纹缓存（连"拒绝"也缓存，避免断连时每步重试）；`_reset_match_state()` 里 `reset_memo()` 保证新局不复用旧决策；配装过滤逻辑整体下沉到 `filter_equipment()` | `test_same_board_is_asked_once`、`test_decline_is_memoised_too`、`test_new_match_clears_the_memo` |
| P2-4 | 经验价格写在 `gift` 键，`context_builder` 只渲染 `extra`，从未发给 Gemini | 改用 `extra` | `test_price_is_rendered_into_the_prompt`（断言价格真的出现在最终提示词里） |

同样做了变异测试：分别回退这 4 个修复，测试失败 3/8/4/1 项，确认测试能抓住原缺陷。

**预算**：修复过程中 `_adv_equipment_order` 一度把 M7A 改动推高到 111 行，被 `test_hook_diff_is_within_budget` 拦下；把配装过滤逻辑移到 `m7a_advisor/filter_equipment()` 后回到 **99 行**（96 增 / 3 删）。这条预算断言确实在起作用。

**调用频次**：修复后按设计估算，单局为「商店每节点 1 次 + 换位/配装共用每节点 1 次 + 少量多选一」，落在计划的 5～12 次量级；但这只是设计推算，**未在实局测量**。

## 6. 部署

按审查要求执行 `install.py dedicated` 并 `diff -rq` 校验扩展目录一致（含新增 `advice.js`、`advisor.txt`）。

**部署目标已确认**：本机真实 `$HOME` 就是 `/Volumes/MX5002T/data`
（`dscl . -read /Users/tycushu NFSHomeDirectory` 返回 `/Volumes/MX5002T/data`），
因此部署路径 `/Volumes/MX5002T/data/Library/Application Support/GeminiForge-SR/runtime/adapter/extension/`
就是专用浏览器实际加载的目录，**不是沙箱**。

- `diff -rq` 源目录 vs 部署目录：**无差异**（`exit 0`），`background.js` 含 `armPending`，`manifest.json` 为 1.3.0。
- 生效方式：重启「专用 Chrome for Testing」即可加载 v1.3.0。

（早前版本的本文档误称该路径为"沙箱"、称需在 `/Users/tycushu` 重装一次——那是错的，已更正。）

## 7. 尚未验证（明确列出）

1. **真实网页版 Gemini**：未登录真实账号，`parseAdvice` 未在 Gemini 真实 DOM 上验证；上传许可弹窗流程未验证。
2. **真实对局联调（M4）**：钩子已埋好并有离线测试，但**未在真实云·星铁对局中跑过**。四类决策的实际触发频率、耗时、回退率均无数据。
3. **Playwright 端到端**：本机未安装 Playwright，`browser_smoke.py` 仍未运行；`advisor_wiring_test.js` 用 stub `chrome` API 覆盖了消息传递，但不等于真实浏览器。
4. **`opening_goal` 的实际影响力有限**：M7A 的阵容来自 `config.yaml` 的 `currencywars_strategy`，钩子只能在已配置的策略集（`LINEUPS`）内改选。若用户只配置了一个策略，本钩子不会改变任何行为。
5. **浏览器驱动选型（M0）**：Edge / Integrated Chrome 的登录态、OCR、截图与输入兼容性仍未验证。

## 8. 下一步（M4）

1. 在真实用户环境重新部署，然后用 Mock/合成页面走一遍 `advisor` 全链路（本会话未做）。
2. 实局验收：跑 1～2 局，记录每局调用次数、平均耗时、回退率、策略执行准确度。
3. 异常注入回归：运行中关闭标签页、断网、非 JSON 回复、超 45 秒不回，确认 M7A 100% 回退且不重复买/卖。
4. 上游升级时按 `patches/m7a_hooks.patch` 重放，并重跑 `m7a_advisor/tests`（含 diff 预算断言）。
