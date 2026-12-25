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

## R6u 重连丢弃 tx164 浮层回到 BOARD，支持 eq/craft 未生效安全自动 no_effect 收口

- 日志包为 `R6u_76bb0ea8重连丢弃tx164浮层_直接resume自动对账16次unknown_BOARD未清锁_20261225_0355.zip`，实测 `76bb0ea8`。SHA-256 为 `4ace5255eead893e47430e8aecf2f43b8435deec5dd72ddc789ebdef260e9e81`。
- 根因：云游戏 `-1022` 重连后自行丢弃了未提交的 `tx164` 合成确认浮层，回到普通 `3-1 BOARD`（9/9、HP92、Lv.9 12/84、金币 35、`F4 丹恒·饮月 1星 gear=1`、背包 `('折叠小刀', '蓝钻', '冶金炉')` 与 `tx164.before` 完全一致，仅无关棋子数 17 vs 18）。此前 `f5dfbabe` 仅覆盖了 `BOARD → INVENTORY_CRAFT`（浮层仍在），缺少 `BOARD → BOARD` 下 `eq`/`craft` 未生效的自动 `no_effect` 收口，导致 `resume` 自动对账 16 次均 `unknown` 保留锁。
- 修复 `95490168`：
  1. `tasks/weekly/currency_advisor/executor.py` 新增 `_item_unchanged` 与 `_auto_no_effect_unchanged` / `_auto_no_effect_trigger`，在同节点 `BOARD → BOARD` 下核对核心资源（`gold`/`level`/`exp` 一致、`capacity` 无冲突）、背包物品计数（排除工具且 `bag_space` 无冲突）及目标角色身份/星级/装备数均完全一致（忽略无关槽位 `pieces` 抖动）；在 `_observe` 中，现场 `xp`/`eq`/`craft` 至少 4 次连续稳定读盘且满足最小等待窗口（`8.0s`，`interval == 0` 离线用例除外）、`recover` 至少 3 次连续稳定读盘时自动结案为 `no_effect` 并解锁（绝不重放；半生效/扣料/读数缺失/目标变化/跨页或跨节点仍保留 `unknown` 锁）；同时在 `recover_poll`、`receipt` 与账本记录 `eq_*_unchanged` / `craft_*_unchanged` 原因；
  2. `tools/currency_advisor/README.md` 同步更新 `xp`/`eq`/`craft` 自动 `no_effect` 收口说明；
  3. `tests/test_tasks/test_advisor_edge.py` 新增 `eq`/`craft` 在 `BOARD` 未生效自动 `no_effect` 结案（含无关槽位差异、半生效/变化拒绝、live 丢拖拽不重放）参数化用例。
- 离线验证：
  - 顾问回归测试集（`tests/test_tasks/test_advisor_*.py` + `tests/test_module/test_advisor_input.py`）：`681` 项全部通过（10.17s，0 failed）。
  - R6u 1080p 原图离线回放（`error_2026-12-25_03-53-53_593597.png`，临时目录账本 + 真实 `EdgeBackend` + `Runtime.recover(rollback_swap=True)`）：稳定解析 `stage=3-1 page=BOARD gold=35 level=9 exp=(12, 84) cap=(9, 9) inventory=('折叠小刀', '蓝钻', '冶金炉') F4=丹恒·饮月(1星,gear=1) pieces=17(before=18)`，第 3 次轮询返回 `status=no_effect`（`trigger=craft_values_unchanged`、`reason=recover`），`pending` 与 `interrupted_swap` 均清空，零游戏输入、零顾问请求。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：本机工作区已包含 `95490168`，保持 Edge 窗口可见（`visibilityState === "visible"`）与原 Notebook 对话，核对原局 `3-1` 棋盘（9/9、HP92、Lv.9 12/84、金币 35、`pending=[{id:164,status:unknown}]`、`interrupted_swap=false`、164 条），**无需**人工确认，直接运行 `resume` 自动对账将 `tx164` 结案为 `no_effect` 清锁并继续推进 `3-1` 直至整局结算或出现新异常。

## R6v tx164 自动 no_effect 清锁通过，支持机心巧匠（SVAROG_MODIFICATION）叠层上场回执与换人对账

