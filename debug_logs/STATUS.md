# 实机联调处理记录

## v4-live-05 已通关结算，原局不要续跑

- 实测 42c9aa81，tx962 为出战回执，最终日志另有整局胜利和晋升成功。block16–21 有人工协助，不能计作全自动通关。原始记录留在本机 userdata/logs/v4-live-05。
- block16 的 tx929 被黑市遮挡。在线移动回执可在两次复核页面、金币与空白区后尝试关闭一次，后续仍须验证角色移动。recover 不点。block17、18 首次开店遇黑市或揭示页交还主循环。
- tx941 的 F3 装备数量为零，详情却有轮滑鞋。红钻拖入可触发配方，现按已读到的材料拒绝此类普通穿戴请求并交顾问改计划。该保护依赖详情识别，不代表所有奇兽花园叠层都已验证。
- 3-7 顾问可见剩余计划数。block21 同节点棋盘派发前变化会记录差异并在确认未发出输入后重新规划。未修改默认 12 份上限。专项 2322 项通过，实机效果待后续获授权的新局验证。

## R12 防缺编出战、合卡/升级后 `replan` 与高难止血上下文修复（已离线通过，待新局 `v4-live-05` 验证）

- 基于 `v4-live-03`（2-1 战败）与 `v4-live-04`（2-2 战败）复盘（两局账本均 `blocks/100tx=0.00`，但多次在备席有可部署角色时缺编出战且 `enemy_rank=72` 下 `hp<=40` 切 `victory` 过晚），本次完成 Python 侧修复（扩展请按下方说明同步并核对 build `1.3.6`）：
  1. **防缺编 `fight` 预检守卫**（`planner.py`）：`History.read()` 收集同节点已被 `illegal_move` 拒绝的 `(name, zone)` 写入 `illegal_zones`；`validate()` 在 `used < limit` 且 `"mv" in state.allowed` 且存在合法非同名、区域匹配、未被 `illegal_zones` 拒绝的备席→场上空位移动时，抛出 `InvalidPlan("fight", ...)` 触发 1-shot 修正。
  2. **升级 / 合卡升星后自动 `replan`**（`executor.py`）：`Executor.run()` 在 `b` 购买触发合卡升星且后续仍含 `fight` 时发射 `trigger="unit_merged"` 并返回 `replan`；在 `xp` 达成目标等级且后续含 `fight`、无 `mv`/`swap`、人口有余量或上限提升时发射 `trigger="capacity_increased"` 并返回 `replan`（保留 `[xp, mv, fight]` 连续执行）。
  3. **高难 `enemy_rank >= 70` 提前切换 `victory`**（`session.py`）：新增 `_victory_hp_cutoff()`；`enemy_rank >= 70` 时第一位面 `hp <= 65`、第二/三位面 `hp <= 75` 即切为 `{"priority": "victory"}` 并隐藏 `uncollected_columns`；无 `enemy_rank` 或 `< 70` 时保持原 `hp <= 40` 阈值不变。
  4. **补齐羁绊、战损与首领战提示**（`edge_perception.py`、`context.py`、`controller.py`、`protocol.py`）：`TRAIT_OCR_ALIASES` 新增 `"星间旅" -> "星间旅人"` 并将 `"幻月游戏·*"` 归并为 `"幻月游戏"`；`board_context()` 跨节点计算 `hp_delta`（已加入 `Runtime.remember()` 白名单）；`protocol.request()` 在 `prep_plan` 不新增 JSON 字段、严格满足 4000 UTF-16 限制下按条件追加首领战、缺编、重掉血（`delta <= -20` 或 `hp <= 40`）提示。
- **离线验证**：
  - 已有回归 `2245 passed` + 新增 4 组单测 `test_advisor_replay_corpus.py` `21/21 passed`（合计 `2249 passed`）。
  - `scripts/replay_r9_corpus.py`：**`25/25 passed`**（含 `R11_1-6_board_traits_normalized`: `('星间旅人', '幻月游戏', '奇兽花园', '追击', '开拓银轨', '击破', '黄金大饭店')`；`ReceiptReader` 较 3 帧 `EdgeReader` **2.96× 加速**）。
- **下一轮实机指引（新局 `v4-live-05`）**：
  1. 执行 `git pull` 拉取最新 `main`；若尚未同步扩展，同步并重载扩展至 build `1.3.6`（本次 Python 修复本身不改线协议）。
  2. 旧局 `v4-live-04` 已在 `2-2` 战败结算（无待决交易），不续跑、不重放 `tx730`；按新局 `v4-live-05` 启动（建议配合用户手动补充进 Gemini 知识库的策略条目）。
  3. 重点观察：是否消除 `used < limit` 缺编出战、日志 `unit_merged` / `capacity_increased` 重规划、高难 `enemy_rank >= 70` 下 `victory` 提前生效、以及 `board_traits` 与 `hp_delta` 首领战提示。

## R11 v4-live-04 已在 2-2 战败结算，停止沿用下方续跑指引

- 据实机交接，90506589 配合扩展 1.3.5 已通过商店识别，tx722–730 已核销，原局无待决交易。出战格式曾由人工纠正一次，该干预不属于账本人工核销。
- 扩展 1.3.6 仅将末尾单键动作 `{"fight":1}` 转成 `{"fight":true}` 后完整校验。Python 提示也给出布尔格式。下次实机运行前需同步并重载扩展，核对 build 1.3.6。旧局已结束，不重放 tx730。

## R11 v4-live-04 2-2 SHOP 排英 / 绯英、单次刷新简写（离线通过，待实机）

- df47d313 的 083809-955a 日志中，第四列排英 17 次、绯英 15 次。按 08-38-41 原图与日志序列重建 30 个三帧窗口，统一为第四列绯英 2 金，保留价格、列号、星级及后缀校验。读盘失败不再消耗节点决策数，进入 decide 后的失败仍计数，无进展保护保留。
- 原 Notebook 可沿用。Python 在开放刷新且商店可见时补充单次刷新示例。GeminiForge-SR 扩展 1.3.5 将单次简写 `{"rf":1}` 转为 `{"rf":[1]}` 再完整校验。需同步仓库扩展到实际部署目录并重载、重新连接原顾问页后才有此兼容能力。不要在有在途请求时重载。1.3.4 仍可使用 Python 侧修复。
- 最近记录至 tx721，先核对现场、原账本和两锁，无锁且同局时 resume。无需重放出售或刷新。记录已发生的会话人工纠正，账本 manual 只统计已登记核销。

## R11 v4-live-04 1-6 BENCH_FULL `changed_bench_marks` / `changed_xp_cost_allowed` 修复（已离线回放通过，待续跑）

- 现状：`57471db1` 已实机通过 `1-5` 补给阶段（`tx668 verified`）及 `tx669` 购买经验（`verified`）；在 `1-6 BENCH_FULL` 连续 10 次 `replan: unstable_frame`（`changed_bench_marks` / `changed_xp_cost_allowed` / `changed_xp_cost_allowed_bench_marks`）后退出。`pending=[]`，无锁，原会话 `/app/604964714461eec0` 保持连接。
- 根因（`error_2026-12-27_07-00-52_079785.png`）：
  1. `Snapshot.bench_marks` 存有 9 张备战席肖像的 256-bit 感知哈希（仅用于溢出回执 `>48-bit` 汉明距离判别），却误参与 `EdgeReader` 的全量等值比较（`compare=True`）；云视频压缩与溢出边框闪动导致 1–2 bit 抖动，反复触发 `changed_bench_marks` 与全量 9 格重扫。
  2. `BOARD_XP_COST = (303, 972, 342, 1008)` 在 `BENCH_FULL` 画面略微裁切数字 `'4'` 下缘/左缘，导致 `experience_cost` 在 `4` 与 `None` 间抖动并翻转 `"xp"` 权限。
