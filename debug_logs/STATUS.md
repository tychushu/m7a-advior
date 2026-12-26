# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9h 966ba535 实机复测（重连后 1-9 HALO 目标位为空），补齐空目标 HALO 只读识别与 recover 自动 no_effect 核销

- 日志包为 `R9h_966ba535_v4-live-02重连1-9HALO目标位重置为空_recovertx317UNKNOWN保留锁_20261226_0055.zip`，实测 `966ba535`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **前置已闭环项**（已清理同锁的旧包 `R9g_*.zip`）：
  - `R9g` 已实机验证通过 `tx304`（`craft 反重力皮靴` `verified`，`gear 0→1`）并连续推进 `1-6 → 1-7 → 1-8 → 1-9`（`tx305–tx316` 全部 `verified`）；
  - `966ba535` 已修复 `HALO_TARGET` `(50, 49)` 比例缩放与恢复双证据核验（实机待在 `R9i` 闭环）。
- **新阻塞根因（重连后 `1-9 HALO` 目标位重置为空）**：
  - 空闲断线（-1022）重连回同一 `1-9` 存档后，游戏丢弃了未确认的英雄拖拽，中央 `HALO_TARGET` 变为空框，底部提示「尚未选择主角角色和光环」（确认灰置、金币 `40`、保留「返回备战界面」）。
  - 原 `edge_choices.read_choice()` 在 `HALO` 目标位为空且无跳过时抛出 `UnstableFrame`，导致 `recover` 16 轮全为 `unstable`（`page=UNKNOWN`），无法核销未决的 `tx317`（`pick 2` `主角人选`）。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_choices.py`：新增 `_empty_halo_target(frame)`，在 `read_choice()` 中将稳定的空目标 `HALO` 页识别为只读快照（`page="HALO"`, `choice_kind="主角光环"`, `allowed=()`, `choices=()`, `choice_counts=(("halo_target_empty", 1),)`, `gold=frame.halo_gold`）。不放开 `readonly_capture()` 或 `receipt()` 的 `verified`。
  2. `tasks/weekly/currency_advisor/executor.py`：新增 `_halo_hero_unselected_unchanged(before, state)` 并接入 `_auto_no_effect_unchanged()` / `_auto_no_effect_trigger()`——**仅在 `recover` 模式下**（`recovery_stage is not None`），若待恢复动作是 `BOARD/主角人选` 的 `pick` 且连续 3 帧停留在同节点、同金币的空目标 `HALO` 页，则自动核销为 **`no_effect`**（`trigger="halo_hero_unselected_unchanged"`）并清锁；随后 `resume` 的 `adapter.prepare()` 会自动点击「返回备战界面」并重跑 `主角人选`（同时触发 `966ba535` 的实机 `(50, 49)` `HALO_TARGET` 校验）。
  3. `tests/test_tasks/test_advisor_edge.py`：新增 `test_recover_marks_empty_halo_target_no_effect_after_hero_pick_reconnect`（覆盖恢复模式 `no_effect` 清锁、金币不符/缺标记保锁、实机观察不自动判 `no_effect`）。
- **离线验证**：
  - 全量 pytest：`2145 passed in 44.58s`（`0 failed`）。
  - 实机原图 + 真实 SQLite 临时副本离线回放（未改真实账本）：
    - `R9h` 空目标原图（`error_2026-12-26_00-54-21_414961.png`）：`read_choice()` 返回 `page="HALO", allowed=(), choices=(), choice_counts=(("halo_target_empty", 1),), gold=40`；`recover()` 直接返回 **`"no_effect"`**、`pending=None`、`tx317.status="no_effect"`、`interrupted_swap=None`。
    - `R9g` 已有目标原图（`error_2026-12-26_00-34-38_799450.png`）：无回归，`recover()` 仍返回 **`"verified"`**、`pending=None`、`tx317.after["halo_target"]=="F2"`。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `1-9 HALO` 存档（若空闲超时断开，仅经「继续进度」重连回 `1-9`，**切勿开新局或手动拖拽/选择角色或光环**）；
  3. 先运行 `recover`：
     - 若中央目标位为空（「尚未选择主角角色和光环」）：预期返回 **`no_effect` / exit 0**（`pending=[]`，`interrupted_swap=false`）；
     - 若中央目标位仍显示 `银狼LV.999`：预期返回 **`verified` / exit 0**（`pending=[]`，`interrupted_swap=false`，`halo_target="F2"`）。
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）：若在空目标 `HALO` 页，`adapter.prepare()` 会自动点「返回备战界面」→ 扫描 `F1..F4` → 重新选主角（实机验证 `966ba535` 的 `(50, 49)` `HALO_TARGET` 匹配）→ 选光环 → 继续推进 `v4-live-02` 至 `3-7` 结算。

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