- 日志包为 `R6v_9ac6f34c_tx164自动no_effect清锁_tx165通过_tx166mv弹出机心巧匠SVAROG_MODIFICATION_unknown_recover未清锁_20261225_0420.zip`，实测 `9ac6f34c`。SHA-256 为 `7af154c166d72b6e6d54df1c2dad4fb207db4df6815af5b6581aa8d8ffcf7140`。
- `95490168` 实机验证通过：`tx164` 在重连后的 `3-1 BOARD` 经 3 次只读轮询（`11.532s`、`trigger=craft_values_unchanged`）自动结案为 `no_effect` 并清空 `pending`（未使用 `M7A_ADVISOR_CONFIRMED_NO_EFFECT`）；随后 `tx165 mv R3→B8` `verified`。
- 新阻塞根因（`tx166 mv B5→R3`）：将备席 `B5 克拉拉`（5 费前后排 `roles="FR"`，`机心巧匠` 唯一成员）移至后台 `R3`（换人 `swap [B5, R3]` 第二步）触发【机心巧匠】三选一改装模态（`Page.SVAROG_MODIFICATION`，选项 `反击模组 / 导弹模组 / 响指模组`）。两张 1080p 原图中顶部/底部资源（`stage=3-1, gold=35, level=9, exp=(12, 84)`）与整排备席清晰可见且精确守恒（`B5` 已空，其余 8 张占位与 `tx166.before` 的 `(stars, gear)` 一致，含 `B2` 均为 `gear=None`）；此前仅覆盖了 `RAIL_SHOP` 与 `DRAGON_BOND`，导致 `tx166` 判 `unknown`、`pending` 与 `interrupted_swap` 两锁保留。
- 修复 `7538b442`：
  1. `tasks/weekly/currency_advisor/edge_board.py` 在 `Roster` 中提取复用 `_bench_overlay_view()` 并新增 `svarog_view()` 与 `svarog_move_issue()`，在 `receipt()` 中支持克拉拉从备席上场（前台或后台）触发 `SVAROG_MODIFICATION` 时的资源与备席守恒验收；
  2. `tasks/weekly/currency_advisor/adapter.py` 在 `_visible()` 的 `Page.SVAROG_MODIFICATION` 分支挂载 `roster.svarog_view()`；
  3. `tasks/weekly/currency_advisor/executor.py` 在 `_observe`、`recover()` 与 `Executor.run()` 中扩展支持 `SVAROG_MODIFICATION`（兼容前台或后台换人第二步），与 `RAIL_SHOP`/`DRAGON_BOND` 一致地清空换人锁并立即交还 `replan` 衔接顾问选择；
  4. 新增单元测试 `test_svarog_move_receipt_verifies_only_clara_bench_to_field` 与 `test_svarog_swap_second_step_recovers_and_clears_swap`。
- 离线验证：
  - 顾问回归测试集（`tests/test_tasks/test_advisor_*.py` + `tests/test_module/test_advisor_input.py`）：`705` 项全部通过（`test_advisor_runtime.py` 129 passed，0 failed）。
  - 两张 R6v 1080p 原图（`error_2026-12-25_04-15-13_454180.png`、`04-17-10_793777.png`）配合临时目录账本（含 `tx165 verified`、`tx166 unknown`、`interrupted_swap`）离线回放真实 `EdgeBackend` + `Runtime.recover(rollback_swap=True)`：两图均在第 2 次轮询返回 `status=verified`、`tx166` 转为 `verified`（`reason=recover`）、`pending` 与 `interrupted_swap` 均清空，零游戏输入、零顾问请求；清空 `roster.entries` 后 `backend.read()` 稳定读出 `SVAROG_MODIFICATION` `Snapshot`（`choices=('反击模组', '导弹模组', '响指模组')`、`allowed=('pick',)`）。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：本机工作区已包含 `7538b442`，保持 Edge 窗口可见（`visibilityState === "visible"`）与原 Notebook 对话，保留原局 `3-1`【机心巧匠】模态现场（`pending=[{id:166,status:unknown}]`、`interrupted_swap=true`、166 条），**无需**手动点选或人工确认，直接运行 `resume` 自动核实 `tx166` 清空两锁并交由顾问完成【机心巧匠】三选一后继续推进 `3-1` 直至整局结算或新异常。