- 修复（仅 Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/snapshot.py`：`bench_marks` 设为 `field(default=(), compare=False)`（`facts()` 仍完整落盘供溢出回执核对，`public_facts()` 仍剔除）。
  2. `tasks/weekly/currency_wars_ui.py`：`BOARD_XP_COST` 放宽为 `(298, 970, 350, 1020)`，经 5 张 `BOARD` 与 `07-00-52` `BENCH_FULL` 原图验证均稳定读出 `'4'`。
  3. 回归与回放：`tests/test_tasks/test_advisor_replay_corpus.py` 新增 `test_bench_full_snapshot_ignores_bench_marks_jitter_while_preserving_facts`；`scripts/replay_r9_corpus.py` 新增 `R11_1-6_bench_full_xp_cost_and_stable`。
- 离线验证：
  - 全量 pytest：**`2240 passed in 45.96s`**（`0 failed`）。
  - `scripts/replay_r9_corpus.py`：**`24/24 passed`**（`page=BENCH_FULL, xp_cost=4, allowed=('xp',)`）。
- 续跑指引：拉取最新 `main` 后，保持原存档、原账本 `v4-live-04/e7abd5511a5144aebbdbeb75ef3cfa75` 与原会话 `/app/604964714461eec0`（`pending=[]`，无需重载扩展），直接在 `1-6 BENCH_FULL` 运行 `resume`。

## R11 v4-live-04 1-5 补给阶段「爻光→光」修复（已实机通过 tx668）

- 现状：`v4-live-04/e7abd5511a5144aebbdbeb75ef3cfa75` 已完成 `tx643–667`（1-1 至 1-4 四连胜，24/25 `verified`，1 笔 `rejected(illegal_move)`，`pending=[]`，无锁），停在 `1-5` 补给阶段；顾问会话 `/app/604964714461eec0` 就绪，无需重载扩展。
- 根因（`error_2026-12-27_06-31-56_357279.png`）：整帧缩放 OCR 将首卡「爻光」漏读为单字「光」（未过 `EMPLOYEE_NAME`），导致 `supply_cards()` 只返回 `4/5` 张卡，`_options()` 为空，`edge_choices.read_choice()` 抛出 `UnstableFrame(diagnosis="unclassified")` 并连续 6 次 `replan` 退出。
- 修复（仅 Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_wars_ui.py`：`Frame.supply_cards()` 在某张卡无合法角色名且满足单条非数字/符号残留或装备已确认无名时，补读原生分辨率标题区 `read_local((x - 129, 536, x + 129, 598))`；仅在通过 `EMPLOYEE_NAME` 且与原残留碎片不冲突（`fragment in reread`）时采纳。
  2. `tasks/weekly/currency_advisor/edge_choices.py`：`read_choice()` 细分 `UnstableFrame.diagnosis`（`supply_cards_<n>_of_<m>`、`supply_layout_unknown`、`supply_selection_unknown`、`choice_options_<page>`），不再一律报 `unclassified`。
  3. 回归与回放：`tests/test_tasks/test_advisor_replay_corpus.py` 新增正/负单测；`scripts/replay_r9_corpus.py` 收录 `R11_1-5_supply_yaoguang_reread` 实图验证。
- 离线验证：
  - 全量 pytest：**`2239 passed in 47.67s`**（`0 failed`）。
  - `scripts/replay_r9_corpus.py`：**`23/23 passed`**（`stage=1-5`, `choices=('爻光 / 以太钻头', '星期日 / 折叠小刀', '白露 / 幸运星', '飞霄 / 量产型装甲', '海瑟音 / 光能电池')`）。
- 续跑指引：拉取最新 `main` 后，保持原存档、原账本 `v4-live-04/e7abd5511a5144aebbdbeb75ef3cfa75` 与原会话 `/app/604964714461eec0`（无需重载扩展），在 `1-5 补给阶段`、`pending=[]` 现场直接 `resume`。

## R10 v4-live-03 早期导航阻塞补修（离线验证）

- 截至本轮检查，最新运行仍为 050744-fa1f，账本止于 tx629。尚无 523cf3dd 后的实机日志。续跑按下节核对原局和两锁，不重放已有交易。
- 033336-b032 在 1-2 第二次扫球后超时。03-38-24 原图仍有两球，后续 034253-63f1 从同一位置扫球后推进。普通 CDP 拖动现显式经过本帧球心，保留一次按下和原回执要求。日志新增 reward_sweep 目标和未确认诊断。原日志无逐事件轨迹，无法确定此前超时的具体原因。
- 034253-63f1 在 tx620 后打开 F4 详情等待 24 帧未成功。仅普通场上角色扫描允许在连续四次目标复核通过且后两帧不同的情况下补一次查看。备席、交易、恢复、页面切换、冻结画面不补点。查看成功仍需确认详情页。日志可查 detail_open / retry。
- 顾问与货币战争专项 2300 项、外层 43 项通过。错误帧用于复核目标与冻结帧保护，丢点击恢复和球心事件路径使用模拟输入验证，尚待实机。

## R10 1-8 咖啡结果对话（待实机续跑）

- adc89e1e 已实机通过 tx625–629，包括亮晶晶咖啡与后续对白。05-09-58 现场停在「点击空白处继续」，未决交易和中断换人均为空。不要重放咖啡选择或 tx629。
- 修复对白省略号和独立句号的 OCR 抖动。以错误帧和日志中 30 条翻页后问句重建 10 组三帧输入，签名一致。新版回执要求连续观察到同一变化后的对白。新增流程指标见 [运行手册](../tools/currency_advisor/README.md)。
- 核对原存档、账本及两锁后，在同一 v4-live-03 和 Notebook 上 resume。观察该页是否正常获得新决策、推进到后续页面。无需重载扩展。

## R10 1-8 醒香猫语咖啡菜单（离线回放通过，待实机续跑）

- `cd66c9a0` 的 v4-live-03 在 tx624 后停于茶歇。两次续跑日志均有 changed_shop_version，最后记录无未决交易或换人。账本 blocks/100tx 不覆盖这种派发前停机。
- 04-12-26 与 04-15-41 两张错误帧交替三帧回放，V4 均识别两杯咖啡的名称、可见效果和返回，生命 26、金币 19，进入 choice_pick。头像数字不再参与签名。顾问与货币战争专项 2290 项通过，外层 43 项通过。行内确认及直接转场为模拟验证。
- 沿用 v4-live-03 原存档、账本和 Notebook，核对当前页面及两锁后若仍在原菜单且无锁，直接 resume，无需重载扩展。核对选择、同排确认或直接转场，以及后续回执。未确认时保留现场，不重放上一笔。

实机 Agent 请从 `main` 拉取下列修复后继续 `v4-live-02`。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前待实机闭环的记录；已解决的历史记录（`R4`–`R9a`）已清理，需要追溯可查看 git 历史。

## P0/P1/P2 可靠性与无人值守专项优化（`14c3fa0e` 之后，准备新一轮完整测试）

- 基于 `14c3fa0e` 与真实账本只读统计（`scripts/advisor_metrics.py`），集中落地 P0/P1/P2 改进并清理已闭环旧日志包 `R9t`–`R9w`（保留 `R9x_*.zip`）。**无需重载 Chrome 扩展**。
- **P0 修复**：
  1. **加固并提交 `_equipment_elsewhere()`**（`executor.py`、`entry.py`、`match.py`）：补齐 `gold`/`level`/`exp` 判空守卫与 `bag_space`/`portrait` 校验；允许在线执行和 `recover` 在连续两帧完全一致（含相同 `other_slot`）时核销为 `partial`，落盘原因分别保留 `eq_other_slot:<slot>` / `recover:eq_other_slot:<slot>`，避免 `tx568` 类误落邻卡的交易丢失可追溯信息或因 `exp=None` 触发 `TypeError`。
  2. **修复 `Roster.identify()` 同名多卡肖像消歧**（`edge_board.py`）：改为按 `unit.name` 聚合最高分后再比较 Top-1 / Top-2 差值（`>= 0.85` 且分差 `>= 0.12`），消除持有同名双卡时差值为 `0` 导致消歧失效的问题。
- **P1 增强**：
  3. **长距离装备折线安全拖拽**（`edge_input.py`、`adapter.py`、`edge_items.py`）：新增 `waypoints` 支持（总拖动时长按欧氏距离等比分配，不增加耗时），仅对右侧背包/工具栏（`x >= 1650`）拖往左侧前/后台卡（`x < 1120, y < 760`）绕行卡牌上方（`y=240`）或行间空隙（`y=545`），降低跨屏拖拽滞后误挂邻卡（`tx568` 类）风险；修复 `_timed_drag` 浮点残差边界（`remaining <= 1e-9`）。
  4. **前后台跨区肖像匹配**（`edge_board.py`）：`_matches()` 支持 `front ↔ back` 跨区多尺度匹配（仍维持 `>= 0.78` 严阈值），改善 `tx485`（`F4 → R1`）类重连或移动后的被动识别。
  5. **`mv` 第 3 级只读详情兜底**（`ports.py`、`edge_board.py`、`adapter.py`、`executor.py`）：新增 `MoveReceiptCheck` / `inspect_slot_identity()`；仅在线执行模式且连续 3 polls 逐格占用、星级、装备与容量完全吻合时，只读打开一次目标详情核对姓名并立即关闭（`tier=3`, `trigger=detail_panel_move_verified`）。纯 `recover` 仍保持 100% 零点击。
