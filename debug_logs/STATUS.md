# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## R9j 8d3542a9 实机验证（F1 3★ 青白星核修复生效），修复成排双银/香槟框含内部窄金带时装备数返回 None

- 日志包为 `R9j_8d3542a9_v4-live-02重连1-9BOARD_recovertx327仍unknown_F1星数已读3但装备数新帧读None保留锁_20261226_0218.zip`，实测 `8d3542a9`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理同锁旧包 `R9i_*.zip`）：
  - `R9i`：`tx317` 空目标 `HALO` 核销 `no_effect`、`tx318` 实机 `halo_target="F1"`、`tx319` 选 `全阶共鸣`、`tx320–tx326` 全部 `verified`；
  - `R9j`：`8d3542a9` 修复的 `F1` 高光 `3★` 青白星核在重连新帧（`02-14-44`）及旧帧（`01-38`/`01-40`）上均实机读为 `stars=3`。
- **新阻塞根因（`02-14-44` 新帧 `card_equipment(F1)` 返回 `None`）**：
  - 实机 `silver` 已准确检出两枚成排装备框 `(63, 104)`（`反重力皮靴`）与 `(106, 147)`（`战场进化手册`）；
  - 新帧右侧装备内部金带比旧帧宽 `2px`（`[112, 138]`，宽 `27 < 29.5`），`start - 12 = 100 <= center 101.4` 命中 `matches` 分支；而原 `if matches:` 窄金带复核仅支持 `n = 1` 居中单框，导致成排双框直接返回 `None`。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_perception.py`：将 `equipment_count()` 中 `if matches:` 的窄金带复核从单框推广至成排居中的 `n in (3, 2, 1)` 个银/香槟框（保持相同安全条件：每个预期位唯一命中 1 框、范围内无额外框、所有局部金带均严格落在某一框 `(lo + 2, hi - 2)` 内）。全量扫描 12-25～12-26 的 70 张截图共 550 个占格：仅修复 `error_2026-12-26_02-14-44_287664.png` `F1`（`None → 2`），零误报。
  2. `tests/test_tasks/test_advisor_edge_perception.py`：新增 `test_equipment_count_accepts_narrow_internal_gold_inside_aligned_silver_pair`（含框外金边返回 `None` 守卫）。
- **离线验证**：
  - 全量 pytest：`2147 passed in 44.15s`（`0 failed`）。
  - 实机原图（`01-38-15`、`01-40-07`、`02-14-44`）+ 真实 SQLite 临时副本离线回放（未改真实账本）：
    - 全部 3 帧 `F1` 均为 `stars=3, gear=2`；
    - 对 `02-14-44` 执行 `recover()` 直接返回 **`"verified"`**，`pending=None`、`tx327.status="verified"`、`after_F1=("托帕&账账", 3, 2)`、`interrupted_swap=None`。
- **执行 Agent 下一步操作指引（重要）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `1-9 BOARD` 存档（若空闲超时断开，仅经「继续进度」重连回 `1-9`，**切勿开新局或手动操作装备**）；
  3. 先运行 `recover`：**预期直接核销 `tx327` 为 `verified`（exit 0，`pending=[]`，`interrupted_swap=false`，`F1 stars=3, gear=2`）**；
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
