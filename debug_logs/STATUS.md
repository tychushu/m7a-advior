# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9d 57050046 实机验证（tx297 verified、restore_swap 回滚、tx299 F2→B1 verified），新增银狼LV.999「我来当（？）策划」HACK 叠层 mv 回执/换人核销与未选红条门控

- 日志包为 `R9d_57050046_v4-live-02recover核销tx297verified_resume回滚B1至F2并验证F2至B1_tx300银狼B8至F2触发我来当策划HACK叠层mv回执unknown保留锁_20261225_2315.zip`，实测 `57050046`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **`57050046` 已实机验证项**（已清理已闭环的 `R9c_*.zip`）：
  - `recover` 2 轮（5.56s）核销 `tx297` 为 `verified` 并保留 `interrupted_swap`；
  - `resume` 自动执行 `restore_swap()`（`tx298` `mv ["B1", "F2"]` `verified`，干净回滚）；
  - 新换人第一步 `tx299`（`mv ["F2", "B1"]`）`verified`；
  - `t143` 全量 `SHOP` 请求中 17 项 `locked_synergies` 与 7 项实时 `traits` 完整透传且合法。
- **阻塞根因（`1-6` `tx300` `mv ["B8", "F2"]`，换人 `swap ["B8", "F2"]` 第二步）**：
  1. 实机将 `银狼LV.999` 从 `B8` 移至 `F2` 后触发 `Page.HACK`「我来当（？）策划 / 请选择一个骇入效果」叠层；`edge_board.receipt()` 未包含 `HACK` 特殊转场，`recover()` 与 `Executor.run()` 也未把 `HACK` 纳入备席叠层核销/重规划集合，导致 `tx300` 卡在 `unknown`；
  2. **主动预修复（`HACK` `pick` 隐患）**：实机 `HACK` 截图（`23-09-22` / `23-11-00`）显示未选卡片时「确认选择」按钮仍为亮白，但上方出现红底提示条 `(1320, 529, 1655, 560)`（「请选择骇入效果」，OCR 误读为「请选择孩入效果」）；且暗化模态会压暗右上角 `BOARD_HP`，存在多帧抖动风险。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_board.py`、`adapter.py`、`executor.py`：
     - 新增 `Roster.hack_view()`、`hack_move_issue()`，并在 `receipt()` / `adapter._visible()` / `_observe()` / `recover()`（作为 `_front_swap_second` 核销）/ `Executor.run()` 中完整接入 `Page.HACK`。
  2. `tasks/weekly/currency_advisor/edge_perception.py`、`edge_events.py`：
     - 新增 `Frame.hack_unselected_prompt()`（结合文字与红底提示条像素判定，容忍 OCR 误读 `孩`），门控 `edge_events._confirm()`；
     - 在 `edge_events.read()` 中对 `Page.HACK` 省略暗化 `BOARD_HP`，避免多帧核验抖动。
  3. 回归单测：`tests/test_tasks/test_advisor_edge.py` 新增 `test_hack_move_receipt_and_front_swap_recovery`；`tests/test_tasks/test_advisor_special_choices.py` 新增 `test_hack_unselected_red_prompt_blocks_confirm_until_card_selected`。
- **离线验证**：
  - 全量 pytest：既有 `2140` 项 + 新增 `2` 项全部通过（共 `2142 passed`，`0 failed`；首跑新增测试缺 `replace` 导入已补齐并重跑通过）。
  - 实机原图（`error_2026-12-25_23-09-22_518659.png`、`error_2026-12-25_23-11-00_446009.png`）+ 真实 SQLite 临时副本离线回放（未改真实账本）：
    - 两张原图 `hack_unselected_prompt()` 均为 `True`、`_confirm()` 均为 `None`；
    - `recover()` 直接返回 **`"verified"`**，`pending=None`、`tx300.status="verified"`、`interrupted_swap=None`（换人锁干净关闭）；
    - `backend.read()` 返回 `page="HACK"`、`choice_kind="骇入效果"`、`allowed=("pick",)`、`hp=None`、`gold=24`、`level=5`、`exp=(6, 20)`、`empty=("B3","B5","B6","B8","B9")` 及 2 个选项。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `1-6` 存档（若空闲超时断开，请仅经「继续进度」重连回 `1-6`，**切勿开新局或手动点击任何 HACK 选项/确认按钮**）；
  3. 先运行 `recover`：**预期直接核销 `tx300` 为 `verified` 并关闭 `interrupted_swap`（exit 0 / `verified`，`pending=[]`，`interrupted_swap=false`）**；
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）：由顾问决策并点选 HACK 效果（若重连后已在 `BOARD` 则直接继续备战），继续推进 `v4-live-02` 至 `3-7` 结算。

## v4-live-01 整局通关闭环（3-7 胜利），准备新一轮全流程测试

- **上一局结果**：`v4-live-01`（`v4-live-01/3fd9eae39b034a8ca7e247c69df32d55`）已在 `3-7` 击败最终首领并确认整局胜利（`outcome=true`）。
- **已验证并关闭的修复**（`4c83555d` → `3562a8c9`）：
  - 商店与角色名 OCR 局部复读与归一化（`5136ae27`、`4c83555d`、`2ea84a04`）；
  - 等级局部裁剪复读与经验斜杠误读修复（`42edcefe`、`0474b976`、`52bd2924`）；
  - 出售详情滑入装备与开详情预检单帧抖动容错（`29b8ddcb`、`c5bec41a`）；
  - 巡海游侠任命浮层（`RANGER`）`mv` 回执与青色站位方块识别（`ab1aa8ca`、`b540a294`）；
  - 满装 5 费暖金光底栏、`金-非金-金` 3 件套与青色护盾光晕下的 5 费底栏 / 银框装备识别（`fd0d3f06`、`b060ee5a`）；
  - 亮框空心站位图标误判修复、`focus()` 后 `swap` 复验、`rolled_back` 自动重规划（`2885d768`）；
  - `_bench_as_front` 前排→备席逆向校正与跨格肖像碰撞费用过滤（`3562a8c9`）。
- **本次开测前补充修复**：
  1. **未解锁羁绊目标与实时羁绊同步**：
     - `tasks/weekly/currency_advisor/objectives.py`：`locked_synergies` 组数上限由 `16` 扩至 `24`，可完整容纳 17 项未解锁图鉴羁绊目标；
     - `tasks/weekly/currency_advisor/edge_perception.py`：`Frame.board_traits` 新增左侧羁绊栏 `(60, 200, 240, 820)` 官方 S2 34 羁绊名匹配，补齐实时 `traits` 透传；
     - 本机目标文件：`/Volumes/MX5002T/data/Documents/starrail/March7thAssistant/userdata/advisor_goals.json`（已忽略进 git，通过 `M7A_ADVISOR_GOALS` 注入）。
  2. **3-7 终局花光金币提示**：
     - 更新 `GeminiForge-SR/extension/advisor.txt`（已同步部署至 `runtime/adapter/extension/advisor.txt`），明确要求 `3-7` 出战前设 `rg=0` 并尽量花光剩余金币刷店提升星级/战力、穿戴可用成品或使用剩余道具，以及在战力允许时优先达成 `locked_synergies` 中任一未解锁羁绊目标。
  3. **备席武装箱弹出 `CHOICE` 顺滑转交**：
     - `tasks/weekly/currency_advisor/edge_board.py`：`_detail()` 在等待详情页时若直接切入 `Page.CHOICE`（如点击备席「进阶武装箱」），立即抛出 `ViewChanged` 交还 `MatchFlow` 进入 `choice_pick`，避免 15s 超时退出。
- **本机执行 Agent 新一轮全流程测试启动指引**：
  1. 拉取最新 `main`；
  2. **重载 Chrome for Testing 中的 GeminiForge-SR 扩展**（或重启 `start_advisor.sh`），并在**全新**关联 Notebook 的 Gemini 对话中点击连接并手动发送最新 `[SR-ADV-SETUP]` 初始化草稿（确保新规则生效）；
  3. 启动参数使用新的 `M7A_ADVISOR_MATCH`（如 `v4-live-02`），并注入 `M7A_ADVISOR_GOALS`：
     - `MARCH7TH_BROWSER_TYPE=edge`
     - `M7A_GEMINI_ADVISOR=1`
     - `M7A_ADVISOR_SCOPE=main`
     - `M7A_ADVISOR_MATCH=v4-live-02`
     - `M7A_ADVISOR_MODE=execute`（续跑时改 `resume`）
     - `M7A_ADVISOR_SOCKET="$HOME/Library/Application Support/GeminiForge-SR/advisor.sock"`
     - `M7A_ADVISOR_KB_DIR="/Volumes/MX5002T/data/Documents/starrail/knowledge"`
     - `M7A_ADVISOR_GOALS="/Volumes/MX5002T/data/Documents/starrail/March7thAssistant/userdata/advisor_goals.json"`
     - `M7A_ADVISOR_STATS=1`

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