- **P2 工程化**：
  6. **S2 装备模板完整性门禁**：`tests/test_tasks/test_advisor_inventory.py` 新增 `test_all_s2_recipe_and_basic_equipment_have_icon_templates()`，静态核对 `BASIC | FULL_LOADOUT_ITEMS | RECIPES | A820_RECIPES` 共 **50** 件物品全部覆盖（缺失 `0`）。
  7. **扩展离线回放库与量化指标脚本**：`scripts/replay_r9_corpus.py` 新增 `R9x`（`tx465`、`F4` Sobel 双装备计数、`tx510` 反卫星狙击枪）及 `tx568` 实图验证；新增只读账本统计脚本 `scripts/advisor_metrics.py`（`?mode=ro`）。
- **离线验证与基线指标**：
  - 全量 pytest：**`2218 passed in 44.21s`**（`0 failed`）。
  - R9 离线回放库 `scripts/replay_r9_corpus.py`：**`22/22 passed`**（`ReceiptReader` 较 3 帧 `EdgeReader` **3.07× 加速**）。
  - `scripts/advisor_metrics.py` 当前基线（584 笔）：
    - `v4-live-01`（`tx1–266`）：`auto_verified_rate=93.23%`, `blocks/100tx=12.03`, `manual=2`
    - `v4-live-02/72b1`（`tx267–454`）：`auto_verified_rate=94.15%`, `blocks/100tx=9.04`, `manual=0`
    - `v4-live-02/ae8e`（`tx455–555`）：`auto_verified_rate=89.11%`, `blocks/100tx=5.94`, `manual=4`
    - `v4-live-02/6729`（`tx556–584`）：`auto_verified_rate=96.55%`, `blocks/100tx=3.45`, `manual=0`
- **执行 Agent 下一步指引（新一轮完整测试）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 如沿用当前 `v4-live-02/6729` 局（`1-7` 停在 `pending=[]`），先核对状态；若开新一轮完整无人干预测试，使用 `M7A_ADVISOR_MODE=execute` 并配合原 `M7A_ADVISOR_SCOPE=main`、`M7A_ADVISOR_MATCH=v4-live-02`（或按用户指定新 match）；
  3. 跑完后使用 `scripts/advisor_metrics.py` 对比 `blocks/100tx`、`auto_verified_rate` 与 `manual`，并留意日志中的 `eq_other_slot`、`detail_panel_move_verified` 及跨屏装备拖拽落点。

## R9x 联调补丁复核与修复（已战败结算，无待续交易）

- [日志索引](README.md) 对应 `556f59ee`。本轮使用 `2975c66b` 加现场补丁。tx455–555 中有五笔人工核对，最终 2-5 战败，无待决交易。不能据此认定全程无人干预。
- SHOP 完整及局部观察忽略被遮挡的生命值，合并备战以棋盘为准。姓名修正仅用于顾问名称归一化。保留投资卡边框、肖像消歧、重复上阵提示修正，备席部署按换位后仍在场的同名角色预检。
- 整局首次开店遇遭遇页，点击后等待两帧完整且一致的选项才交还。1-7 原图可读两项，2-5 错误帧仅有标题，后续交接以模拟帧序列验证。出战前遇同节点可选 HACK 或出战、合成、穿戴前同节点棋盘变化，拒绝旧步骤并进入现有有界重规划。preflight_changed 记录差异字段名。
- V4 独立计数器仅在金框歧义时增加居中双框边缘复核。22-24-41 的 F4、22-52-27 的 F2/F4 均读为 2。使用反卫星狙击枪模板，未采用拖动未知格的临时逻辑。临时账本加载 tx510 前态及 22-30-23、22-32-41 两帧，recover 为 partial。现场补丁期间 tx511 穿戴已 verified。
- 离线顾问与货币战争专项 2273 项、外层 unittest 43 项通过。下次已授权实机联调请核对遭遇过渡、延迟 HACK、装备计数、人工对账次数和 preflight_changed。历史人工核销不能作为自动核销通过的证据。

## R9w 与后续实机记录（原局已结算，勿按下方历史指引续跑）

- R9w 包截至 tx446。后续本地运行 20261226-140317-3138 和账本已至 tx454，原局 3-4 战败结算。tx443 已实机确认为 partial。无需再次 recover 或 resume 本局。
- 135712-984e 和 140317-3138 日志中，tx444/F2、tx447/F4、tx452/R2 拖动碎星斩舰刀后分别有 3、3、2 条 OCR 显示“当前装备不符合穿戴条件”。未确认具体限制，不据此禁用此装备。
- 新版仅在派发前没有残留提示、派发后至少两张不同画面出现拒绝提示且原有核验确认未生效时，写入 eq_condition_refused 并反馈顾问。同节点相同装备和目标状态的重复指令在预检拦截。tx446 同节点棋盘穿戴前变化交回有限重规划，无输入重放。待后续获授权的实机对局验证。

## R9v 3-4 tx443 合成后未识别成品（离线恢复为 partial，待实机）

- [R9v 日志索引](README.md) 对应 `acf18c39`，实测 `4f510104`。3-2 两张银狼报价读取通过。tx437 弹窗未出现后自动对账为 no_effect。tx443 两把折叠小刀的配方确认后 produce_timeout，最后一次实机 recover 仍为 unknown。
- 09-15-13 和 09-16-18 两张原图中，第三格碎星斩舰刀受背包放大裁切影响。扩展图集统一补充已有的放大内部图案匹配，保留原阈值及交易判据。对比 12-25/26 的 91 张截图、190 个背包格，仅这两处从未知变为碎星斩舰刀。临时账本加载包内 tx443 前后状态，两帧 recover 返回 partial，F2 装备数 2→2。顾问与货币战争专项 2250 项通过。
- 下次沿用原局、原账本与 Notebook，先核对当前页面和未决记录。若仍为 3-4 BOARD 且 tx443 待核，先 recover，不重放合成。若 partial 且两锁均空，再 resume，由顾问根据当前背包和目标决定穿戴。仍 unknown 则保留锁并记录背包变化。无需重载扩展。

## R9u 开店遇投资策略及 3-2 商店 OCR 抖动（已离线回放，待实机）

- [R9u 日志索引](README.md) 对应 `af5a3b4a`，实测 `c69f0f76`。tx418–433 已核销，未重派 tx416/417 的合成。包内最终状态为 3-2 SHOP，pending 为空，无中断换人。
- 首次开店前后出现投资策略时，若连续两帧完整标题一致、无预选、无节点冲突，交回整局调度。计划执行中切页不适用。使用 08-12-53 原图模拟弹窗交接通过。
- tx433 后 08:18:13–33 的 24 条备战整屏 OCR 中，13 条在第一个「银狼LV.999」后多出独立 Y。08-18-33 原图本身可读五列。按日志在第一列注入 Y 作三帧对照，旧解析丢一列，新解析仅在同列局部姓名相符且局部价格合法时接受，五列一致。没有六次失败的逐帧原图，不能确认所有失败都由此引起。后续 replan 的 diagnosis 可区分缺列、字段变化和数值投票冲突。
- 顾问相关 pytest 885 项、货币战争 pytest 1363 项通过。下一轮沿用原对局和账本，先检查当前页面及未决状态。仍是原局且无锁时从现有页面 resume，核对五列和常规决策，不重放 tx433。不需要为复测重开对局或重载扩展。

## R9t 43f23a1c 实机验证（tx404–415 全 verified，推进至 3-1）+ 合成派发阶段自动对账、跨进程 `no_effect` 抑制与诊断修复

- 日志包为 `R9t_43f23a1c_v4-live-02_重连2-7BOARD直接resume_openshop核销tx404verified_tx405-415全verified击败2-7首领进3-1_tx416tx417craft连续24polls超时unknown_recover均no_effect清锁保留锁_20261226_0730.zip`，实测 `43f23a1c`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理已闭环旧包 `R9s_*.zip`）：
  - `open_shop_for_reconcile()` 与 `R9s tx404` 特殊箱子原地刷新核验双双实机通过：重连 `2-7 BOARD` 直接 `resume`，自动重开商店并 2 polls 核销 `tx404 b 5` 为 `verified`；随后 `tx405`–`tx415`（含 2-7 首领战与 3-1 `tx414` 武装箱选择）全部 `verified`。
