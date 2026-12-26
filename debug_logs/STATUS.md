# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后开启新一轮全流程测试。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R8b`）已清理，需要追溯可查看 git 历史。

## R9a 4d67f238 实机验证（17 项 `locked_synergies` 透传与 `tx267`/`tx268` 通过），修复实机 `F1` `_front_as_bench` 匹配、`SHOP` `traits` 透传与「云上五晓」OCR 别名

- 日志包为 `R9a_4d67f238_v4-live-02新局execute_开局pick267买卡268verified_tx269景元mv回执unknown保留锁_20261225_2140.zip`，实测 `4d67f238`（新局 `v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **`4d67f238` 已实机验证项**：
  - 全新 Notebook 关联对话初始化正常（回复「顾问就绪」，角标 `ADV`）；
  - `choice_pick`(t128) 与 `prep_plan`(t129) 两条实际请求均完整携带全部 **17 项 `locked_synergies`**（与 `userdata/advisor_goals.json` 完全一致）；
  - `tx267`（`pick 2`）与 `tx268`（`b 4` 买「托帕&账账」）均 `verified`。
- **问题根因与修复**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. **P0 阻塞（`tx269` `mv ["B2", "F1"]` 回执 `unknown`）**：`tasks/weekly/currency_advisor/edge_board.py:_matches()` 中 `_front_as_bench(area, x)` 原先仅在 `mark is None` 时启用，实机 `mark is not None` 将 `B2` 景元拖至最左前台 `F1`（`x=745`，斜切明显）时退回等比缩放模板匹配（最大 NCC 仅 `0.7617 < 0.78`），导致 16 轮均漏认 `F1`。已改为 `mark is not None` 时也启用 `_front_as_bench(area, x)`（与 `_back_as_bench` 对称，保留 `mark is None` 严格校验）。
  2. **`SHOP` 快照漏传 `traits`**：`tasks/weekly/currency_advisor/adapter.py` 与 `preparation.py` 在 `SHOP` 分支透传 `board_traits`（注：`1-1` `t129` 时 `0/3` 尚未上人，左侧栏本来为空；后续上人后即可实时透传）。
  3. **羁绊 OCR 混淆「云上五晓」→「云上五骁」**：`tasks/weekly/currency_advisor/edge_perception.py` 新增 `TRAIT_OCR_ALIASES = {"云上五晓": "云上五骁"}`，在 `trait_terms()` 中归一化。
  4. 回归单测：`tests/test_tasks/test_advisor_edge.py`、`tests/test_tasks/test_advisor_edge_perception.py` 新增对应单测。
- **离线验证**：
  - 全量 pytest：`2135 passed in 25.82s`。
  - 原图离线回放（`error_2026-12-25_21-33-29_085554.png` + 真实 `tx269` 临时 SQLite 副本）：`board_traits == ('云上五骁', '召唤')`，`F1` 唯一识别为 `景元 1★ cost=1 roles=FR gear=0`，`Runtime.recover(rollback_swap=True)` 返回 **`verified`** 且 `pending=None`。
- **执行 Agent 下一步操作指引**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 保持 Edge 停在原 `1-1 BOARD` 画面（`F1` 景元、`B2` 空位、金币 `4`、HP `80`）；
  3. 先运行 `recover` 核销 `tx269`（确认 `verified` 且 `pending=[]`），再运行 `resume` 继续 `v4-live-02` 全流程测试（沿用 `M7A_ADVISOR_GOALS`）。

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
