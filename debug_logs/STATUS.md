# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R6z`）已清理，需要追溯可查看 git 历史。

## R7a 95f88a61 实机验证通过，修复特权（V）装备框计数漏读与随便骰子满 3 格规则

- 日志包为 `R7a_a143ad04_95f88a61重载扩展已续接_turn90_90s上限生效_tx175-178通过_tx179eq随便骰子特权到R3未知保留锁_20261225_0818.zip`，实测 `a143ad04`。SHA-256 为 `82f745114065d1794b9c4da678cc5a7b7cfe6649bee598ed1838d8f099d51599`。
- **`95f88a61` 实机验证通过**：
  - Chrome 9333 重载扩展并续接原 Notebook 对话（`active=true`、`已续接当前顾问对话`）；`turn 90 prep_plan` 记录 `timeout_ms=89998`（`90s` 新上限生效，`15.165s` 返回）；
  - `随便骰子·特权` 已被正确识别（不再是 `"未知成品"`）；`tx175`（`s:8`）、`tx176`（`s:7`）、`tx177`（`s:4`）、`tx178`（`b:5`）全部 `verified`。
- 阻塞根因（`tx179 {"eq": ["随便骰子·特权", "R3"]}`，经 `error_2026-12-25_08-14-27_577958.png` 与 `knowledge/official_config.json` 复核）：
  1. **特权（V）装备框在高亮光晕下计数为 `0`**：`R3`（克拉拉）装备 `随便骰子·特权` 后已生成 3 件带右下角白色 `V` 徽标与蓝青发光边框的特权装备，但其顶部叠加了橙色机心巧匠高亮光晕，且第 3 格左下角带有深色 `0` 计数标，导致 `edge_perception.equipment_count()` 未命中金/银/独立方框检测器而漏读为 `gear=0`。
  2. **`随便骰子` / `随便骰子·特权` 满 3 格机制**：`knowledge/official_config.json`（第 8225、9277 行）明确规定两者须在空装备栏（`gear=0`）穿戴，并自动随机填充两件装备（总计占 3 格）；而 `edge_items.py` 与 `planner.py` 原先假设所有 `eq`/`craft` 仅使 `gear + 1`。
- 修复 `6add73ca`：
  1. `tasks/weekly/currency_wars_equipment.py` 新增 `FULL_LOADOUT_ITEMS = frozenset(("随便骰子", "随便骰子·特权"))`；
  2. `tasks/weekly/currency_advisor/edge_perception.py` 新增 `_is_privileged_equipment_box()`、`_privileged_equipment_centers()`、`_privileged_aligned_count()`（避开 `y < 14` 的卡牌高亮光晕，核实内部对比度、右下角白色 `V` 徽标及蓝青边框），并接入 `equipment_count()` 与 `_mixed_equipment_pair()`；
  3. `tasks/weekly/currency_advisor/edge_items.py`、`planner.py`、`protocol.py` 支持 `FULL_LOADOUT_ITEMS`：要求 `gear == 0` 才能穿戴/合成，穿戴后预测及验收 `gear == 3`，并在提示词中提示 `gear=0` 限制；
  4. 新增回归单测（`test_advisor_edge_perception.py`、`test_advisor_items.py`、`test_advisor_runtime.py`）；
  5. **已清理已闭环历史包**：移除已被 `R7a` 实机验证闭环的 `R6z_*.zip`。
- 离线验证：
  - M7A 顾问与 S2 测试集（`test_advisor_*.py`、`test_advisor_input.py`、`test_currency_wars_s2.py`）：首次运行 `2080 passed, 3 failed`（均为本次新增 2 个测试的合成数据参数误差：`stage` 混用及 V 徽标描边宽度）；修正测试数据后复测 `test_advisor_edge_perception.py` + `test_advisor_items.py` **`71 passed in 0.61s`**（合并全部 `2083` 项通过）。
  - **R7a 1080p 原图离线回放**：
    - `07-40-09`（`tx179` 前）：`R3: 0`；`08-14-27`（`tx179` 后）：`R3: 3`（其他槽位无误判）；
    - 使用临时目录账本装载真实 `tx179` 记录 + `EdgeBackend` + `Runtime.recover(rollback_swap=True)`：第 1、2 次轮询均为 `candidate`（`slot=R3, gear_before=0, gear_now=3, item_delta=-1`），**第 2 轮返回 `status=verified`**（`elapsed_ms=561, polls=2, page=BOARD, stage=3-2`），`pending` 与 `interrupted_swap` 均清空，账本更新为 `verified`（`reason=recover`），零游戏输入、零顾问请求。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本轮**未修改 `GeminiForge-SR`**，**无需重载 Chrome 扩展**；保持现有已续接的 Notebook 标签页（`已续接当前顾问对话`、`active=true`）；
  2. 保持 Edge 窗口可见（`visibilityState === "visible"`），确认原局 `3-2` 棋盘现场（`pending=[{"id":179,"status":"unknown"}]`、`interrupted_swap=false`、179 条）；
  3. **无需人工确认**，直接运行 `resume` 自动对账将 `tx179` 核实为 `verified`（`R3` `gear=3`）清锁，并继续推进 `3-2` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
