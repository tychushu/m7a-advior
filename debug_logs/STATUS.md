# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7d`）已清理，需要追溯可查看 git 历史。

## R7e 修复严格蓝星阈值仅命中 1 枚时未触发柔和蓝星回退（F4 误读 1 星）

- 日志包为 `R7e_884cb09a_385b5e57实机F4星标漏读为1非None柔和回退未触发致recover16轮unstable保留锁_20261225_1000.zip`，实测 `884cb09a`。SHA-256 为 `64f128b715eafa241f16f103a13e832604429b0c5571744f95ef93cda0290bd0`。
- 根因（经 `error_2026-12-25_09-57-52_303688.png` 复核）：
  - 本帧 `F4`（2 星蓝标 `丹恒·饮月`）在原严格阈值 `blue = (b > 228) & (g > 202) & (b - r > 35)` 下仅命中右侧 1 枚（面积 `21`），导致 `groups` 非空、未进入 `385b5e57` 的 `if not groups:` 柔和蓝星回退，最终 `card_stars()` 返回 `1`、`front_stars={1}` 不含 `R5` 二星，`_has_dragon_summon=False`，`recover` 连续 16 轮 `unstable` 未能进入 `tx191` 核对。
- 修复 `c5e79c3f`：
  1. `tasks/weekly/currency_wars_ui.py` 在 `card_stars()` 中拆分 `gold_line` 与 `blue_line`：仅当 `gold_line is None and (blue_line is None or len(blue_line) == 1)` 时运行 `soft_blue = (b > 200) & (g > 170) & (b - r > 35)` 复核，且仅在原无候选或找到更多且居中的蓝星（`abs(center - radius) <= 13`）时采用（不直接替换严格蓝阈值，避免影响近 40 张实机图中 1 星金卡读数）；
  2. `tests/test_tasks/test_advisor_edge_perception.py` 新增 `test_partial_strict_blue_star_recovers_full_pair_via_soft_blue`；
  3. **已清理 superseded 历史包**：移除 `R7d_*.zip`（由 `R7e_*.zip` 接续跟踪 `tx191`）。
- 离线验证：
  - M7A 顾问与 S2 测试集（`test_advisor_*.py`、`test_advisor_input.py`、`test_currency_wars_s2.py`）：**`2092 passed in 27.10s`**（0 failed）。
  - 近 40 张实机截图对比：仅 `09-57-52_303688.png` 的 `F4` 从 `1 → 2`，其余零回归（对照：直接替换严格蓝阈值会使 11 张历史图中 `B3`/`B7`/`R3` 从 `1 → None`，本方案完全规避）。
  - **全部 4 帧 `tx191` 1080p 原图离线回放**（临时账本装载真实 `tx191` + `EdgeBackend` + `Runtime.recover(rollback_swap=True)`）：
    - `09-57-52`（`R7e`）：`F4 stars=2, gear=2`，`R5 stars=2, role=(False, True)`，`dragon=True, matches_field(9)=True`，第 2 轮返回 **`verified`**（`elapsed_ms=593`）；
    - `09-35-17`（`R7d`）：第 2 轮返回 **`verified`**（`elapsed_ms=576`）；
    - `09-07-02`（`R7c`）：第 2 轮返回 **`verified`**（`elapsed_ms=1016`）；
    - `08-53-44`（`R7b`）：第 2 轮返回 **`verified`**（`elapsed_ms=662`）；四帧均清空 `pending` 与 `interrupted_swap`，零游戏输入、零顾问请求。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本轮**未修改 `GeminiForge-SR`**，**无需重载 Chrome 扩展**；确认 `advisor.sock` 与原已续接 Notebook 标签页仍在线（`顾问就绪`），保持 Edge 可见（`visibilityState === "visible"`）；
  2. 确认原局 `3-4` 棋盘现场（HP96、金币 83、Lv.9 16/84、9/9、`pending=[{"id":191,"status":"unknown"}]`、`interrupted_swap=false`、191 条）；
  3. **无需人工确认**，直接运行 `resume` 自动对账将 `tx191` 核实为 `verified`（`F4` `gear=2`）清锁，并继续推进 `3-4` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