## R6w 定位并屏蔽机心巧匠暗化模态下 BOARD_HP 误读抖动

- 日志包为 `R6w_4a1ba632_7538b442机心巧匠实机resume自动对账16次unstable候选_两锁未清_20261225_0435.zip`，实测 `4a1ba632`。SHA-256 为 `a95819c70056e76e6ec7c3a9badcc3c16ce1cd8e5e1bdb1054830abd6e304f0c`。
- 根因（经 R6w 全部 48 帧实机日志与原图 `04-32-29` 审计实证）：
  - `'3-1'`、`'机心巧匠'`、`'反击模组'`、`'导弹模组'`、`'响指模组'`、`'Lv.9'`、`'12/84'`、`'35'` 均 **48/48 帧稳定**，3 个价格 `'0'` 为 **144/144 帧稳定**，金币 `'35'` 为 **48/48 帧稳定**；`7538b442` 实际已在第 3/6/7/8/15/16 轮验收通过（`status="candidate"`）；
  - **唯一抖动源**：`SVAROG_MODIFICATION` 暗化模态压暗了右上角 `BOARD_HP`（`(1422, 62, 1491, 100)`），局部 `squad_health` 48 帧内在 `92`（28 次）、`22`（13 次）、`2`（5 次）、`82`（1 次）与低置信度回退 `None`（29 次）之间剧烈跳变：同轮 3 帧内跳变导致 10 轮 `unstable`，相邻两轮 `candidate` 的 `hp` 不同导致 `_observe` 无法确认连续一致；且后续 `choice_pick` 也会误传错误血量。
- 修复 `3045e995`：
  1. `tasks/weekly/currency_advisor/edge_events.py` 在 `read()` 中对 `Page.SVAROG_MODIFICATION` 屏蔽被模态压暗的 `squad_health`（返回 `hp=None`），消除多帧投票抖动、避免向顾问传递错误血量，并省去每帧无效回退 OCR；
  2. `tasks/weekly/currency_advisor/executor.py` 在 `recover_poll` 中，当 `status == "candidate"` 且 `page in ("DRAGON_BOND", "SVAROG_MODIFICATION")` 时输出 `trigger="overlay_verified"`（替代误导性的 `target_unconfirmed`）；
  3. `tests/test_tasks/test_advisor_special_choices.py` 新增 `test_svarog_read_omits_dimmed_hp_for_multiframe_stability`。
- 离线验证：
  - 顾问回归测试集（`tests/test_tasks/test_advisor_*.py` + `tests/test_module/test_advisor_input.py`）：`706` 项全部通过（10.75s，0 failed）。
  - 三张 R6v/R6w 1080p 原图**交替混播**离线回放（`04-15-13` 原 `hp=92`、`04-32-29` 原 `hp=22`、`04-17-10` 原 `hp=92`，临时目录账本 + 真实 3 帧投票 `EdgeBackend` + `Runtime.recover(rollback_swap=True)`）：第 2 次轮询即返回 `status=verified`（两次 `recover_poll` 均为 `('candidate', 'overlay_verified', 'SVAROG_MODIFICATION')`），`tx166` 转为 `verified`（`reason=recover`），`pending` 与 `interrupted_swap` 均清空，零游戏输入、零顾问请求；清空 `roster.entries` 后交替读取三图稳定返回 `SVAROG_MODIFICATION` `Snapshot`（`hp=None`、`choices=('反击模组', '导弹模组', '响指模组')`、`allowed=('pick',)`）。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：本机工作区及 `origin/main` 均已同步至最新提交（含 `3045e995`），保持 Edge 窗口可见（`visibilityState === "visible"`）与原 Notebook 对话，保留原局 `3-1`【机心巧匠】模态现场（`pending=[{id:166,status:unknown}]`、`interrupted_swap=true`、166 条），**无需**手动点选或人工确认，直接运行 `resume` 即可在第 2 轮自动核实 `tx166` 清空两锁并交由顾问完成【机心巧匠】三选一后继续推进整局直至结算或新异常。

