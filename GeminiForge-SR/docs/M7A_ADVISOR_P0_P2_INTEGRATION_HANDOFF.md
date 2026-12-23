# P0～P2 生产链路接入修正与验收交接

**2026-12-17 · 待开发 · 仅覆盖 P0、P1、P2.1。** 用户已明确暂不做对话轮换。P2.2 的备用标签页、自动新建对话、摘要迁移、按轮次切换均不开发、不验收。P3 和新增推理后端也不在范围内。原有超时、取消和拒收迟到回复的保护必须保留。

先读 [项目护栏](../../AGENTS.md)、[启动与监控手册](../../M7A_ADVISOR_RUNBOOK.md)、[原方案](M7A_ADVISOR_P0_P2.md)。本文针对原方案实施后发现的接入差距。源码中的行号是本次审查锚点，开发前按函数名复核。文中标为“建议新增”的字段、测试与接口尚未交付。

## 1. 下一位开发者从这里开始

**先做一条贯穿真实入口的部署回放。** 从 M7A 的 `_next_deployment` 发起，经过真实 thin、hooks、候选生成、摘要、协议、校验和执行回执。只替换游戏输入、画面来源与外部通信。证明合法建议落位、非法建议被拒、重复计划受抑制。随后再把同一机制扩展到买卖、经验、装备和弹窗。

- 当前运行实例保持原状。不要对实局执行重载、重新 arm、更新运行目录、写入配置、重启进程或试探性点击。若线上仍在读本地脚本，用隔离副本开发和回放。
- 保留 M7A 为唯一执行方，网页只选动作。复用已有模块，不重建第二份账本、第二个决策循环或另一套 CDP 输入。
- 区分“模块存在”“生产调用点可达”“本次开关生效”“执行结果已验证”。后两项要有运行时证据。测试里直接实例化组件、仅设置环境变量、顾问返回 JSON 都不能独立证明接入完成。
- 版本基线为 M7A HEAD `c0e3d55`，只改 `tasks/weekly/currency_wars.py`，当前 diff 为 +121/−19，合计 140 行，已与 [补丁](../patches/m7a_hooks.patch) 比对一致。按增删合计 ≤150 行控制，只有 10 行净余量。优先外移现有适配代码、合并入口；不要删安全检查、压行或放宽测试阈值。若无法满足，提交差异清单供用户决定。

## 2. 现场证据与缺口清单

### 2.1 固定基线，避免混用后续对局

美东时间 2026-12-17 21:36:03，run_id 为 `75c4d6c9`。统计来源为 `~/Library/Application Support/GeminiForge-SR/logs/advisor_stats.json`，执行日志为 `/tmp/m7a_run_2113.log`。前者会被覆盖，后者为临时文件。以下为截至该时点的摘录，不能当成全局结算。

| 指标 | 本次观察 | 对验收的含义 |
|---|---|---|
| 实局 | 1-7 挑战成功、100 血、4 连胜，随后进入 1-8 | 链路可推进，未据此判定通关或策略优劣 |
| 请求 | 51 次接收，0 回退，19 次主动空动作 | 接收统计含空动作，不代表做了 51 次操作 |
| 场景 | 阵容 40 次、商店 7 次、选项 3 次、开局 1 次 | 阵容占 78.4%，优先处理其触发与缓存 |
| 耗时 | 累计约 482.9 秒，平均 9.47 秒，统计时长 1,322 秒 | 累计耗时约占 36.5%，不要直接当作主线程阻塞占比 |
| 视觉 | vision_counts.ok=51，无 skipped | 本局所有请求均记录视觉成功，不能证明自适应生效 |
| 动作 | rejected=3，均为 illegal_move，其余动作、缓存计数为 0 | 同期日志已见 10 次购买、5 条移动和 2 条出售成功记录，无法用现有事件逐笔关联 |
| 异常 | 6 条顾问布置、3 条移动暂缓、7 条配方未稳定、3 条腾位未确认 | 日志可能复用同一计划；不能据此计算独立模型错误率 |
| 标识 | match_id 为空，拒绝事件的 req_id、observation_id、plan_id、action_id 均为空 | 不能追溯哪个请求、哪份计划、来自顾问还是原生分支 |