- **新阻塞根因（`3-1 BOARD` `tx416`/`tx417` `craft ["光能电池", "折叠小刀", "F2"/"R2"]`）**：
  - 两次派发均在 `io.drag(*points)` 后等待 `INVENTORY_CRAFT` 确认浮层满 24 polls 超时，原 `Executor._step()` 直接捕获 `BaseException` 落入 `unknown (reason="dispatch")`，绕过了 `_observe()` 分级回执；随后两次 `recover` 均以 3 polls 确认为 `no_effect`（`craft_snapshot_unchanged`）。
  - 现有 `History` 未追踪材料拖拽阶段失败的 `craft no_effect`，导致切换穿戴目标（`F2 → R2`）后重复派发。
- **原版 `_a820_inventory_action()` 与 V4 `edge_items.send()` 对比（`tx327` vs `tx416`/`tx417`）**：
  - 原版 `_a820_inventory_action_key()` 注释明确「配方先在背包生成，换穿戴目标不会改变合成预览」，抑制键为 `(None, action)`；V4 此前未按材料对跨进程抑制。
  - 原版跨列按 `(source, destination) = sorted(points, reverse=reverse_recipe)` 先左后右、同列保留从上到下，并在预览不符时支持 `reverse_recipe`；V4 `edge_items.send()` 使用 `points.sort()` 同列从上到下拖拽（`R9t` 实图 `tx416`/`tx417` 为 `(1844, 248) 折叠小刀 → (1844, 325) 光能电池`，`dx=0, dy=77, same_col_down`）。
  - 实图观测差异：`tx416`/`tx417` 第 0 格 `折叠小刀 (1844, 248)` 右下角存在粉色角标像素（`pink_px=229`，来源为 2-7 阿哈武装箱选择所得），且 `inventory_craft_prompt` 在两张错误截图上均为 `None`（`popup_absent`）；历史 `tx327`（`1-9`，`光能电池 + 折叠小刀 → F1`）无错误前截图，仅日志显示 drag 后 1 poll 即进入 `INVENTORY_CRAFT`，两者拖拽方向、角标与是否因页面未响应弹窗尚不能单凭现有截图归因给单一因素。
  - 历史 `tx164`（`3-1`，`error_2026-12-25_03-36-45_377076.png`）已复核为 `INVENTORY_CRAFT` 可见且读出 `连击星徽 (折叠小刀, 蓝钻)`，用于区分 `popup_absent` / `popup_unreadable` / `recipe_mismatch`。
- **本次修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**；不扩大等待时间、不盲目重试、不清锁、不永久禁用配方、不改决策协议字段）：
  1. **执行子阶段记录与有界自动对账**（`__init__.py`、`adapter.py`、`executor.py`、`match.py`）：
     - 新增 `DispatchTimeout(stage, diagnostic, details)`；`Interaction.wait()` 保持 24 polls / 0.12s 不变，在已发送输入后抛出带子阶段与诊断信息的 `DispatchTimeout`。
     - `Executor._step()` 对 `craft` 的 `craft_drag_prompt` / `craft_confirm_produce` / `craft_equip_drag` 超时接入有界只读 `_observe()`（最多 6 polls，严格保留全部不变量）：盘面完全未变且连续 3 polls 一致时自动核销为 `no_effect`（记录 `reason="<substage>:<diagnostic>"`）；产物已生成或已穿戴时分别核销为 `partial`/`verified`；证据不足或任何异常均保留交易锁（`unknown`, `reason="dispatch:<substage>:<diagnostic>"`）。
     - `_recover_one()` 在 `no_effect` 核销 `dispatch:` 记录时保留原失败子阶段前缀 `recover:<substage>:<diagnostic>`。
     - `MatchFlow._play()` 允许在 `INVENTORY_CRAFT` 核销为 `no_effect` 后继续重规划。
  2. **跨进程、按失败子阶段与背包状态区分的 `no_effect` 抑制**（`planner.py`）：
     - `History.read()` 新增 `blocked_crafts`（从 SQLite 账本重建，天然跨进程）：同节点材料拖拽/确认阶段 `no_effect`（兼容现有 `v4-live-02` `tx416`/`tx417` 的 `reason="recover"` 且非工具背包未变记录），在**当前非工具背包排列完全一致**时，按材料对 `(a, b)` 抑制，**单纯更换穿戴目标（`F2 → R2`）无法绕过**。
     - 背包发生任何变化、同一多步计划中前序 `eq`/`use`/`craft` 改动背包、节点推进或该配方后续成功，均自动解除抑制，绝不永久禁用配方。
  3. **结构化合成诊断与遥测**（`edge_items.py`、`telemetry.py`）：
     - 新增 `_locate_items()`、`_drag_direction()`、`classify_craft_prompt_timeout()`，在超时及成功路径发射 `craft_diag` 事件并记录 `src_x/y`、`dst_x/y`、`src_index/dst_index`、`direction`、`popup_seen`、`popup_readable`、`recipe_matched`、`diagnosis`（明确区分 `popup_absent`、`popup_unreadable`、`recipe_mismatch`）。
  4. **反馈给 Gemini**（`controller.py`、`protocol.py`）：
     - `Runtime._step()` 向顾问传入过滤掉当前暂禁配方的 `advised_state`（若无其他可用配方则从 `allowed` 移除 `"craft"`），在内存 `receipts` 窗口中附带失败子阶段与 `suppressed_same_bag` 标记（不改账本、不新增协议字段），并在 `protocol.request()` 中追加简洁的「暂禁配方」提示；保留 Gemini 全部装备与战略决策权。
  5. **R9t 回归与负样本**（`tests/test_tasks/test_advisor_replay_corpus.py`、`scripts/replay_r9_corpus.py`）：
     - 覆盖子阶段自动对账/保留锁、跨进程 `F2 → R2` 抑制与背包变化/多步改包/跨节点/他配方负样本、`popup_absent`/`popup_unreadable`/`recipe_mismatch` 诊断分类、`Runtime` 过滤与提示反馈，以及 `R9t`（`tx416`/`tx417`）与 `tx164` 实图回放。
- **离线验证**：
  - R9 离线回放库 `scripts/replay_r9_corpus.py`：**`18/18 passed`**（含 `v4-live-02` 真实账本临时副本 `3-1` 抑制验证：`pending=None, blocked_f2=True, blocked_r2=True, cleared=True`；`ReceiptReader` **3.25× 加速**）。
  - 全量 pytest：**`2178 passed`**（`0 failed`）。
- **执行 Agent 下一步操作指引（R9u）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 直接从原 **`3-1 BOARD`、`pending=[]`、`interrupted_swap=false`** 状态运行 `resume`（沿用 `M7A_ADVISOR_SCOPE=main`、`M7A_ADVISOR_MATCH=v4-live-02`、`M7A_ADVISOR_GOALS`）；
  3. 预期本轮在 `3-1` 背包未变前自动抑制 `光能电池+折叠小刀` 并把原因反馈给 Gemini，改走其他可执行动作推进 `v4-live-02` 至 `3-7` 结算；若背包变化后再次尝试合成触发超时，日志将直接给出 `craft_diag`（源/落点、方向、弹窗与配方匹配分类）及有界自动对账结果。

## R9s 21a20a7d 实机验证（tx401–403 verified）+ V4 感知识别与执行可靠性专项重构 + `tx404` 特殊箱原地刷新修复

- 日志包为 `R9s_21a20a7d_v4-live-02_重连2-7BOARD直接resume_openshop核销tx401verified_tx402-403全verified_tx404购阿哈简易武装箱后留SHOP第5列变知更鸟2_16pollsunknown_recover12pollsunknown保留锁_20261226_0630.zip`，实测 `21a20a7d`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理已闭环旧包 `R9r_*.zip`）：
  - `21a20a7d` 特殊商店物品定价与 `3dce8db2` `open_shop_for_reconcile()` 双双实机通过：`resume` 自动重开 `2-7 SHOP` 并 2 polls 核销 `tx401 rf` 为 `verified`；随后 `tx402 s 8`、`tx403 b 4` 均为 `verified`。
- **新阻塞根因（`06-25-12` / `06-26-46` `tx404 b 5` 购买 `阿哈·简易武装箱`，售价 `6`）**：
  - 实际已扣费 `42 → 36`，备席 `B4` 出现武装箱（`empty`: `[B4, B8, B9] → [B8, B9]`），但商店第 5 列**未售空**而是原地刷新为 `知更鸟 2`（`sold_out=[4]`），导致 `economic_receipt()` 原先要求 `5 in after.sold_out` 而返回 `unknown`。