## R6x 3045e995 验证通过胜 3-1 进 3-2，修复奇兽花园选中标点抖动、白框部分恢复与 choice_pick 超时

- 日志包为 `R6x_d8bd2c39_3045e995实机验证tx166二轮清两锁_tx167-169通过3-1胜进3-2_奇兽花园tx170pick待确认unknown_recover未清锁与t83exchange超时_20261225_0700.zip`，实测 `d8bd2c39`。SHA-256 为 `ac775609be8ba73b63539c35faface256eecf54edb952b0a160550d414b462e1`。
- `3045e995` 实机验证通过：`tx166` 第 2 轮即 `overlay_verified → verified` 清空两锁；随后 `tx167`（机心巧匠选反击模组）、`tx168`（穿折叠小刀）、`tx169`（出战）全部 `verified`，胜 `3-1` 首领推进至 **`3-2`**（HP94、金币 45、Lv.9 14/84、9/9）。
- 阻塞根因（经 R6x 日志与 3 张 1080p 原图实证）：
  1. **`tx170 pick:1` 奇兽花园点卡后停在确认按钮**：
     - 点选前（`06-55-12`）卡 1 为 `'努努斯 / ...16%。'`，高亮后 48 帧实机 OCR 中 40 帧丢失尾句号变成 `'...16%'`；`edge_events.send()` 的 `selected(f)` 要求选项文本严格相等，导致连续 24 帧拒判、未点已点亮的「确认选择」`(1492, 600)`；
     - `Page.GARDEN` 未纳入 `MARKED` 且缺少白框选中识别（像素比对确认选中卡四周白框上边 `y=179..182`、下边 `y=426..428`，白像素 >95%），导致 `recover` 无法将「已选卡 1 待确认」结案为 `partial`；且暗化模态下 `BOARD_HP` 同样被遮暗造成无效回退 OCR。
  2. **`t83 choice_pick` 45s 超时取消**：`controller.py` 仅对 `prep_plan` 放宽至 `60s`，长会话 `choice_pick` 仍限 `45s`，恰好在 Gemini 刚吐出合法 JSON 时取消。
- 修复 `f708bd82`：
  1. `tasks/weekly/currency_advisor/edge_perception.py` 新增 `Frame.garden_card_outlined(card)` 检测选中卡上下白框；
  2. `tasks/weekly/currency_advisor/edge_events.py` 将 `Page.GARDEN` 纳入 `MARKED`、新增 `_canonical_choices()` 消除尾句号抖动、屏蔽 `Page.GARDEN` 压暗的 `squad_health`（返回 `hp=None`），并在 `receipt()` 支持 `GARDEN`（无预选 → 仅高亮授权卡）返回 `partial` 只读清锁（兼容账本中带 `。` 的历史 `tx170.before.choices`）；
  3. `tasks/weekly/currency_advisor/controller.py` 将 `SocketAdvisor` 的 60s 上限扩展至 `choice_pick`（`shop_decision` 与 `single_step` 仍限 45s）；
  4. `tests/test_tasks/test_advisor_special_choices.py` 与 `tests/test_tasks/test_advisor_runtime.py` 更新并新增 `GARDEN` 尾句号归一化、`partial` 恢复与 `choice_pick` 60s 超时用例。