可用于回放设计的时间片：

- 21:25:14～21:25:16，布置 1 步后真珠移动到后台第 2 格。用于成功路径。
- 21:28:16～21:28:19，连续两次布置均被前置检查拦截。验证失败抑制时要先比较两次状态与动作，不能凭相邻日志认定相同。
- 21:26:14、21:29:09、21:33:29，腾位停在角色详情，均显示“已尝试 0 次”。不得直接记成已发出售或已扣款。
- 1-6、1-7 均出现那刻夏、真珠、娜塔莎配方未稳定。跨节点不必然是同一配方，需要材料与版本证据。

### 2.2 本局配置与代码可达性

已核实进程启用 `M7A_GEMINI_ADVISOR=1`、`M7A_VISION_OCR=1`、`M7A_VISION_MODEL=group/ocr-free`，配置策略为 `s2_anaxa_high`。检查时桥、content.js、background.js、advice.js 和 advisor.txt 部署副本与源码一致。磁盘一致不能证明已打开的网页加载了对应协议。

| 编号 | 实际状态 | 需要修正 |
|---|---|---|
| P0-A | 统计 schema_version=2，移动拒绝分类有记录 | 统计格式版本和决策协议版本是两个概念。补齐对局身份、账本、真实输入与后验事件 |
| P0-B | 棋盘已补部分字段，生产 `advise()` 仍调用 build，客户端仍调用 validate | 贯通候选生成、build_v2、网页解析、validate_v2 和本地执行映射 |
| P0-C | 有非法动作拦截，未见完整的同状态失败抑制链 | 降低重复拒绝，严防未决动作经原生路径重放 |
| P1-A | CACHE_POLICY 未设，默认 legacy。生产 hooks 仍以旧 memo 为主 | 让 ScopedCache 真正参与查找、消费、失效、回执 |
| P1-B | VISION_POLICY 未设，默认 existing。adaptive 分支已在入口存在 | 核对输入字段、启用实验、证明跳过与必要识图都可发生 |
| P1-C | EQUIP_POLICY 未设，默认 priority。装备入口仍走过滤和排序 | 精确物品绑定、配方冷却、售卖面板校验、腾位对账接入执行器 |
| P2-A | POLICY 未设，默认 compatible。部分分支能识别 independent | 让整局策略对象持续存在，default 与预设路径都走有效决策，不再强制与 LINEUPS 求交 |

四个策略变量的完整前缀均为 `M7A_ADVISOR_`。本次未发现 `M7A_ADVISOR_PROTOCOL` 被生产入口读取，应作为新增配置接线，不可写成现已生效的启动参数。没有把对话轮换列为缺陷。

## 3. P0 修正

### P0-A · 一个对局共享一份运行上下文和动作账本