- **本次专项重构与修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**；详见 `docs/V4_PERCEPTION_RELIABILITY_ARCHITECTURE.md`）：
  1. **字段级未知状态与影响范围**（新增 `tasks/weekly/currency_advisor/observation.py`）：定义 `UNKNOWN` / `FieldValue`、`ShopSlotState(card/empty/unknown)`、`PartialObservation` 与 13 种动作 `IMPACT_SCOPES` / `receipt_projection()`，明确区分「确认空值」与「无法确认」。
  2. **决策快照与回执读取解耦 + 分级识别**（新增 `tasks/weekly/currency_advisor/receipt_reader.py`，更新 `ports.py` / `adapter.py` / `executor.py`）：
     - 决策路径仍保持 `EdgeReader`（3 帧全量严格模式）；
     - 回执路径新增 `ReceiptReader.read_receipt()`（单帧局部读取，基准实测 **2.98× 加速**：`5067.1 ms → 1703.1 ms`），并支持 `SHOP` 无关列 `unknown` 时的严格局部核验 `verify_scoped_shop_receipt()`（局部快照 `allowed=()` 绝不流向决策）；
     - 双帧复核（Tier 2）改用 `receipt_projection()`，无关字段（`hp`/`traits`/`enemy_affixes`/无关槽位）抖动不再重置收敛；保留 Tier 3（在线 `eq`/`craft` 只读详情回退）与 Tier 4 可选 `ReceiptVLM` 钩子。
  3. **`R9s tx404` 特殊箱子原地刷新核验**（`backend.py` & `receipt_reader.py`）：允许 `_is_shop_special_item` 购买后同节点、精确扣费、目标列原地替换为新商品、其余列未变且备席空位严格减 1 时判为 `verified`。
  4. **R9 离线回放库与回归测试**：新增 `scripts/replay_r9_corpus.py` 与 `tests/test_tasks/test_advisor_replay_corpus.py`。
  5. **本地星级/装备分类模型可行性评估**：见 `docs/V4_PERCEPTION_RELIABILITY_ARCHITECTURE.md`（85 张截图 / 859 槽位实测分布与 `onnxruntime`/`openvino` 延迟基准）。
- **离线验证**：
  - 全量 pytest：**`2174 passed in 44.87s`**（`0 failed`）。
  - R9 离线回放库 `scripts/replay_r9_corpus.py`：**`14/14 passed`**（全部负样本 **0.00% 误判**，`ReceiptReader` **2.98× 加速**）。
  - 实机原图 `error_2026-12-26_06-25-12_837539.png` 与 `error_2026-12-26_06-26-46_970659.png` + 真实 SQLite 临时副本离线 `recover()` 回放：两帧均直接返回 **`verified`**（`pending_after=None`，`tx404.status="verified"`，`gold=36`，`empty=['B8', 'B9']`）。
- **执行 Agent 下一步操作指引（R9t）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 若 Edge 仍在 `2-7 SHOP`：先运行 `recover`（预期 `tx404 verified`，`pending=[]`，`gold=36`），再运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）；
  3. 若空闲 `-1022` 重连后商店已收起为 `2-7 BOARD`：**直接运行 `resume`**（`open_shop_for_reconcile()` 会自动重开 `2-7 SHOP` 并核销 `tx404`），继续推进 `v4-live-02` 至 `3-7` 结算。

## R9r 47c01995 实机验证（tx386 HACK + tx387 数据拷贝仪LV.2 + tx388–400 全 verified，至 2-7），修复商店特殊物品列「阿哈·简易武装箱」定价

- 日志包为 `R9r_47c01995_v4-live-02_recovertx386HACKverified_resume完成数据拷贝仪LV2选择推进tx387-400全verified至2-7_tx401刷新遇阿哈简易武装箱特殊列16unstableunknown_recover仍unknown保留锁_20261226_0615.zip`，实测 `47c01995`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理已闭环旧包 `R9q_*.zip`）：
  - `47c01995` **`HACK` 购买回执与 `"确认更换"` 按钮双双实机通过**：`recover` 2 polls（8s）核销 `tx386` 为 `verified`；`resume` 顺利完成 `tx387 pick 2`（`数据拷贝仪LV.2`），并推进 **`tx388`–`tx400` 共 14 条连续 `verified`**（`2-6 → 2-7`，`valid_rate=1.0`）。
- **新阻塞根因（`06-08-53` / `06-10-21` `tx401 rf`，刷新后第 5 列出现「阿哈·简易武装箱」售价 `6`）**：
  - 刷新实际已扣费（`43 → 41`），5 列变为 `万敌 2 / 花火 2 / 真珠 1 / 爻光 3 / 阿哈·简易武装箱 6`；
  - `edge_perception.shop_quote()` 原先在解析商品名前就用 `legal = range(1, 6)` 过滤 1★ 报价，误把官方 S2 特殊商店物品 `阿哈·简易武装箱`（售价 `6`）丢弃，触发 `len(known) + len(sold) == 4 != 5` → `UnstableFrame`。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_perception.py`：新增 `_is_shop_special_item(name)`（匹配 `ui.WEAPON_BOXES` 或 `阿哈·`/`开拓·`/`幻月·` 前缀），将 `legal` 区间校验移至姓名解析后，特殊物品 1★ 允许售价 `range(1, 21)`，普通 1★ 角色仍严格保持 `range(1, 6)`。
  2. `tasks/weekly/currency_advisor/backend.py` & `executor.py`：防御性支持购买特殊商店物品后直接弹入 `Page.CHOICE`（`choice_kind in ITEM_CHOICES`）的精确扣费回执核验与立即 `replan`。
  3. `tests/test_tasks/test_advisor_edge_perception.py` & `test_advisor_edge.py`：新增 `test_shop_quote_accepts_aha_special_crate_price_six_and_keeps_regular_cap` 与 `test_shop_buy_special_crate_verifies_item_choice_overlay`。
- **离线验证**：
  - 全量 pytest：**`2169 passed in 54.98s`**（`0 failed`）。
  - 实机原图 `error_2026-12-26_06-08-53_902830.png` 与 `error_2026-12-26_06-10-21_874993.png`（严格复用线上 `ocr.recognize_multi_lines(np.asarray(im))`）+ 真实 SQLite 临时副本离线 `recover()` 回放：两帧均完整读出全部 5 列含 `阿哈·简易武装箱 (6)`，`recover()` 均直接返回 **`verified`**（`pending_after=None`，`gold=41`）。
- **执行 Agent 下一步操作指引（R9s）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 若 Edge 仍停在 `2-7 SHOP`：先运行 `recover` 预期核销 `tx401` 为 `verified`（`pending=[]`，`gold=41`），再运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）；
  3. 若空闲 `-1022` 重连后商店已收起为 `2-7 BOARD`：**直接运行 `resume`**（`3dce8db2` 的 `open_shop_for_reconcile()` 会自动重开 `2-7 SHOP` 并核销 `tx401`），继续推进 `v4-live-02` 至 `3-7` 结算。

## R9q 3dce8db2 实机推进（tx378–385 全 verified，至 2-6），修复商店购买触发 `HACK` 叠层回执及 `"确认更换"` 按钮

- 日志包为 `R9q_3dce8db2_v4-live-02_resume核销tx378fight_tx379-385全verified至2-6_tx386购买遇HACK骇入效果选择页16pollsunknown_recover仍unknown保留锁_20261226_0534.zip`，实测 `3dce8db2`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机进展**：
  - `resume` 自动核销 `tx378 fight` 为 `verified`；
  - `2-5` 胜利进入 `2-6`，连续完成 `tx379 s 2`、`tx380 b 3`、`tx381 rf`、`tx382 b 3`、`tx383–385 rf ×3`（共 **8 条连续 `verified`**，`valid_rate=1.0`）。
- **新阻塞根因（`05-30-24` / `05-32-23` `tx386 b 2`，购买 `银狼LV.999` 合并升 2★ 触发 LV.2 `HACK` 叠层）**：
  1. `backend.economic_receipt()` 原先要求 `after.page == before["page"]`（`"SHOP"`），未接受 `op.code == "b"` 从 `SHOP` 触发 `BENCH_OVERLAY_PAGES` 叠层（`HACK` 等）；`Executor.run()` 也仅对 `("mv", "swap")` 在叠层后 `replan`，未覆盖 `"b"`；
  2. **主动发现**：LV.2 `HACK` 升级确认按钮文案为 **`"确认更换"`**（`(1492, 600)`），而 `edge_events._confirm()` 原先只识别 `"确认选择"`，将在随后的 `HACK pick` 处阻塞。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/backend.py`：`economic_receipt()` 新增严格校验分支，允许 `op.code == "b"` 从 `SHOP` 进入 `BENCH_OVERLAY_PAGES`，要求同节点、精确扣费 `spent == bought["cost"]`、`level`/`exp` 一致（若可见）、选项非空且 `"pick" in allowed`，以及 `choice_kind` 与 `bought["name"]` 均匹配 `BENCH_OVERLAY_SPECS`。
  2. `tasks/weekly/currency_advisor/executor.py`：`Executor.run()` 中将 `("mv", "swap")` 扩为 `("b", "mv", "swap")`，购买触发叠层后立即返回 `replan` 交还 `choice_pick`。
  3. `tasks/weekly/currency_advisor/edge_events.py`：`Page.HACK` 的 `_confirm()` 同时识别 `"确认选择"` 与 `"确认更换"`（仍保留 `hack_unselected_prompt()` 对未选中红字提示的拦截）。
  4. `tests/test_tasks/test_advisor_edge.py`：新增 `test_shop_buy_receipt_verifies_hack_overlay_and_rejects_mismatched` 与 `test_hack_confirm_supports_replace_label_after_selection`。
