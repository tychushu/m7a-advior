# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R6s`）已清理，需要追溯可查看 git 历史。

## R6t tx161–163 通过并验证键山归一修复，补齐星徽缩放模板并支持合成确认浮层反推与只读对账

- 日志包为 `R6t_db7ef3fc_tx161-163通过fd74e839修复验证_tx164craft合成确认浮层页面UNKNOWN超时unknown_recover16次unstable保留锁_20261225_0340.zip`，实测 `db7ef3fc`。SHA-256 为 `c1315c3bd88204f17fd5327a6cf991588e6bc9e2a0b6540486e3e034586ba2cf`。
- `fd74e839` 实机验证通过：`tx161 s:5`（B5 开拓者/键山雏）经 `sale_check` 重读后 `verified`，`tx162/163` 购买均 `verified`；二次扫描 63.439s（12 新/6 复用）。
- 阻塞根因（`tx164 craft ["折叠小刀", "蓝钻", "F4"]`，经两张 1080p 原图复核）：
  1. 两张原图（`error_2026-12-25_03-36-45_377076.png`、`03-37-44_725944.png`）均已正确识别 `page=Page.INVENTORY_CRAFT` 及 `inventory_craft_prompt=((1706, 404), (1821, 403), Equipment(name=None, ingredients=('折叠小刀', '蓝钻')))`；但 `_equipment_icon_patterns()` 仅对 `DREAM_EMBLEM` 生成 `56×56` 放大裁剪模板，漏掉了 `连击星徽` 等其余星徽，导致预览图与入包后低于阈值无法识别；
  2. `edge_items.py` 的 `prompt(f)` 要求 `recipe.name == result`，缺少上游由双材料反推成品名的兜底，导致连续 24 帧等待超时；
  3. `adapter._visible()` 未为 `Page.INVENTORY_CRAFT` 构造只读快照，导致 `recover` 16 次 `unstable` 保留锁无法自愈。
- 修复 `f5dfbabe`：
  1. `tasks/weekly/currency_wars_ui.py` 将 `_equipment_icon_patterns()` 中放大裁剪条件由 `name == DREAM_EMBLEM` 扩展为 `name.endswith("星徽")`，覆盖全部星徽（`连击星徽` 在实图 `(1837, 326)` 匹配度跃升至 `0.9499`）；
  2. `tasks/weekly/currency_advisor/edge_items.py` 在 `send()` 的 `prompt(f)` 中对齐上游材料反推兜底；并在 `receipt()` 中支持 `BOARD → INVENTORY_CRAFT`（同节点、金币不变、配方完全一致）返回 `no_effect`，只读结案清锁而不自动补点 ✓；
  3. `tasks/weekly/currency_advisor/adapter.py` 为 `Page.INVENTORY_CRAFT` 新增只读快照（`allowed=()`)，供 `recover` 核对及 `MatchFlow` 自动点击红叉关闭浮层返回棋盘；
  4. `tests/test_tasks/test_advisor_edge.py` 新增材料反推与 `INVENTORY_CRAFT` `recover` 自动 `no_effect` 收口用例。
- 离线验证：
  - 顾问回归 + `test_currency_wars_s2.py`：`2029` 项全部通过（0 failed；`test_advisor_edge.py` `245 passed`）。
  - 两张 R6t 1080p 原图（`error_2026-12-25_03-36-45_377076.png`、`03-37-44_725944.png`）配合临时目录账本离线回放真实 `EdgeBackend` + `Runtime.recover(rollback_swap=True)`：两图均识别 `page=INVENTORY_CRAFT stage=3-1 gold=35` 及 `Equipment(name='连击星徽', ingredients=('折叠小刀', '蓝钻'))`，均在第 2 次轮询返回 `status=no_effect`（`reason=recover`），`pending` 与 `interrupted_swap` 均清空，零游戏输入、零顾问请求。
- 下一步实机操作指引（呼应下方 `##人工提示`）：拉取包含 `f5dfbabe` 的 `main`，保持 Edge 窗口可见（`visibilityState === "visible"`）与原 Notebook 对话，保留原局 `3-1` 右侧合成确认浮层现场（9/9、HP92、Lv.9 12/84、金币 35、`pending=[{id:164,status:unknown}]`、`interrupted_swap=false`、164 条），**无需**手动点击 X/✓ 或使用 `M7A_ADVISOR_CONFIRMED_NO_EFFECT`，直接运行 `resume` 自动对账将 `tx164` 结案为 `no_effect` 清锁并自动关闭浮层回到 `3-1` 棋盘继续推进整局直至结算或出现新异常；回传实测提交、`tx164` 自动对账回执、后续 `3-1` 推进情况、两锁状态及续跑日志包。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
