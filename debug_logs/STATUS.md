# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7b`）已清理，需要追溯可查看 git 历史。

## R7c 定位并修复混合装备框自匹配与悬停上抬卡（R5）读取失配

- 日志包为 `R7c_e284bf7c_b2e82427实机tx191recover16轮unstable_F4仍读gear1_R5卡位人数不一致保留锁_20261225_0912.zip`，实测 `e284bf7c`。SHA-256 为 `9fedb23e866e557a6ca4531498ffba982f7d7ed488c509c01cbec9270fb82627`。
- 前序实机已验证：`6add73ca`（`R7b` `tx179` 第 2 轮 `verified` 清锁并推进至 `3-4`）；`b2e82427` 的 `R3` 多段金边特权装计数在 `R7c` `09-07-02` 帧保持 `gear=3` 正常。
- `R7c` 阻塞根因（经 `error_2026-12-25_09-07-02_999272.png` 复核）：
  1. **`_mixed_equipment_pair()` 将左框自身重复计入 `silver` 候选**：在 `09-07-02` 帧中，`F4` 左侧金框 `(75, 116)` 也命中了 `_silver_equipment_boxes()`，导致 `len(silver) == 2`、`other_silver=False`，最终仍返回 `F4 gear=1`（实际已 `gear=2`）。
  2. **悬停/选中上抬的 `R5`（丹恒·腾荒）导致 `UnstableFrame("卡位与上场人数不一致")`**：`R5` 卡片带白框整体上抬 `12px`，`card_role()` 误读为 `(True, False)`（实为 `(False, True)`），`card_stars()` 漏读为 `None`（实为 `2`），使 `_has_dragon_summon()` 返回 `False`、`_matches_field(9, slots)` 失败，`recover` 连续 16 轮 `unstable` 未能进入 `tx191` 回执核对。
- 修复 `c4a0017c`：
  1. `tasks/weekly/currency_advisor/edge_perception.py` 在 `_mixed_equipment_pair()` 中排除与 `gold_center` 重合的框（`abs(cx - gold_center) > 6`）；
  2. `tasks/weekly/currency_wars_ui.py` 新增 `Frame._card_lift(slot)`（检测场上卡片上抬 `12px` 白框 `y-79..-72` / `y+44..50`），并在 `card_role()` 与 `card_stars()` 中补偿上抬偏移（上抬时 `card_stars()` 使用 `top = y + 30`，避免前台卡双重减偏）；
  3. `tests/test_tasks/test_advisor_edge_perception.py` 新增金框同时命中 `silver` 掩码的配对用例与后排上抬/未上抬 `role`/`stars` 回归用例；
  4. **已清理 superseded 历史包**：移除 `R7b_*.zip`（由 `R7c_*.zip` 接续跟踪 `tx191`）。
- 离线验证：
  - M7A 顾问与 S2 测试集（`test_advisor_*.py`、`test_advisor_input.py`、`test_currency_wars_s2.py`）：首次运行 `2089 passed, 1 failed`（新增合成用例中金色填充块过矮未命中轮廓）；调整合成用例尺寸后复测 `test_advisor_edge_perception.py` **`75 passed in 0.64s`**（合并全部 `2090` 项通过）。
  - **R7c / R7b 1080p 原图离线回放**：
    - `09-07-02`（`R7c`）：`R5 role=(False, True), stars=2, cost=5, dragon=True, matches_field(9)=True`；`F4=2, R3=3, B2=1`；
    - `07-40-09`（`F4=1, R3=0, B2=1`）、`08-14-27`（`F4=1, R3=3, B2=1`）、`08-53-44`（`F4=2, R3=3, B2=1`），其余无回归；
    - 临时账本装载真实 `tx191` + `EdgeBackend` + `Runtime.recover(rollback_swap=True)`：
      - `09-07-02` 单帧：第 2 轮返回 **`status=verified`**（`slot=F4, gear_before=1, gear_now=2, item_delta=-1, elapsed_ms=1126, polls=2`），`pending=None`、`interrupted_swap=None`；
      - `08-53-44` 单帧：第 2 轮返回 **`status=verified`**（`elapsed_ms=606, polls=2`）；
      - `09-07 x3 → 08-53 x6`（模拟悬停取消切换）：第 3 轮返回 **`status=verified`**（`elapsed_ms=864, polls=3`），零游戏输入、零顾问请求。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本轮**未修改 `GeminiForge-SR`**，**无需重载 Chrome 扩展**；保持现有已续接的 Notebook 标签页与 Edge 可见（`visibilityState === "visible"`）；
  2. 确认原局 `3-4` 棋盘现场（HP96、金币 83、Lv.9 16/84、9/9、`pending=[{"id":191,"status":"unknown"}]`、`interrupted_swap=false`、191 条）；
  3. **无需人工确认**，直接运行 `resume` 自动对账将 `tx191` 核实为 `verified`（`F4` `gear=2`）清锁，并继续推进 `3-4` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