- **离线验证**：
  - 全量 pytest：**`2167 passed in 47.25s`**（`0 failed`）。
  - 实机原图 `error_2026-12-26_05-30-24_592539.png` 与 `error_2026-12-26_05-32-23_232778.png`（严格复用线上 `ocr.recognize_multi_lines(np.asarray(im))`）+ 真实 SQLite 临时副本离线 `recover()` 回放：两帧均直接返回 **`verified`**（`pending_after=None`，`after["page"]="HACK"`，`after["gold"]=18`），且 `edge_events._confirm(fr) is None`（未选中态确认按钮仍被正确拦截）。
- **执行 Agent 下一步操作指引（R9r）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `2-6 HACK` 叠层现场（若空闲超时断开，仅经「继续进度」重连回 `2-6`，**切勿手动选择骇入效果或点击确认更换**）；
  3. 先运行 `recover`：**预期直接核销 `tx386` 为 `verified`（exit 0，`pending=[]`，`page=HACK`，`gold=18`）**；
  4. 随后运行 `resume`（沿用 `M7A_ADVISOR_GOALS`）完成 `HACK` 选择（`确认更换`）并继续推进 `v4-live-02` 至 `3-7` 结算。

## R9p 实机接管闭环（tx369 核销 verified，2-5 备战完成并已进入战斗，交由执行 Agent 接管）

- 本轮直接接管 `v4-live-02`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`），处理 `R9p`（`d5b9687a`）反馈的「重连后 `2-5 SHOP` 收起为 `2-5 BOARD` 导致 `tx369` 无法核销」问题。
- **已清理已实机闭环日志包**：`R9o_*.zip`、`R9p_*.zip`。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_match.py`：新增 `EdgeMatch.open_shop_for_reconcile(stage)`，仅在同节点 `BOARD`、商店关闭、无入场横幅时重新打开商店面板供只读对账，不改动任何游戏资源。
  2. `tasks/weekly/currency_advisor/match.py`：`MatchFlow._reconcile()` 在调用 `runtime.recover()` **之前**检测到同节点 `SHOP` 类未决交易（`b` / `rf`）且无 `interrupted_swap`、当前画面处于 `BOARD` 时，先调用 `open_shop_for_reconcile(stage)` 打开商店，再直接进入 `recover()` 核销（避免在 `BOARD` 上空跑 60s 超时；纯 `M7A_ADVISOR_MODE=recover` 仍保持 100% 零点击契约）。
  3. `tests/test_tasks/test_advisor_match.py`：新增 `test_reconcile_opens_collapsed_shop_for_pending_shop_action`（覆盖 `ok` / `wrong_stage` / `swap` / `board_action`）。
- **实机验证结果（`2-5` 已完成备战并进入战斗）**：
  - `d5b9687a` 三次局部报价一致确认与本轮 `open_shop_for_reconcile()` 均**实机通过**：`shop_open` 自动重开 `2-5 SHOP`（3.8s），`recover` 2 polls（9.3s）核销 **`tx369 b 3` 为 `verified`**。
  - 随后自动推进 `2-5` 备战：`tx370 b 4`、`tx371 mv F4→B6`、`tx373 mv B6→F4`、`tx374 pick 4`、`tx375 mv F4→B2`、`tx376 mv B5→F4`、`tx377 eq 轮滑鞋→F4` 全部 **`verified`**（`tx372` 派发前 `not_sent` 驳回并安全回滚）。
  - **`tx378 fight` 已派发并收到 `receipt op=fight status=verified page=BATTLE`（05:16:53）**；按用户指示在进入战斗瞬间仅退出测试进程，**Edge 与游戏保持运行**。
  - 注：因测试监控脚本在 `receipt` 事件打印瞬间发送 `SIGINT`，账本中 `tx378` 当前记录为 `status=attempted`（`interrupted_swap=None`），**执行 Agent 运行 `resume` 时 `MatchFlow._reconcile()` 会自动核销 `tx378`（`BATTLE` / `NODE_RESULT`）并继续推进**。
- **离线验证**：
  - 全量 pytest：**`2165 passed in 47.26s`**（`0 failed`）。
- **执行 Agent 接管指引（R9q）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 游戏已在 Edge 中运行于 `2-5` 战斗/结算（若空闲超时断开，仅经「继续进度」重连）；
  3. 直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`），`MatchFlow._reconcile()` 会自动核销 `tx378 fight` 并继续推进 `v4-live-02` 至 `3-7` 结算。

## R9o 6aaebf03 实机推进（tx360–368 全 verified，至 2-5 SHOP），修复商店缩放报价误读导致的 `tx369` 锁

- 日志包为 `R9o_6aaebf03_v4-live-02_从大厅继续进度回2-4resume_tx360-368全verified推进2-5_tx369购买回执16unstableunknown_recover仍unknown保留锁_20261226_0440.zip`，实测 `6aaebf03`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机进展**（已清理上一节点旧包 `R9n_*.zip`）：
  - 经大厅「继续进度」回 `2-4 BOARD` 后直接 `resume`；
  - `tx360`–`tx368`（9 条连续 `verified`，**自 `1e4a3bae` 以来累计 38 条动作连续 `verified`**）推进 `2-4 → 2-5 SHOP`。
- **新阻塞根因（`04-36-34` / `04-37-41` `tx369 b 3`，16 polls `unstable` → `unknown` 保留锁）**：
  - 实机 `adapter.capture()` 调用 `ocr.recognize_multi_lines(np.asarray(image))` 时，整帧缩放图持续把第 2 列 `乱破` 的右侧报价 `'3'` 误读为 `'5'`（`row=[('乱破', (676, 306)), ('5', (858, 306))]`）；
  - 与此同时，原生分辨率局部报价框 3 次独立裁剪（`p0`、`confirm_a`、`confirm_b`）一致读出 **`'3'`**；
  - 因 `shop_quote()` 拒绝 `'5' != '3'` 冲突，`Frame.offers` 丢弃了第 2 列，触发 `len(known) + len(sold) == 4 != 5` → `UnstableFrame("有商品列无法确认，已停止操作")`。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_perception.py`：保持 `shop_quote()` 严格冲突拒绝不变；在 `Frame.offers` 中当 `quote is None` 且 `price is not None`、尾部纯数字框位于右侧报价区（`x >= col_x + 195`）时，追加两次独立原生分辨率局部裁剪确认（`(x+200, 280, x+247, 335)` detect+rec 及 `(x+204, 284, x+243, 331)` rec-only），**仅在三次局部报价完全一致时**剥离缩放误读的尾部数字并重新调用 `shop_quote()`。
  2. `tests/test_tasks/test_advisor_edge_perception.py`：新增 `test_shop_offers_resolves_downscaled_price_misread_only_on_three_crop_consensus`（覆盖三次一致放行、任一次不一致拒绝、非报价区数字拒绝）。
- **离线验证**：
  - 全量 pytest：**`2161 passed in 45.40s`**（`0 failed`）。
  - 实机原图 `error_2026-12-26_04-36-34_451046.png` 与 `error_2026-12-26_04-37-41_439988.png`（严格复用线上 `ocr.recognize_multi_lines(np.asarray(im))`）+ 真实 SQLite 临时副本离线 `recover()` 回放：
    - 两帧均完整读出 `[(2, '乱破', 3), (4, '符玄', 3), (5, '知更鸟', 2)]`、`sold_out=(1, 3)`、`gold=28`；
    - 两帧 `recover()` 均直接返回 **`verified`**，`pending_after=None`，`tx369.status="verified"`。