**现状**：[thin.begin_match](../../m7a_advisor/thin.py#L239) 创建局部 AdvisorPolicy；[M7A 初始化](../../March7thAssistant/tasks/weekly/currency_wars.py#L7257) 未传有效 match_id；[record_move_rejection](../../m7a_advisor/thin.py#L185) 单独记 rejected。现有 [ReceiptLedger](../../m7a_advisor/receipts.py#L39) 已有状态方法，应直接复用。

**接入步骤**

1. 在顾问包内新增或复用一个按执行实例持有的 MatchContext，包含 run_id、match_id、配置快照、policy、ledger、cache、配方跟踪器和待确认交易。thin 只负责建立、取得、结束上下文。一个进程连续跑多局时不能跨局复用。
2. 在已确认新局时创建 match_id，尽早调用 `stats.set_match`。切换模式、重读棋盘、重新调用 `_set_strategy_for_mode` 不能误当新局。接管时以已验证存档关联本地记录；无法确认身份时隔离旧账，禁止凭节点号猜测。run_id 在进程重启后变化，match_id 可在确认同局后续用。
3. 入口生成 req_id、observation_id；有效回答生成 plan_id。候选动作具有 action_id，每次实际尝试独立 attempt_id。缓存命中复用原计划及来源，重新记录使用时的观测版本。原生动作需要 origin=native 和本地关联 ID，不伪造 Gemini 请求。空动作只记决策，不增加输入计数。
4. 在 [M7A 执行文件](../../March7thAssistant/tasks/weekly/currency_wars.py) 找到真正发送事件、核对画面与中止的边界。将 begin、mark_prechecked、mark_rejected、mark_attempted、mark_verified、mark_no_effect、mark_unknown 分别绑定对应状态。不得在 `thin.adv_shop_purchase` 返回 Offer 或 `adv_deployment` 返回 Move 时直接记成功。
5. 将 observation_id、attempt_id、scope_hash 贯通 receipts → [stats](../../m7a_advisor/stats.py) → [report_advisor.sh](../report_advisor.sh)。补齐 no_effect 的事件输出；避免旧拒绝入口和新账本重复计数。完成动作、节点结束、异常退出和整局结束时也要 flush，避免最后一次请求之后的动作丢失。
6. 统计可以降级，交易安全不得依赖统计写盘。对买卖、刷新、经验、合成等不可安全重放的操作，发送前原子保存最小本地待核对记录。崩溃后读到待核对记录先观察，不自动重发。现有内存账本不提供跨进程持久性，需另补最小恢复机制。日志不写账号、截图、提示全文或凭据。

| 执行点 | 输入前核验 | verified 所需证据 |
|---|---|---|
| 移动 / 换位 | 同节点、人口、源身份、目标空闲、can_move | 源与目的实际身份、预期人口或中转状态一致 |
| 买牌 / 刷店 | 商店代次、实际列号、角色、价格、预算 | 到账或合星及交易证据；刷新核对货架变化与免费次数或扣费 |
| 买经验 | 单价、余额、等级、单次意图预算 | 经验或等级变化及实际扣费；部分到账单独记，禁止重复整批 |
| 穿戴 / 合成 | 物品实例、目标、材料、确认框 | 材料消耗、成品或目标装备变化相互吻合，不能只比件数 |
| 出售 / 腾位 | 详情身份、保护条件、售价、真实按钮 | 角色消失、到账或溢出回填可对账；详情打开不等于出售 |
| 多选一 | 弹窗实例、候选、代价 | 已选效果、奖励到账或明确的下一状态；高亮不等于确认 |

**验收**：每类动作至少提供成功、前置拒绝、发送后超时三组回放。所有已发输入可追溯至唯一尝试；确认前被拒的输入数为零。无证据保持 unknown，后续对账可转为 verified 或 no_effect。重复回执不重复累计。模拟最后一笔交易后不再调用顾问，重读统计仍能看到它。

### P0-B · V2 协议要贯通到执行端

**现状**：[context_builder.build_v2](../../m7a_advisor/context_builder.py#L329)、[候选生成](../../m7a_advisor/candidates.py)、[schemas.validate_v2](../../m7a_advisor/schemas.py#L264)、[JS 快检](../extension/advice.js#L38) 已有实现。当前 [advise](../../m7a_advisor/__init__.py#L108) 仍走 build，[client](../../m7a_advisor/client.py#L200) 走 schemas.validate。统计文件版本 2 不能作为 V2 链路验收证据。

1. **配置**：建议新增 `M7A_ADVISOR_PROTOCOL=v1|v2`，默认 v1。顾问 arm 时确认扩展支持的协议、提示版本和场景。启动时打印 requested、effective、降级原因及代码版本。未协商成功前不能用 v2 请求配 v1 解析；已发请求失败不能再发第二份同意图请求。
2. **生成**：[hooks](../../m7a_advisor/hooks.py) 获取同帧状态，按 deploy、shop、choice 调用对应 build_*_candidates。部署显式传入真实 `strategy.can_move`，不得因回调可选而漏检。装备与溢出接 P1-C。开局的羁绊偏好与动作 ID 不同，给出独立合法方向集合或明确报告该场景仍为 v1。
3. **快照**：使用 [snapshot.py](../../m7a_advisor/snapshot.py) 的真实格位、空格、禁用、未知和背包版本。候选清单及其集合摘要留在本地。调用 build_v2 并处理返回的 `(text, omitted_fields)`。候选被裁掉或关键身份不完整时，按意图缩小集合重新构建或安全降级。禁止仍允许模型选择未显示的编号。
4. **传输**：将 version、tag、intent、scene、req_id、候选集合关联信息从 client 经 [bridge](../bridge.py)、[background](../extension/background.js) 传至 [content](../extension/content.js)。按版本选择解析器和 [提示](../extension/advisor.txt)，保留截止时间、取消、迟到回复隔离和单在途限制。网页只看必要摘要，不发送内部对象或控制权限。
5. **校验**：JS 只筛选结构；Python 用本地保留的 tag、scene、intent 和有效 ID 集执行 validate_v2。ID 必须来自原请求，回包不能自带新的合法集合。旧 v1 在已有映射支持的场景用 map_v1_to_candidates 检查唯一性。错误版本、未知 ID、重复选择、互斥动作或部分非法组合不能被清洗为主动弃权。
6. **执行**：本地还原真实 Slot、Offer、弹窗选项与物品。重读相关状态后才发第一步，多步按更新后棋盘逐步验证。合法空动作保持原语义，强制推进场景仅允许已授权的安全回退。

建议的最小回包示例（构造数据，M1 只在对应请求内有效）：

```json
{"v":2,"tag":"q7","decision":"roster_adjust","intent":"deploy","pick":["M1"],"reason":"补空前台"}
```

**验收**：同一组合法、空选、版本错配、标签错配、过期、越界和裁剪样本跑通 JS 与 Python。以替身网页捕获真实出站请求，证明含候选与编号，随后经 client 回到真实本地校验。伪造候选或改变棋盘后游戏输入为零。不得只单测 validate_v2 再宣布上线。

### P0-C · 拒绝、未知和回退不能相互绕过

- 在 `_next_deployment`、部署恢复、缓存命中和原生兜底前检查同一账本。用 match_id、scope_hash 和动作语义键查 is_suppressed；动作语义包含源身份、目标、动作类型，不能只依赖新生成的 M1 或 req_id。
- 规则拒绝后，依赖状态未变则跳过该动作。识别不稳可重新观察。已发送且证据不足时用 has_unknown / pending_unknowns 阻断冲突动作，状态版本变化也不能自动解除未决交易。先对账再放行。
- 保留已有视觉遮罩和总时限实现，新增回归覆盖脱敏失败、视觉耗尽预算、桥超时、迟到消息和断连恢复。不要重新拉长各段独立等待。

**验收**：同状态连续返回相同非法移动，只产生一次原始前置拒绝与后续抑制记录，不重复派发。状态真实改变后重新生成候选。模拟成交后超时、进程重启、原生接手，未确认前同一交易不能再次发出。

## 4. P1 修正

### P1-A · 让 ScopedCache 替代实际命中的旧 memo

[cache.py](../../m7a_advisor/cache.py#L648) 已提供 ScopedCache。当前 [choose_purchase](../../m7a_advisor/hooks.py#L275)、[choose_roster](../../m7a_advisor/hooks.py#L459) 仍依赖旧缓存，[thin.py](../../m7a_advisor/thin.py#L150) 的部署、卖卡、配装入口传入背包的方式也不同。

| 接入位置 | 修正 | 失效和验证 |
|---|---|---|
| 部署 | 使用 deploy_fingerprint，包含可上场候选、人口、光环、受保护身份、锁格和相关目标 | 无关动画不重问；空位、关键升星、同名替换资格改变后重验 |
| 装备 | 使用 equip_fingerprint，同源 inventory 快照；unknown 与确认空背包分开 | 重排可复用战术偏好，执行前重新绑定实例和准确位置 |
| 腾位 | 使用 overflow_fingerprint，加入待领奖励、真实缺口及保护集合 | 无缺口且没有经济调整授权时不主动询问卖卡 |
| 商店 | 使用 shop_fingerprint，区分货架代次、已消费列和实际支付预算 | 买掉一列后不能错位。刷新成功新建货架代次，旧列消费标记不能污染新货架 |
| 选择 | 使用 choice_fingerprint，绑定弹窗实例、候选和价格 | 外观相同的新弹窗不能复用已经消费的确认动作 |

建议由共享上下文提供一个查询入口。scoped 开启后不允许旧 memo 在上游提前返回。依次查未决交易、失败抑制、当前合法候选、ScopedCache.lookup 和在途请求。有效空动作可缓存，传输失败只做有界退避。节点变化调用 on_node_change，保留本局目标和交易状态。缓存命中计数不增加网页请求次数。命中旧计划时复验并重新绑定当前候选。

**验收**：用同一棋盘连续触发部署、装备、卖卡，逐项断言需要的决策次数；同一意图连续两次只发一个请求，第二次命中计数加一。验证不相关金币波动、购买后合星、背包未知、物品重排、刷新同列新卡、同节点重新进入。需求改变时不得复用旧动作。对照 legacy 与 scoped，报告请求数、命中数、失效原因和关键动作差异。

### P1-B · 验证 adaptive 识图真正按缺口触发

[入口](../../m7a_advisor/__init__.py#L79) 已调用 [vision_ocr.assess_vision_need](../../m7a_advisor/vision_ocr.py)。本局是 existing，不能仅凭 51 次 ok 判断 adaptive 失效。先核实该分支收到的字段是否与实际快照一致，再用隔离配置启用。

- 读取 required_fields、missing_fields 和触发原因，区分字段齐全、视觉禁用、已有缓存、超时预算不足和后端错误。当前入口丢弃判定函数第二个返回值，建议保留脱敏原因码。
- 完整商店报价、清晰合法部署优先直接决策；模糊投资标题、缺失装备身份、关键羁绊读数冲突时按需识图。视觉结果仅为补充，无法核验交易对象时不执行。
- v1 与 v2 均复用同一缺口判断、脱敏和 deadline。纯文本模式即使视觉失败也不能把原图转发给网页；检查显式传图与禁用配置冲突。
- 先对比固定样本，再讨论区域裁剪和预取。不要为追求 skipped 比例跳过必要识别。

**验收**：完整样本的视觉请求为 0，缺关键字段且预算充足的样本发 1 次，预算不足的样本立即降级，脱敏失败两条图片外发路径均为 0。实局报告按场景列出总数、可跳过样本、实际跳过原因、p50/p95 和字段误填率。全局 skipped=0 时需有逐场景原因才可解释，不强制制造跳过。

### P1-C · exact 装备和腾位交易接管

**装备**：当前 [thin.adv_equipment_order](../../m7a_advisor/thin.py#L175) 主要负责排序。复用 [equip_overflow.py](../../m7a_advisor/equip_overflow.py) 的 build_equipment_instances、build_equip_candidates、RecipeStabilityTracker、filter_equipment_strict。

1. 从真实 inventory_equipment 的位置和名称生成实例，保留未知与同名项。绑定 inventory_rev、物品、角色、动作类型、材料及预期成品。exact 模式须把选择传递到 `_equip_team`、`_equip_once`、`_equip_on_page` 和 `_verify_equipment_on_board`，覆盖 A820 旁路。排序命中只记 preference_only。
2. 区分无过滤要求与过滤后为空。空集合停止本次操作，禁止还原原始列表或向待售角色穿戴。换位、合成、领取或重排后重读实际物品。
3. 使用稳定的 board_rev、recipe_key 跨多次检查共享跟踪器。建议同配方最多额外观察两次，超过后仅冷却该配方。真正发出输入后 record_sent，先查材料、确认框、物品和目标状态。未知状态不能靠超时解锁重试。

**腾位**：将 OverflowAdvisor 接入 `_free_reward_slot`、`_recover_overflow_board` 与 [实际出售](../../March7thAssistant/tasks/weekly/currency_wars.py#L3792)。先 compute_deficit，再 rank_actions / next_action。能安全上阵或合星先处理；升级要有预算。需要售卖时对 may_attempt_sale、verify_sale_panel、reconcile_sale 分别打点。每次处理一个对象后重新计算缺口。禁止仅凭槽位或姓名售卖，保护条件不因顾问优先而失效。

**验收**：以下回放逐条保留动作记录。

- 指定 i3→f2，i1 也能装备时，实际拖动只能是已核对的 i3；物品重排或角色已换时不得使用旧坐标。
- 候选全被排除时零穿戴；配方持续不稳时其他合法动作继续；确认框迟到时零重复拖拽。
- 详情不匹配、辨识不到售价、同名不同星、保护单位均零出售。仅打开详情时 `sell.input_sent=false`。已出售但自动补位时按身份和交易证据核对，不要求空格数必然增长。
- 已满足缺口后停止卖卡。断线和重连后，不允许原生兜底再卖同一张。

## 5. P2.1 修正 · 整局持有 AdvisorPolicy

[policy.py](../../m7a_advisor/policy.py#L284) 已有 begin_match、update_preferences、propose、validate、record、recover、end_match。当前 [thin.begin_match](../../m7a_advisor/thin.py#L239) 创建局部实例，调用结束后未见后续入口持有该实例。M7A [模式初始化](../../March7thAssistant/tasks/weekly/currency_wars.py#L7257) 仍通过 `choose_lineup(strategy.LINEUPS)` 选方向。只改变 default 的一个分支不足以证明独立策略已接管。

1. P0-A 创建的 MatchContext 持有同一个 policy、ledger、cache。薄接口转交当前对象，启动失败显式记录降级原因。相同局面重复初始化不能清空偏好、预算或 unknown。
2. **compatible** 保持现有行为。**shadow** 使用已采集的同帧状态与回答离线比较，不能额外输入或向网页多发请求。**independent** 使用已验证目标与合法方向，不要求命中预设阵容。对本地有效但不在 LINEUPS 的偏好保留原目标。
3. 审计 default_strategy、lineup、is_core、equipment_focus、_prepare_default_team、_equipment_waiting、_shop_needs_visit 和 A820 分支。将界面布局、安全保护和战术偏好分开。只有战术偏好交给顾问，不能全局禁用核心保护或伪造阵容。
4. 每一类动作走 propose → validate → M7A 复验及执行 → record。顾问不可用且没有未决交易时，recover 根据最新棋盘调用原生策略。主动空动作不等于故障；旧请求过期不能触发重复购买。
5. 确认整局结束后调用 end_match 并归档计数。暂时断线不能当成整局结束。下一局须新建上下文，禁止上局抑制记录、预算和首选角色串入。

**验收矩阵**：关闭、compatible、shadow、independent × default、s2_anaxa_high、适用的 A820 × 新开、接管、断线恢复。使用同一组状态做参数化回放，不适用组合写明原因。必须证明同局实例一致、跨局隔离、非预设目标可生效、主动空动作受尊重、关闭时保持原生、故障回退没有二次输入。全程只需一个已授权会话。

## 6. 交付顺序与验收门槛

| PR | 最小交付 | 合并时需要看到的证据 |
|---|---|---|
| 1 | 对局身份、账本、有效配置报告、部署事件 | 成功、拒绝、超时各一条完整事件链，关闭开关时原生等价 |
| 2 | V2 部署垂直链路、失败抑制 | 真实入口发出候选 ID，错误目标零输入，同状态重复计划受抑制 |
| 3 | 商店、经验、弹窗协议和回执 | 已消费列、部分扣费、重复确认和恢复回放通过 |
| 4 | ScopedCache 与 adaptive 分别接入 | 两个开关分别做 A/B，报告调用次数和命中、跳过的具体原因 |
| 5 | exact 配装、配方冷却、腾位对账 | 核对实际输入目标，身份不明、未知交易、空集合零误操作 |
| 6 | 独立策略与整局生命周期 | 非预设目标和模式矩阵通过，补丁同步，旧配置可回退 |

### 6.1 建议的测试组织

在 [现有顾问测试](../../m7a_advisor/tests/) 补生产入口集成测试，建议命名 `test_runtime_integration.py`。保留现有组件测试。至少一组用真实 M7A 方法和受控画面对象推进，避免把 thin、hooks、build_v2 或 ledger 本身替换成恒成功 mock。以 spy 断言调用顺序、关键参数和次数。用同一套协议样本覆盖 [扩展测试](../tests/) 与 Python。测试使用独立临时目录、模拟网页和假 socket，禁止连接实局端口、写线上日志或调用真实模型。

```sh
# 在星铁项目根目录执行，先确保测试使用隔离资源
set -eu
export SR_PY=/Volumes/MX5002T/data/venvs/sr-venv/bin/python
export PYTHONDONTWRITEBYTECODE=1
"$SR_PY" -m unittest discover -q
"$SR_PY" -m unittest discover -s m7a_advisor/tests -q
(
  cd GeminiForge-SR
  "$SR_PY" -m unittest discover -s tests -q
  node tests/advice_test.js
  node tests/advisor_wiring_test.js
  for file in extension/*.js; do node --check "$file"; done
)
git -C March7thAssistant diff --numstat -- tasks/weekly/currency_wars.py
git -C March7thAssistant diff -- tasks/weekly/currency_wars.py | cmp - GeminiForge-SR/patches/m7a_hooks.patch
git -C March7thAssistant apply --check --reverse ../GeminiForge-SR/patches/m7a_hooks.patch
```

### 6.2 实局验收与回滚

以下为下一次获得授权后的验收顺序。当前对局不变，配置按进程注入，不改全局默认。每一步记录请求值、实际值、版本与降级原因。启动后预期分支未进入，结论写“未覆盖”；缺少运行时证据不能标记通过。

| 次序 | 仅新增的变量或模式 | 必须提供的证据 |
|---|---|---|
| 基线 | 保持 compatible、existing、legacy、priority | stats 关联完整，M7A 成功日志与 verified 对账，未发输入和拒绝不混计 |
| 视觉 | M7A_ADVISOR_VISION_POLICY=adaptive | 已评估的关键字段、必要识图与可跳过样本、视觉耗时 |
| 候选 | M7A_ADVISOR_PROTOCOL=v2（新增接线后） | 握手成功、分场景有效协议、实际候选数、合法选择与拒绝记录 |
| 缓存 | M7A_ADVISOR_CACHE_POLICY=scoped | 实际 lookup 命中、失效与网页请求计数，未知交易未缓存成成功 |
| 配装 | M7A_ADVISOR_EQUIP_POLICY=exact | 选中与实际使用的物品、目标、材料及结果一致 |
| 策略 | M7A_ADVISOR_POLICY=shadow，再 independent | 当前策略实例贯穿全局，非预设目标落地，回退行为可解释 |

**硬门槛**：回归集中未经授权输入、错误候选落地、同一未决交易重复派发、身份错误售卖、未遮罩图片外发均为零。所有已发动作具有可关联的唯一尝试和终态或明确 unknown。未采集与零发生分开。性能按同场景和同局面集比较，报告实际阻塞占比、阵容请求/节点、视觉触发率、合法动作比例和已发动作验证率。胜负与顾问响应时间不能替代上述证据。

**停止条件**：发现身份错配、预算失控、重复扣费、失效会话回包被采纳或隐私失守时，暂停相关输入或外发，保留脱敏回执，先核对游戏结果。仅在安全点按依赖逆序退回 compatible、priority、legacy、v1、existing。必要时下次启动关闭总开关，不撤除脱敏和交易保护，不凭异常重开对局。

### 6.3 交给下一位 agent 的任务简报

> 先阅读项目护栏和本交接文档，核对最新源码、进程配置与已有测试。优先打通 PR 1～2 的部署链路，再依次完成商店、缓存、视觉、装备、腾位和独立策略。复用现有模块，保留原生回退。只在隔离环境回放，不动正在进行的游戏。不要做对话轮换或 P3。交付时逐项列出修改文件、实际调用证据、回归结果、补丁行数、未覆盖实局场景和回滚方法；不要把测试覆盖写成实战成功。

