# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9c 094bce67 实机验证（tx291 verified、restore_swap 回滚、备席武装箱 CHOICE 顺滑转交），修复同回合售卡后残留名册项与最左备席 B1 前排投影横偏

- 日志包为 `R9c_094bce67_v4-live-02recover核销tx291verified_resume恢复换人至F2并验证备席武装箱choice_pick_tx297mvF2toB1实际生效回执unknown保留锁_20261225_2233.zip`，实测 `094bce67`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **`094bce67` / `4d67f238` 已实机验证项**（已清理已闭环的 `R9b_*.zip`）：
  - `recover` 2 轮（5.7s）核销 `tx291` 为 `verified` 并清锁；
  - `resume` 自动执行 `restore_swap()`（`tx292` `mv ["B9", "F2"]` `verified`，干净回滚）；
  - 备席武装箱 `B1`/`B6` 均顺滑转交 `CHOICE` → `choice_pick`（`tx293`/`tx294` 2/2 `verified`，零 15s 超时）；
  - 17 项 `locked_synergies` 与 7 项左侧栏实时 `traits` 均已在顾问请求中实测出现；
  - 同回合出售 `tx295`（`s 5` 托帕&账账 `1★ g=0`）与 `tx296`（`s 3` 黑天鹅）均 `verified`。
- **阻塞根因（`1-6` `tx297` `mv ["F2", "B1"]`，换人 `swap ["B4", "F2"]` 第一步）**：
  - 实机已将 `F2`（`托帕&账账 1★ gear=1 eq=('折叠小刀',)`）成功移至 `B1`（`4/5`，`gold=24`，`HP=88`）；
  - 存在两个独立根因：
    1. **实机模式（`mark != None`）**：`tx295`（`s 5`）与 `tx296`（`s 3`）核实出售后未从 `Roster.entries` 移除已售槽位，`tx297` 执行 `identify(B1)` 时 `_unique_moved_match()` 仍将空位 `B5` 视作残留同名卡并拒认 `B1`；
    2. **对账模式（`mark = None`）**：`_bench_as_front` 未校正 1080p 备席卡面横向偏移（`shift = (bench_x - 960) / 400`），导致最左备席 `B1(x=440)` 的摘要海明距离达 `34 > 24`。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_board.py`：
     - 更新 `_bench_as_front(area, source_x, bench_x=960)`：加入 `shift = (bench_x - 960) / 400`（`sx=1.08`, `sy=0.97`, `tx_c=47.0`, `ty_c=54.5`），并在 `_matches()` 中传入 `x`；
     - 新增 `Roster.evict(slot)` 移除已核实出售的原位记录。
  2. `tasks/weekly/currency_advisor/adapter.py` & `tasks/weekly/currency_advisor/executor.py`：
     - 新增 `EdgeBackend.commit_verified(op)`（仅在 `op.code == "s"` 时调用 `self.roster.evict(f"B{op.arg}")`），由 `Executor._step()` 仅在交易正式落定 `verified` 后调用（不在 `verify()` 首轮轮询内提前剔除，也不改写 `mv` 后的 `unit.slot`）。
  3. `tests/test_tasks/test_advisor_edge.py`：新增 2 项回归单测覆盖最左/最右备席 `bench_x` 的 `_bench_as_front` 恢复，以及已核实出售才调用 `commit_verified` 剔除残留同名卡。
- **离线验证**：
  - 全量 pytest：既有 `2138` 项全绿 + 新增 `2` 项全绿（`2140 passed`，`0 failed`）。
  - 原图离线回放（真实 SQLite 临时副本，未改真实账本）：
    - 全部 3 张实机 `F* → B*` 原图 `mark=None` 均通过：`tx235 F3→B6 (x=1065)`、`tx291 F2→B9 (x=1440)`、`tx297 F2→B1 (x=440)` 均为 `True`；
    - 实机模式（`mark != None`）`tx297`：`evict("B5")`/`evict("B3")` 前 `identify(B1)` 为 `None`，后唯一识别为 `托帕&账账 1★ gear=1 eq=('折叠小刀',)`；
    - 对账模式（`recover(rollback_swap=False)`）：`tx297` 核销为 `verified`（`pending=None`），保留 `interrupted_swap`（`incoming=B4, outgoing=F2, spare=B1`），且 `restore_swap()` 前置盘面比对 `positions_ok=True` 与 `_matches_swap_receipt()` `receipt_ok=True`。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 保持 Edge 停在原 `1-6 BOARD` 画面（`F2` 空位、`B1` `托帕&账账 1★ gear=1`、`4/5`、`gold=24`、`HP=88`）；
  3. 先运行 `recover`：**会核销 `tx297` 为 `verified`（`pending=[]`），但因 `interrupted_swap=true`（只读 `recover` 不主动拖动回滚）按预期返回 `"unknown"` / exit 1**。请确认 `ledger status` 显示 `pending=[]` 且 `interrupted_swap=true`；
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）：会自动执行 `restore_swap()`（`mv ["B1", "F2"]` 回滚），清除 `interrupted_swap`，并继续推进 `v4-live-02` 至 `3-7` 结算。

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