- **执行 Agent 下一步操作指引（R9p）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `2-5 SHOP` 现场（若空闲超时断开，仅经「继续进度」重连回 `2-5`，**切勿手动购买、刷新或关闭商店**）；
  3. 先运行 `recover`：**预期在 `2-5 SHOP` 直接核销 `tx369` 为 `verified`（exit 0，`pending=[]`，`gold=28`，`sold_out=[1, 3]`）**；若重连后商店已收起至 `2-5 BOARD` 导致无法核销 `SHOP` 回执，请保留现场并上报；
  4. `recover` 退出 0 且 `pending=[]` 后，运行 `resume`（沿用 `M7A_ADVISOR_GOALS`），继续推进 `v4-live-02` 至 `3-7` 结算。

## R9n 5dbebabc 实机推进（tx349–358 全 verified，至 2-4），修复长链租约超时与 `precondition` 误记

- 日志包为 `R9n_5dbebabc_v4-live-02_2-3补给阶段CHOICE直接resume_tx349-358全verified推进2-4_turn171长链租约超时tx359误记precondition保留现场_20261226_0407.zip`，实测 `5dbebabc`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机进展**（已清理上一节点旧包 `R9m_*.zip`）：
  - 直接从 `2-3 补给阶段 CHOICE` 启动 `resume`，`tx349 pick 1` `verified` → 进入 `2-4`；
  - `2-4` `turn171` 连续完成 `tx350 s 2`、`tx351 b 2`、`tx352–358 xp 8 ×7`（**自 `1e4a3bae` 以来累计 29 条动作连续 `verified`，零感知锁，`pending=[]`**）。
  - 注：`5dbebabc` 的 `shop_open` 中途遇到补给 `CHOICE` 交还分支本轮因起点已在 `CHOICE` 未触发，留待后续自然遇到时实机确认。
- **新阻塞根因（`04-01-23` `turn171` 长链租约超时，`tx359` 派发前误记 `rejected/precondition`，无 pending）**：
  - `turn171` 为跨页 `SHOP` 长链（`s 2 + b 2 + 重扫棋盘 + xp 8` 共 10 次点击），执行完前 9 次 `verified` 后达到 `COMBINED_SHOP_PLAN_SECONDS = 360`；
  - 第 8 次 `xp`（`tx359`）派发前 `Lease.check()` 抛出 `AdvisorError("等待顾问或动作回执超时")`：
    1. `Executor._step()` 将派发前超时统一写成 `rejected / precondition`；
    2. `Executor.run()` 缺乏步骤间剩余租约检查，导致已完成多步进度仍因剩余不足直接退出整个 `resume`。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/__init__.py`、`session.py`：新增 `LeaseTimeout(AdvisorError)` 并为 `Lease` 增加 `remaining()` 方法（沿用 `session.monotonic` 保持与假时钟测试一致）；`Lease.check()` 超时抛出 `LeaseTimeout`。
  2. `tasks/weekly/currency_advisor/executor.py`、`controller.py`：
     - `Executor._step()` 对派发前 `LeaseTimeout` 准确记录 `reason="timeout"`（不再误记 `precondition`）；
     - `Executor.run()` 接收 `remaining=lease.remaining` 与 `step_reserve`（长预算 `timeout >= 180` 且 `wait.interval > 0` 时预留 `35s`，`swap` 预留 `50s`）：在**已至少完成 1 步且无 pending/interrupted_swap**的前提下，剩余租约不足或派发前遇到 `LeaseTimeout` 时优雅返回 `Result("replan", state, spent)`（触发 `lease_budget` / `lease_timeout`）；首步超时或派发后存在 `pending` 锁时仍严格向上抛出。
  3. `tasks/weekly/currency_advisor/match.py`：`BOARD_PLAN_SECONDS` 由 `240` 提至 `360`（保留 `COMBINED_SHOP_PLAN_SECONDS = 360` 契约），并在 `_play()` 中将有花费的 `replan` 同样重置 `previous = None` 防止误计停滞。
  4. `tests/test_tasks/test_advisor_edge.py`：新增 `test_lease_timeout_reason_and_graceful_mid_plan_replan`（覆盖 `LeaseTimeout` 归因、`lease_budget` 优雅 `replan`、派发前 `lease_timeout` 优雅 `replan` 及 `pending` 锁下严格抛出）。
- **离线验证**：
  - 全量 pytest：**`2160 passed in 46.59s`**（`0 failed`）。
- **执行 Agent 下一步操作指引（R9o）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `2-4 BOARD` 现场（若空闲超时断开，仅经「继续进度」重连回 `2-4`，**切勿手动购买、升级经验或移动角色**）；
  3. 当前无未决交易锁（`pending=[]`，`interrupted_swap=false`，`tx359` 在派发前已 `rejected`），**直接运行 `resume`**（沿用 `M7A_ADVISOR_GOALS`），继续推进 `v4-live-02` 至 `3-7` 结算；若再次遇到非预期阻塞请保留现场并打包上传 `R9o_*.zip`。

## R9m 1e4a3bae 实机验证（tx329 verified + tx330–348 连续 19 条 verified），修复 2-3「补给阶段」CHOICE 打断 `shop_open`

- 日志包为 `R9m_1e4a3bae_v4-live-02recovertx329verified清锁_resume推进1-9至2-3_tx330-348全verified_2-3补给阶段CHOICE阻断shopopen保留现场_20261226_0346.zip`，实测 `1e4a3bae`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理同锁旧包 `R9l_*.zip`）：
  - `1e4a3bae` P0 暖香槟边框单边容错实机通过：`recover` 直接核销 `tx329` 为 `verified` 并清锁（`F1 stars=3, gear=3`）；
  - `resume` 连续推进 **`tx330`–`tx348` 共 19 条全部 `verified`**（`1-9 → 2-3`，顾问 7 次请求 `valid_rate=1.0`，零感知锁，`pending=[]`）。
- **新阻塞根因（`03-44-28` `2-3` 节点入场「补给阶段」CHOICE 打断 `shop_open`，无 pending 交易）**：
  - 2-2 战斗结算返回 `2-3 BOARD` 后，`prepare_board(visit_shop=True)` 于 `03:44:25` 点击商店 `(1624, 982)`，约 1 秒后入场动画「补给阶段 / 粉丝礼物，正在送达！」切换为 `Page.CHOICE`（`choice='补给阶段'`, `stage='2-3'`, `supply_selection=(0, 1)`）；
  - `preparation.switch_panel()` 原先仅对点击前的「遭遇节点」放行交还主循环，遇到「补给阶段」直接抛 `AdvisorError("切换商店时已离开原备战页面（CHOICE），停止补点")`；
  - `edge_choices.read_choice()` 本身已能完整识别该 5 列补给界面（`('景元 / 轮滑鞋', '长夜月 / 光能电池', '火花 / 以太钻头', '刻律德菈 / 量产型装甲', '桂乃芬 / 和平手枪')`）。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_wars_ui.py`：`Frame.preparation_banner` 新增中屏入场横幅检测 `self.has("粉丝礼物", "补给阶段", area=(580, 220, 1385, 558), contains=True)`（`top=220` 严格避开 `Page.CHOICE` 标题 `y≈162`），避免在补给入场动画期间误点商店。
  2. `tasks/weekly/currency_advisor/preparation.py`：`switch_panel()` 在 `allow_encounter and shop` 下新增点击前/点击后同节点「补给阶段」交还分支，仅在 `supply_layout` 就绪且 `supply_selection() == (0, >=1)` 时交还 `MatchFlow` 进入 `choice_pick`；已选中（如 `(1, 1)`）、错节点或其他 `CHOICE` 仍严格抛 `AdvisorError`。
  3. `tests/test_tasks/test_advisor_integration.py`：新增 `test_board_shop_preflight_and_post_tap_supply_choice` 与 `test_supply_intro_banner_sets_preparation_banner_only_below_header`。
- **离线验证**：
  - 全量 pytest：**`2159 passed in 46.48s`**（`0 failed`）。
  - 实机原图 `error_2026-12-26_03-44-28_474650.png` 离线校验：`preparation_banner=False`，`adapter.read_visible()` 与 `preparation.switch_panel(..., shop=True, allow_encounter=True)` 均直接通过。
- **执行 Agent 下一步操作指引（R9n）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `2-3 补给阶段` `CHOICE` 现场（若空闲超时断开，仅经「继续进度」重连回 `2-3`，**切勿手动选择补给卡或关闭叠层**）；
  3. 当前无未决交易锁（`pending=[]`，`interrupted_swap=false`），**直接运行 `resume`**（沿用 `M7A_ADVISOR_GOALS`）：预期先完成 `2-3` 补给 `choice_pick`，随后正常开启 `2-3` 商店并继续推进 `v4-live-02` 至 `3-7` 结算；若再次遇到非预期阻塞请保留现场并打包上传 `R9n_*.zip`。

