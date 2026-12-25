# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7c`）已清理，需要追溯可查看 git 历史。

## R7d c4a0017c 两项修复实机生效，新增暗化蓝星柔和回退修复 F4 星标漏读

- 日志包为 `R7d_c1676c36_c4a0017c实机F4gear2_R5上抬修复生效_但F4星标漏读致recover16轮unstable保留锁_20261225_0937.zip`，实测 `c1676c36`。SHA-256 为 `b3cb2bf6bafa7c2a80daeb05cb885ced190964f1a0a669435206ebc34405ea88`。
- **`c4a0017c` 实机生效**：`F4 gear=2`（金框自匹配已排除）、`R5 role=(False, True), stars=2, gear=0`（悬停上抬修复生效）、`R3 gear=3`、`B2 gear=1` 均已正常。
- `R7d` 阻塞根因（经 `error_2026-12-25_09-35-17_306303.png` 复核）：
  - `F4`（2 星蓝标 `丹恒·饮月`）在云游戏动效帧变暗时，原阈值 `blue = (b > 228) & (g > 202) & (b - r > 35)` 仅提取出面积 `15` 和 `10` 的像素块（低于下限 `21`），导致 `card_stars(separate_glow=True)` 返回 `None`，`_has_dragon_summon()` 判定 `False`、`_matches_field(9, slots)` 失败，`recover` 连续 16 轮 `unstable` 未能进入 `tx191` 核对。
- 修复 `385b5e57`：
  1. `tasks/weekly/currency_wars_ui.py` 在 `card_stars()` 原阈值无任何有效候选组（`if not groups:`）时，新增柔和蓝星核心回退 `soft_blue = (b > 200) & (g > 170) & (b - r > 35)`（仍要求面积 `21..140`、同行误差 `<= 5px`、间距 `11..24px`）；
  2. `tests/test_tasks/test_advisor_edge_perception.py` 新增 `test_dimmed_blue_stars_recover_via_soft_blue_fallback` 回归用例；
  3. **已清理 superseded 历史包**：移除 `R7c_*.zip`（由 `R7d_*.zip` 接续跟踪 `tx191`）。
- 离线验证：
  - M7A 顾问与 S2 测试集（`test_advisor_*.py`、`test_advisor_input.py`、`test_currency_wars_s2.py`）：**`2091 passed in 28.10s`**（0 failed）。
  - 近 25 张实机截图全量比对：仅 `09-35-17_306303.png` 的 `F4` 从 `None → 2`，其余零变化、零误判。
  - **R7d / R7c / R7b 1080p 原图离线回放**（临时账本装载真实 `tx191` + `EdgeBackend` + `Runtime.recover(rollback_swap=True)`）：
    - `09-35-17`（`R7d`）：`F4 stars=2, gear=2, cost=5, role=(True, False)`，`R5 stars=2, role=(False, True)`，`dragon=True, matches_field(9)=True`，第 2 轮返回 **`status=verified`**（`elapsed_ms=575, polls=2`）；
    - `09-07-02`（`R7c`）：第 2 轮返回 **`status=verified`**（`elapsed_ms=643, polls=2`）；
    - `08-53-44`（`R7b`）：第 2 轮返回 **`status=verified`**（`elapsed_ms=581, polls=2`）；三帧均清空 `pending` 与 `interrupted_swap`，零游戏输入、零顾问请求。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本轮**未修改 `GeminiForge-SR`**，**无需重载 Chrome 扩展**；保持现有已续接的 Notebook 标签页与 Edge 可见（`visibilityState === "visible"`）；
  2. 确认原局 `3-4` 棋盘现场（HP96、金币 83、Lv.9 16/84、9/9、`pending=[{"id":191,"status":"unknown"}]`、`interrupted_swap=false`、191 条）；
  3. **无需人工确认**，直接运行 `resume` 自动对账将 `tx191` 核实为 `verified`（`F4` `gear=2`）清锁，并继续推进 `3-4` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
