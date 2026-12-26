# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9g af1663b5 实机验证（tx304 craft verified、推进 1-6→1-9），修复 HALO 主角目标格比例缩放与重启后双证据核验

- 日志包为 `R9g_af1663b5_v4-live-02recover核实tx304craftverified_resume推进1-6至1-9_HALO主角光环tx317回执unknown保留锁_20261226_0040.zip`，实测 `af1663b5`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **`af1663b5` 已实机验证项**（已清理已闭环的 `R9e_*.zip`）：
  - `recover` 2 轮（11.17s）直接核销 `tx304`（`craft 反重力皮靴`）为 `verified`（`gear 0→1`，`pending=[]`，`interrupted_swap=false`）；
  - `resume` 连续推进 `1-6 → 1-7 → 1-8 → 1-9`（`tx305–tx316` 全部 `verified`，`t147–t153` 顾问请求全部合法，左侧栏实时 `traits` 持续透传）。
- **阻塞根因（`1-9` `tx317` `pick 2` 选中 `F2 银狼LV.999` 为 `主角人选`，进入 `HALO` 后 `halo_target` 为空）**：
  1. **实机模式（`mark != None`）**：`Frame.halo_portrait_scores()` 仅按 `HALO_FRONT` 的 `(42, 46)` 缩放模板，而中央 `HALO_TARGET` 实际为 `(50, 49)`，导致 `F2` 仅得 `0.557 < 0.72`；
  2. **对账模式（`mark = None`）**：`Roster.halo_target()` 直接对 `halo_target_face` 取摘要与 3D 倾斜的前台摘要比对（海明距离 `115 > 24`）。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_wars_ui.py`：`Frame.halo_portrait_scores()` 在 `point == HALO_TARGET` 时补充 `(50, 49)` 目标格尺寸匹配（`F2` 由 `0.557` 提升至 `0.864`，其余 `<= 0.391`）。
  2. `tasks/weekly/currency_advisor/edge_board.py`：新增 `_halo_target_restored(frame, front_units)` 交叉核验两项独立证据：① 同帧 `HALO_FRONT → HALO_TARGET` 模板匹配（`>= 0.72`，领先第二名 `>= 0.20`；实机 `0.813` vs `0.291`）；② 透视校正后的 `HALO_TARGET` 摘要与账本 `unit.portrait` 比对（`<= 36` bit，领先第二名 `>= 32` bit；实机 `25` bit vs `113` bit），双证据一致才返回目标格。在 `Roster.halo_target()` 仅当无活帧标记且原直比未命中时回退至该函数。
  3. `tests/test_tasks/test_advisor_edge.py`：新增 `test_halo_target_matches_larger_target_portrait_in_live_and_restored_modes`（覆盖实机模式、恢复模式及摘要损坏拒认）。
- **离线验证**：
  - 全量 pytest：`2144 passed in 46.00s`（`0 failed`）。
  - 实机原图（`1-8 BOARD` `00-27-01` + `1-9 HALO` `00-34-38` / `00-35-45`）+ 真实 SQLite 临时副本离线回放（未改真实账本）：
    - 实机模式（`mark != None`）：两张 `HALO` 原图 `F2 >= 0.85`、其余 `< 0.50`，`halo_target == "F2"`；
    - 对账模式（`recover`）：直接返回 **`"verified"`**，`pending=None`、`tx317.status="verified"`、`tx317.after["halo_target"]=="F2"`、`choices==["全阶共鸣", "与死神赛跑"]`、`interrupted_swap=None`。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `1-9` 存档（若空闲超时断开，仅经「继续进度」重连回 `1-9`，**切勿开新局或手动选择/确认光环**）；
  3. 先运行 `recover`：**预期直接核销 `tx317` 为 `verified`（exit 0，`pending=[]`，`interrupted_swap=false`，`halo_target="F2"`）**；
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）：由顾问为 `F2 银狼LV.999` 选择主角光环并继续推进 `v4-live-02` 至 `3-7` 结算。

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