- 离线验证：
  - 顾问回归测试集（`tests/test_tasks/test_advisor_*.py` + `tests/test_module/test_advisor_input.py`）：`709` 项全部通过（`test_advisor_special_choices.py` 23 passed，0 failed）。
  - 三张 R6x 1080p 原图离线回放：
    - `06-55-12`（未选）：`outlined=[False, False, False]`、`hp=None`、`counts=()`、`choices` 无尾句号；
    - `06-57-58` 与 `06-59-22`（卡 1 努努斯高亮）：均 `outlined=[True, False, False]`；交替喂给临时账本（含真实 `tx170` 带 `。` 记录）+ 真实 `EdgeBackend` + `Runtime.recover(rollback_swap=True)`，第 2 轮返回 `status=partial`、`tx170` 转为 `partial`（`reason=recover`）、`pending=None`、`interrupted_swap=None`，零输入、零顾问请求；随后 `backend.read()` 返回 `choice_counts=(('selected_card:1', 1),)`、`hp=None`，重授权 `pick:1` 调用 `edge_events.send()` 仅点击一次「确认选择」`(1492, 600)`。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：本机工作区及 `origin/main` 均已同步至最新提交（含 `f708bd82`），保持 Edge 窗口可见（`visibilityState === "visible"`）与原 Notebook 对话，保留原局 `3-2`【奇兽花园】卡 1 已高亮现场（`pending=[{id:170,status:unknown}]`、`interrupted_swap=false`、170 条），**无需**手动点击确认或人工对账，直接运行 `resume` 自动对账将 `tx170` 结案为 `partial` 清锁，随后顾问授权 `pick:1` 将仅点击「确认选择」回到 `3-2` 棋盘并继续推进整局直至结算或新异常。

## R6y 重连丢弃奇兽花园已选高亮，支持 recover 自动 no_effect 收口

- 日志包为 `R6y_b70c1dbe_-1022重连丢弃奇兽花园卡1高亮_确认选择禁用_resume自动recover_tx170_16次unknown保留锁_20261225_0718.zip`，实测 `b70c1dbe`。SHA-256 为 `578511be0b26b9cbba6fbbf929e25d97a91eba80722edff956e748178637a1a6`。
- 根因：云游戏 `-1022` 重连后丢弃了 `tx170` 未提交的卡 1 高亮框，回到未选择任何卡片、确认按钮禁用的初始 `3-2 GARDEN` 界面（与 `R6u` 重连丢弃 `tx164` 确认浮层同理）。`f708bd82` 仅覆盖了「保留 `selected_card:1` 高亮」时的 `partial` 恢复，缺少「`recover` 期间回到未选中初始态」的自动 `no_effect` 收口。
- 修复 `3afdf20a`：
  1. `tasks/weekly/currency_advisor/executor.py` 新增 `_garden_unselected_unchanged(before, state)`（核对同节点 `GARDEN`、`gold` 相等、归一化后 `choices` 完全一致、且交易前后均无预选 `choice_counts`），仅在只读 `recover`（`recovery_stage is not None`）下接入 `_auto_no_effect_unchanged`：连续 3 轮稳定观测一致时自动将 `tx170` 结案为 `no_effect`（`trigger="garden_unselected_unchanged"`）并清空 `pending`（不影响 live `send()` 的两步确认等待，且金币变化或出现选中卡时仍保持 `unknown` 留锁）；
  2. `tests/test_tasks/test_advisor_special_choices.py` 新增 `test_garden_recover_closes_no_effect_when_reconnect_drops_selection`。
- 离线验证：
  - 顾问回归测试集（`tests/test_tasks/test_advisor_*.py` + `tests/test_module/test_advisor_input.py`）：`712` 项全部通过（6.37s，0 failed）。
  - R6y 1080p 原图离线回放（`error_2026-12-25_07-17-00_015910.png`，临时目录账本含真实 `tx170` + 真实 `EdgeBackend` + `Runtime.recover(rollback_swap=True)`）：`outlined=[False, False, False]`，第 3 轮返回 `status=no_effect`（`trigger=garden_unselected_unchanged`、`reason=recover`），`pending` 与 `interrupted_swap` 均清空，零输入、零顾问请求；随后 `backend.read()` 返回 `page=GARDEN stage=3-2 gold=45 hp=None counts=() allowed=('pick',)`。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：本机工作区及 `origin/main` 均已同步至最新提交（含 `3afdf20a`），保持 Edge 窗口可见（`visibilityState === "visible"`）与原 Notebook 对话，保留原局 `3-2`【奇兽花园】未选中现场（`pending=[{id:170,status:unknown}]`、`interrupted_swap=false`、170 条），**无需**手动点选或人工确认，直接运行 `resume` 自动对账将 `tx170` 结案为 `no_effect` 清锁，随后交由顾问重新选择并完成确认回到 `3-2` 棋盘继续推进整局直至结算或新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
