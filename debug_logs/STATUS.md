# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9e 9030e63f 实机验证（tx300 HACK verified、tx301 pick 炫酷墨镜 verified、tx302/tx303 verified），修复暖香槟金框带层数角标成品装备计数（反重力皮靴）与换人第二步同名卡入异名原位识别

- 日志包为 `R9e_9030e63f_v4-live-02recover核销tx300HACKverified_resume顾问pick炫酷墨镜tx301verified_tx302tx303verified_craft反重力皮靴tx304回执unknown保留锁_20261225_2350.zip`，实测 `9030e63f`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **`9030e63f` 已实机验证项**（已清理已闭环的 `R9d_*.zip`）：
  - `recover` 2 轮（4.73s）直接核销 `tx300`（`Page.HACK`）为 `verified` 并关闭 `interrupted_swap`（exit 0）；
  - 顾问 `choice_pick`（`t144`）返回 `tx301 pick 2`（`炫酷墨镜LV.1`），未选红条门控未误阻断，确认后返回 `BOARD`；
  - `tx302`（`F1→B3`）与 `tx303`（`B4→F1`，经 `recover` 核销）均 `verified`。
- **修复的两类问题**：
  1. **当前阻塞（`1-6` `tx304` `craft ["轮滑鞋", "轮滑鞋", "F1"]` → `反重力皮靴`）**：
     - 实机库存已满足 `new == old - Counter(parts)`，唯一失败原因是 `card_equipment(F1)` 返回 `0`：`反重力皮靴` 顶部为暖香槟金边（`ptp ~ 78–86 > 65`），且左下角「0」层数角标暗描边将边框轮廓切成 C 形（`contourArea ~ 0.35 * w * h`，`convexHull` 面积 `>= 0.80 * w * h`）。
     - `tasks/weekly/currency_advisor/edge_perception.py`：在 `_silver_equipment_boxes()` 中保留原灰银框路径，新增暖香槟边框（`min>=95, ptp<=90`）`convexHull` 面积 + 四边闭合（`>=0.85`）+ 内部高对比度兜底。全量扫描 12-25 的 62 张截图共 507 个占格：仅修复 `tx304` 前后 `F1`（`0→1`）与 1 处 `B2`（`None→1`），零误报。
  2. **换人第二步实机漏认（`tx303` `mv ["B4", "F1"]`）**：
     - `tasks/weekly/currency_advisor/edge_board.py`：`Roster.identify()` 放行 `_unique_moved_match()` 在 `key in self.entries` 但原占格为**异名角色**时也参与匹配（例如第一步将 `景元` 移出 `F1`、第二步将同名备席 `B4 托帕&账账 3★` 移入 `F1`）。
  3. **回归单测**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
     - `tests/test_tasks/test_advisor_edge_perception.py`：新增 `test_equipment_count_recognizes_warm_champagne_border_with_stack_badge`；
     - `tests/test_tasks/test_advisor_edge.py`：新增 `test_identify_resolves_unique_moved_duplicate_into_slot_vacated_by_other_unit`。
- **离线验证**：
  - 全量 pytest：`2143 passed in 44.25s`（`0 failed`）。
  - 实机原图 + 真实 SQLite 临时副本离线回放（未改真实账本）：
    - `F1 card_equipment`：`23-45-22`（合成前）为 `0`，`23-48-00` 与 `23-49-02`（合成后）均为 `1`；
    - `recover()` 直接返回 **`"verified"`**，`pending=None`、`tx304.status="verified"`、`interrupted_swap=None`；
    - `tx303` 实机模式（`mark != None`，保留 `tx302.before` 中 `F1=景元`）：`identify(F1)` 唯一返回 `托帕&账账 3★ gear=0`。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `1-6 BOARD` 存档（若空闲超时断开，仅经「继续进度」重连回 `1-6`，勿开新局或手动操作装备）；
  3. 先运行 `recover`：**预期直接核销 `tx304` 为 `verified`（exit 0，`pending=[]`，`interrupted_swap=false`）**；
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`），继续推进 `v4-live-02` 至 `3-7` 结算。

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