## R9l 7a0f85be 实机验证（tx327/tx328 verified）+ P0/P1 根因架构优化与 tx329 修复

- 日志包为 `R9l_7a0f85be_v4-live-02recovertx327verified清锁_resume推进tx328verified_craft冷笑话引擎tx329装备数3误读None保留锁_20261226_0252.zip`，实测 `7a0f85be`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理同锁旧包 `R9k_*.zip`）：
  - `7a0f85be` 居中青白 3★ 星核优先采纳生效：`recover` 直接核销 `tx327` 为 `verified` 并清锁；
  - `resume` 正常推进并核销 `tx328` 为 `verified`。
- **新阻塞根因（`02-48-27` `tx329` `craft ["光能电池", "幸运星", "F1"]` → `冷笑话引擎`）**：
  - 实机画面 `F1`（`托帕&账账 3★`）已穿戴 3 件装备（左 `反重力皮靴` 带 `"0"` 层数角标、中 `战场进化手册`、右 `冷笑话引擎`），背包已扣料；
  - `card_stars(F1)=3` 正常，但左侧 `反重力皮靴` 暖香槟边框左下 `"0"` 角标将左边覆盖率压至 `0.79`（其余三边 `[0.94, 1.0, 1.0]`），低于原四边均 `>= 0.85` 阈值，导致 `card_equipment(F1)` 返回 `None` 并保留锁。
- **本次一并落地的 P0 + P1 根因优化**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. **P0 — 暖香槟边框单边容错**（`tasks/weekly/currency_advisor/edge_perception.py`）：`_silver_equipment_boxes()` 中仅对 `warm` 轮廓放宽第 4 边覆盖率至 `edge_cov[0] >= 0.70 and edge_cov[1] >= 0.85`（其余三边仍须 `>= 0.85`）。全量扫描 12-25～12-26 全部 72 张截图 816 个占用卡位：仅修复 `02-48-27` `F1`（`None → 3`），**零 `None` 残留，零误报**。
  2. **P0 — 在线 `eq`/`craft` 只读详情面板回退**（`ports.py`、`edge_board.py`、`adapter.py`、`executor.py`）：新增 `ItemReceiptCheck` 协议与 `inspect_slot_equipment()` / `EdgeBackend.inspect_item_receipt()`。仅在在线执行（`recovery_stage is None`）且连续 3 帧确认同节点 `BOARD` 背包已按预期扣料、但被动 `gear` 仍不可读时，只读打开并关闭一次目标详情面板核对真实件数与名称；纯只读 `recover()` 严禁产生任何点击。
  3. **P1 — `eq`/`craft` 星级闪烁解耦与同回合移动跟踪**（`edge_items.py`、`edge_board.py`、`adapter.py`）：
     - `edge_items.receipt()` 在 `eq`/`craft` 的姓名、肖像哈希、背包扣料及 `gear` 增量均匹配时，忽略光环动画引起的瞬时 `stars` 抖动（工具操作及缺失/不匹配肖像仍严格拒绝）；
     - `Roster` 新增 `vacated` / `placed` / `moved_from` 跟踪并由 `EdgeBackend.commit_verified(mv)` 更新，在不改变 `entries` 键的前提下避免同回合连续同名卡移动冲突（兼容 `swap` 两步重读复核）。
  4. **P1 — 通用备席事件叠层 `mv` 回执整合**（`edge_board.py`、`adapter.py`、`executor.py`）：将 `DRAGON_BOND`、`SVAROG_MODIFICATION`、`RANGER`、`HACK` 重复的备席校验收拢至统一 `BENCH_OVERLAY_SPECS` / `BENCH_OVERLAY_PAGES` / `bench_overlay_move_issue()`，并一并覆盖 `DANCE`、`DRAGON_CLEANSE`、`HALO_MENTOR` 等遮挡前台的部署叠层。
  5. **回归测试**：新增 `test_equipment_count_warm_border_relaxes_single_edge_for_stack_badge`、`test_eq_and_craft_receipt_decouple_transient_stars_flicker_with_portrait`、`test_live_item_receipt_uses_detail_panel_fallback_once_and_never_in_recover`、`test_roster_note_move_preserves_entries_and_updates_move_sets`、`test_generic_bench_overlay_move_receipt_accepts_dance_and_rejects_tampered`。
- **离线验证**：
  - 全量 pytest：`2152 passed` + 修复导入后单项 `test_live_item_receipt_uses_detail_panel_fallback_once_and_never_in_recover` `1 passed`（共 **2153 passed, 0 failed**）。
  - 72 张实机截图 / 816 占用卡位回归：`02-48-27 F1 = (3, 3)`，`remaining_none = []`。
  - 实机原图 `error_2026-12-26_02-48-27_246877.png` + 真实 SQLite 临时副本（`/private/var/...`，未改动真实账本）离线 `recover()` 回放：返回 **`verified`**，`pending_after=None`，`tx329.status="verified"`，`F1=("托帕&账账", 3, 3)`。
- **执行 Agent 下一步操作指引（R9m）**：
  1. 拉取最新 `main`（**无需重载 Chrome 扩展**）；
  2. 确认 Edge 停在原 `1-9 BOARD` 存档（若空闲超时断开，仅经「继续进度」重连回 `1-9`，**切勿开新局或手动操作装备**）；
  3. 先运行 `recover`：**预期直接核销 `tx329` 为 `verified`（exit 0，`pending=[]`，`interrupted_swap=false`，`F1 stars=3, gear=3`）**；
  4. 随后直接运行 `resume`（沿用 `M7A_ADVISOR_GOALS`），继续推进 `v4-live-02` 至 `3-7` 结算；若再次遇到非预期阻塞请保留现场并打包上传 `R9m_*.zip`。

## R9k 443080f5 实机验证（F1 gear=2 修复生效），放开高光青白 3★ 星核在偏心 2★ 蓝星时的优先采纳

- 日志包为 `R9k_443080f5_v4-live-02重连1-9BOARD_recovertx327仍unknown_装备数已读2但新帧星数3误读2保留锁_20261226_0229.zip`，实测 `443080f5`（`v4-live-02/72b1b231f25e4d3ea8ae21cb8f80cbb5`）。
- **已实机验证项**（已清理同锁旧包 `R9j_*.zip`）：
  - `443080f5` 装备数修复在 `02-26-37` 新帧实机生效：`card_equipment(F1)=2`、`gear_now=2`。
- **新阻塞根因（`02-26-37` 新帧 `card_stars(F1)` 误读为 `2★`）**：
  - 严格蓝掩码 `(b > 228) & (g > 202) & (b - r > 35)` 在新帧仅漏掉左侧第 1 枚星核（`area=16 < 21`），剩下右侧 2 枚组成偏心 2 星排（`x=34.6, 54.2`, `mid=44.4`）；
  - 因原逻辑仅在 `blue_line is None or len(blue_line) == 1` 时才尝试高亮青白星核掩码 `(b > 228) & (g > 202) & (b - r > 20)`，导致被偏心 2 星拦截而未采纳居中的真实 3 星排（`x=19.0, 36.2, 54.0`, `mid=36.5`, `area=62/64/62`）。
- **修复内容**（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_wars_ui.py`：`Frame.card_stars()` 在 `gold_line is None` 时**始终**复核高亮青白星核掩码 `bright_line = valid_line((b > 228) & (g > 202) & (b - r > 20))`，若其星数更多且居中（`abs(mid - radius) <= 13`）即优先采纳；`soft_blue` 兜底仍严格限制在 `blue_line is None or len(blue_line) == 1`。全量扫描 12-25～12-26 的 71 张截图共 560 个含星卡位：仅修复 `02-26-37` `F1`（`2 → 3`），零误报。
  2. `tests/test_tasks/test_advisor_edge_perception.py`：新增 `test_card_stars_promotes_centered_three_bright_cyan_stars_over_offcenter_two`。
- **离线验证**：
  - 全量 pytest：`2148 passed in 47.20s`（`0 failed`）。
  - 实机原图（`01-38-15`、`01-40-07`、`02-14-44`、`02-26-37`）+ 真实 SQLite 临时副本离线回放（未改真实账本）：
    - 全部 4 帧 `F1` 均为 `stars=3, gear=2`；
    - 对 `02-26-37` 执行 `recover()` 直接返回 **`"verified"`**，`pending=None`、`tx327.status="verified"`、`after_F1=("托帕&账账", 3, 2)`、`interrupted_swap=None`。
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
