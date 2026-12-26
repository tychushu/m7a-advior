# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9b a726a41e 实机验证（tx269 verified、1-1→1-6 通过、17 项 `locked_synergies` 与实时 `traits` 通过），修复 `F2→B9` 同名带装前排移回备席碰撞

- 日志包为 `R9b_a726a41e_v4-live-02recover核销tx269verified_resume推进1-1至1-6_tx291换人首步F2mvB9实际生效回执unknown保留锁_20261225_2208.zip`，实测 `a726a41e`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **`a726a41e` 已实机验证项**（已清理已闭环的 `R9a_*.zip`）：
  - `recover` 2 轮（5.6s）核销 `tx269` 为 `verified` 并清锁；
  - `resume` 连续推进 `1-1 → 1-2 → 1-3 → 1-4 → 1-5 → 1-6`（`tx270`–`tx290` 共 21 笔动作全部 `verified`，`t130`–`t139` 共 10 次顾问请求全部合法，`valid_rate: 1.0`）；
  - 17 项 `locked_synergies` 与左侧栏实时 `traits` 均已通过实际请求验证。
- **阻塞根因（`1-6` `tx291` `mv ["F2", "B9"]`，换人 `swap ["B4", "F2"]` 第一步）**：
  - 实机已将 `F2`（`托帕&账账 1★ gear=1 eq=('折叠小刀',)`）成功拖至 `B9`；
  - 实机 `mark != None` 时，`B9` 同时命中 3 张同名 `托帕&账账`（`F2 1★ gear=1`、`B4 3★ gear=0`、`B5 1★ gear=0`）；
  - 原 `Roster.identify()` 落入 `_equipped_copy()`，因三处限制拒认 `B9`：① `occupied - entries` 包含未开启备席宝箱/特殊卡（`B1`/`B6`/`B7` 的 `stars=None`）；② 硬编码 `source.startswith("R")` 排除了前排 `F2`；③ 硬编码 `len(copies) != 1` 排除了场上存在 2 张及以上其他同名卡的情况。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_board.py`：
     - 新增 `Roster._unique_moved_match()`：同名多卡命中肖像时，若唯一候选项星级与装备件数精确匹配、费用与站位一致、原位已空且其余同名卡仍在原位未变，直接确认该移动来源；
     - 硬化 `Roster._moved_copy()`：过滤备席未开启宝箱/无星标占位（`stars is None`），并放行 `F* → B*` 前排撤回。
  2. `tests/test_tasks/test_advisor_edge.py`：新增 2 项回归单测覆盖 `tx291` 同名带装前排移回备席及含未开启宝箱的前排 `gear=0` 同名卡移动。
- **离线验证**：
  - 全量 pytest：`2137 passed in 25.76s`。
  - 原图离线回放（`error_2026-12-25_22-06-14_392837.png` + 真实 `tx291` 临时 SQLite 副本）：
    - 实机模式（`mark != None`）：`B9` 唯一识别为 `托帕&账账 1★ gear=1 eq=('折叠小刀',)`；
    - 对账模式（`mark = None`）：`tx291` 核实为 `verified`（`pending=None`），且 `restore_swap()` 前置盘面比对与 `_matches_swap_receipt()` 全部为 `True`。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 保持 Edge 停在原 `1-6 BOARD` 画面（`F2` 空位、`B9` `托帕&账账 1★ gear=1`、`4/5`）；
  3. 先运行 `recover`：**会核销 `tx291` 为 `verified`（`pending=[]`），但因 `interrupted_swap=true`（只读 `recover` 不主动拖动回滚）按预期返回 `"unknown"` / exit 1**。请确认 `ledger status` 显示 `pending=[]` 且 `interrupted_swap=true`；
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）：会自动执行 `restore_swap()`（`mv ["B9", "F2"]` 回滚），清除 `interrupted_swap`，并继续推进 `v4-live-02` 至 `3-7` 结算。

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
