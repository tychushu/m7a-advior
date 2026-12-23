# 3-1 角色详情停机与 P0～P2.1 运行验收交接

**2026-12-17 美东时间 · 现场复核与修复任务，尚未实施。** 本文是[上一轮接入交接](M7A_ADVISOR_P0_P2_INTEGRATION_HANDOFF.md)之后的增量检查。先读[项目护栏](../../AGENTS.md)、[接手指南](../../agent_workflow.md)和 [M7A 运行手册](../../M7A_ADVISOR_RUNBOOK.md)。功能设计详见[原方案](M7A_ADVISOR_P0_P2.md)。本轮不做对话轮换、备用标签页、跨对话摘要或 P3。

## 1. 交接结论

**先消除云游戏工具栏与 M7A 输入的冲突，再验收新版顾问链路。** 本次程序停止时仍在 3-1 备战。2-7 已胜，未见整局战败或结算证据。请先核对最新画面与进程，不能把历史截图当成当前存档，也不能因程序报错重开一局。

| 优先级 | 工作包 | 完成标志 |
|---|---|---|
| P0-1 | [悬浮层与详情恢复](#toolbar) | 原始故障样本能识别；展开、停靠、关闭三条路径无误点；可恢复时返回稳定棋盘 |
| P0-2 | [动作账本与出战状态](#ledger) | 从真实输入到终态可查，最后一笔成交不依赖下一次顾问请求才能落盘 |
| P0-3 | [V2 候选链路](#protocol) | 配置值、实际出站版本、回包验证和候选执行四处一致；降级可见 |
| P1 | [识图、缓存、配装、腾位](#p1) | 有实际命中、跳过、物品绑定和交易对账证据；同一无效计划受抑制 |
| P2.1 | [独立策略](#p2) | 同局策略实例贯穿决策与恢复，不依赖预设交集才能执行 |
| 发布 | [回归与灰度](#release) | 安全回放通过、版本可追溯、按场景实测、可单项回退 |

## 2. 本次证据包

### 2.1 复核入口

- [M7A 单次运行日志](../../March7thAssistant/userdata/logs/runs/20261217-222154-4b85.log) 与 [运行记录](../../March7thAssistant/userdata/logs/runs/20261217-222154-4b85.json)。对应控制台副本为 `/tmp/m7a_takeover_2221.log`。不要把 22:17 那次人工停止后的 EOFError 混进本次故障。
- [M7A 自动保存的错误截图](../../March7thAssistant/userdata/logs/screenshots/error_2026-12-17_22-32-09_347905.png)，原图 1920×1080，包含本机账号标识。仅限本地回放，禁止上传原图或将未脱敏原图加入公共测试夹具。
- 统计文件位于 `~/Library/Application Support/GeminiForge-SR/logs/advisor_stats.json`，可能已被后续任务覆盖。以下冻结本次读数，核对 run_id 后再比较。桥接日志位于同级 logs 目录的上一级 `bridge.log`。
- 审查时 M7A HEAD 为 `c0e3d55`，工作树中 [currency_wars.py](../../March7thAssistant/tasks/weekly/currency_wars.py) 改动 +121/−19，与[补丁](../patches/m7a_hooks.patch)一致。bridge.py、content.js、background.js、advice.js、advisor.txt 的部署副本与源码相同。磁盘一致不能证明特定功能分支已执行。

### 2.2 时间线与证据边界

| 时间 | 证据 | 应如何解释 |
|---|---|---|
| 22:21:58 | 从商店接管 2-7 | 延续已有对局，不能按新局重置所有未决操作 |
| 22:24:36、22:25:24 | 经验 19/60→35/60→47/60，金币 60→44→32 | 有部分到账。不能以 F 键次数计算实际购买量 |
| 22:25:21、22:25:49 | 大丽花、姬子·启行腾位未确认，角色详情，尝试 0 次 | 尚无已发出售的证据 |
| 22:26:48～22:27:51 | 6 次“装备配方未稳定”，花火连续 3 次 | 需区分定位失败、角色不符、按钮不可用与真正的配方图变化。仅凭角色名不能证明是同一配方 |
| 22:28:55 | 两次出战尝试后未确认离开备战 | 属于结果未知，不能默认尚未出战 |
| 22:29:16～22:29:37 | 只读画面显示首领进度 42%→51%→57%；22:29:23 仍出现装备核对警告 | 战斗实际已开始，需排查旧帧、识别或恢复分支滞后。不能据此断言误点已发生 |
| 22:30:06、22:30:14 | 进入 3-1，键山移动到后台第 3 格 | 之前结算画面为 2-7 挑战成功、100 血、10 连胜。3-1 画面显示 Lv.9、10/10 |
| 22:30:51、22:30:56 | 顾问选择第 1 栏丹恒·饮月，M7A 确认已购买，金币 59→54 | 购买已到账。复现和恢复均不得再次购买 |
| 22:31:20、22:31:41 | 未退出角色详情，随后报告未知页面 | 现场可见右侧角色详情与左上工具栏同时存在 |
| 22:32:00、22:32:09 | 原生恢复尝试 ESC，未确认变化，运行结束并保存现场 | 本次耗时 613 秒。错误是主控持续无法识别页面，不是已证实的浏览器崩溃或模型中断 |

### 2.3 冻结统计与配置

```json
{
  "run_id":"b01d57b4","match_id":"m_c2976db3","schema_version":2,
  "effective_config":{"protocol":"v1","policy":"compatible","vision_policy":"existing","cache_policy":"legacy","equip_policy":"priority"},
  "attempts":6,"accepted":6,"fallbacks":0,"declined":0,
  "vision_counts":{"ok":6},"events_count":0,"write_failures":0,
  "actions":{"planned":0,"attempted":0,"verified":0,"rejected":0,"no_effect":0,"unknown":0,"cache_hits":0,"native_actions":0}
}
```

本次 5 次 roster_adjust 平均 13.235 秒，1 次 shop_decision 为 7.368 秒。最后统计更新在 22:30:51，早于成交约 5 秒，统计时长 534 秒也短于运行时长。接收率 100% 只证明这 6 次请求拿到可接收答复。不能由落盘全零确定内存中从未记过 planned，应分别排查没有调用、调用异常、缺少 flush、关联错局四类问题。

总开关与视觉已启用，视觉模型为 `group/ocr-free`。进程未显式设置协议、策略、缓存、视觉策略和装备策略五个增强开关。此局是新版兼容配置样本，不能据此判定增强模式的效果。已确认的新进展包括非空 match_id、共享 MatchContext、配置报告、部署预检及部分 scoped / v2 / exact 分支。保留这些成果，先补生产链路和证据。

<a id="toolbar"></a>
## 3. P0-1 · 消除悬浮工具栏冲突

### 3.1 已证实与待验证

**已证实**：错误截图左上白色工具栏覆盖节点和“备战阶段”文字，右侧仍可见丹恒·饮月、前台标签、详情、出售和装备区域。[BOARD_STAGE](../../March7thAssistant/tasks/weekly/currency_wars_ui.py#L46) 为 (226,25,558,122)。[页面分类](../../March7thAssistant/tasks/weekly/currency_wars_ui.py#L848) 在识别普通详情、伙伴详情等之前要求 stage 和备战标题可读。标题被遮挡时，详情特征即使存在也可能进不了该分支。

**待验证**：固定 (12,12) 与云游戏左上入口空间重合，可能由点击、鼠标移入、停靠、焦点恢复或已有悬浮层触发。本次未记录触发前后最后一个指针事件，不能直接将某次点击认定为唯一原因。此前 2-7 的卖卡与装备问题须另做对照。

### 3.2 输入点清单

以下坐标均为 M7A 的 1920×1080 逻辑空间，不与独立星铁工具 1280×720 坐标混用。

| 位置 | 现状 | 修正要求 |
|---|---|---|
| [POINTER_REST](../../March7thAssistant/tasks/weekly/currency_wars.py#L84)、[_drag 与 _park_pointer](../../March7thAssistant/tasks/weekly/currency_wars.py#L559) | 拖完和节点初始把光标移到左上角 | 将停靠点与点击点分开；避开悬浮入口和卡片，找不到安全点则不主动停靠 |
| [_close_detail](../../March7thAssistant/tasks/weekly/currency_wars.py#L1672) | 详情和伙伴详情固定点击 (12,12) | 按详情类型选择已核实的关闭控件或安全背景；不得点出售、换装或卡片 |
| [_close_equipment](../../March7thAssistant/tasks/weekly/currency_wars.py#L3423) | 同一固定坐标 | 分别验证返回详情、备战或其他已知层级，禁止一次点击后直接假定已回棋盘 |
| [_rail_shop.close_target](../../March7thAssistant/tasks/weekly/currency_wars.py#L2187) | 目录出现后至多两次左上点击 | 保留目录前置检查，仅替换不安全目标；未完成免费启动时不可提前关闭 |
| [BLACK_MARKET 分支](../../March7thAssistant/tasks/weekly/currency_wars.py#L7068) | 用固定左上点击关闭黑市 | 使用该类弹窗专属关闭判据，验证面板消失 |
| [云游戏截图入口](../../March7thAssistant/module/game/cloud.py#L1917) | 当前优先返回浏览器截图，页面覆盖层会入图 | 保留浏览器截图作为判定依据。不要仅裁去左上角或强行切回存在内存顾虑的视频取帧 |

不要全局替换字符串 `(12, 12)`。头像缩放等 OpenCV 调用使用相同尺寸，和鼠标坐标无关。不要用另一个未经验证的固定坐标替代，也不要全局把关闭操作改成 ESC。

### 3.3 实现步骤

1. **先回放再改输入**。保存脱敏故障帧、正常详情、正常棋盘、推荐装备、战斗和退出确认样本。记录 frame_id、采集时间、场景、窗口/视频可见区域、坐标变换、工具栏证据、标题证据和右侧锚点。只在隔离回放或获授权的无交易场景区分停靠、移入、点击三种触发。真实交易不得作为复现手段。
2. **将覆盖层与底层页面分开识别**。建议实现 `detect_cloud_overlay(frame) → clear | collapsed | expanded | uncertain`。在云游戏路径联合判断入口、横条几何和多个图标，必要时用同一浏览器页面只读 DOM 可见性和命中区域交叉核对。单凭白色、左上缺字或上一帧页面不能判定。记录覆盖区域，按实际缩放和黑边映射到输入坐标。
3. **增加保守详情判据**。工具栏遮挡标题时，用右侧身份栏、前后台标签、属性区、下方按钮组、左侧棋盘结构等独立证据产出 `DETAIL_OBSCURED` 或等价恢复状态。排除战斗、结算、登录、支付、退出确认、强制选择和装备合成确认。证据不足留在 unknown。此状态只允许解除遮挡和重新识别，绝不能直接允许出售或购买。
4. **分离安全停靠与关窗**。建议 `safe_target(frame, purpose) → point | None`。停靠仅移动，不点击。关闭优先已验证的关闭按钮或页面特定背景区域，排除悬浮栏、退出、设置、出战、确认、出售、商店、角色、道具、矿球和活动弹窗。候选不得落在被覆盖的未知区域。找不到安全目标就停止该操作。
5. **恢复顺序**。发现 expanded 立刻冻结业务输入，丢弃待执行坐标；先移动到已验证的安全区并观察是否自动收起。若仍展开，只在明确识别到收起控件时单击一次。重新采集稳定画面，确认标题/节点恢复后再判断是否仍需关详情。若可见的是角色详情而工具栏已消失，单独处理详情。每次只推进一个状态；意外进入战斗或结算立即切到对应路径。
6. **有界停止**。建议同一遮挡事件最多一次移开、一次明确收起、一次底层关窗，每步先重读，业务操作不得夹带执行。连续两帧关键锚点一致作为初始稳定判据，按回放校准。恢复期间出现未知确认框、页面变更或证据冲突就停并报告，不循环点击、反复 ESC、重载或重新开局。
7. **保留主控隔离**。云游戏防护须覆盖顾问关闭和开启两种运行方式。建议用独立云端防护开关灰度，非云游戏沿用原生路径；防护逻辑不能依赖 Gemini 在线。优先在主控旁的独立适配层实现，M7A 仅留最少输入/识别调用点。若必须改 UI 模块，先单列修改范围和补丁预算差异，不隐式扩大上游补丁。

### 3.4 P0-1 验收用例

| 编号 | 输入或故障 | 必须观察到 |
|---|---|---|
| T01 | 本次原始错误帧的脱敏副本 | 能识别工具栏展开与底层详情线索，不能误判为可直接交易的 BOARD |
| T02 | 覆盖层消失但详情仍在 → 详情关闭 → 棋盘 | 三态分别确认，最终重新读到节点和人口；关闭操作不触发交易 |
| T03 | 停靠、拖拽结束、首次备战、普通/伙伴详情、装备、开拓商店和黑市 | 所有相关云端指针目标均不落入实测危险区，非云模式不变 |
| T04 | 白色动画、亮色弹窗、工具栏折叠、无标题无右侧证据 | 不靠单一颜色自动点击；歧义样本无危险输入 |
| T05 | 工具栏不可收起、弹窗遮住安全区域、未知按钮 | 预算耗尽后暂停，输出明确原因与本地帧编号，不重复点击 |
| T06 | 原始 1920×1080、缩放窗口、黑边、不同截图来源 | 输入与识别坐标属于同一帧；尺寸不一致且无法映射时零点击 |
| T07 | 关闭详情实际已生效但返回迟到；期间进入战斗或结算 | 不再执行第二个关闭或业务输入，重新分类并接续正确状态 |

**放行条件**：上述固定回放全部通过，误触退出、出售、购买、出战和重复交易均为零。另需获授权后做真实云游戏验证，留存触发方式、恢复前后页面与动作次数。单张错误截图只能证明识别分支，不能证明实际收起动作成功。

<a id="ledger"></a>
## 4. P0-2 · 接通真实回执，处理出战后的迟到画面

### 4.1 从“计划创建”到“成交落盘”

**问题定位**

- [thin.py 的计划注册](../../m7a_advisor/thin.py#L204) 在顾问选出 Offer 后登记计划并调用 consume_shop_slot。计划阶段就消耗格位，可能使尚未成交的列提前失效。异常分支返回 True，不能保证账本不可用时交易受到保护。核对 req_id、plan_id 是否随计划传入，不能只看 match_id。
- [record_action_outcome](../../m7a_advisor/thin.py#L403) 已定义；本次静态检索未在 M7A 生产执行器中找到同名调用。现有 [test_runtime_integration.py](../../m7a_advisor/tests/test_runtime_integration.py#L166) 会在测试体手动调用 attempted 和 verified。这能验证方法，不能证明真实点击后由执行器触发。若已有其他等价路径，请给出调用栈与实局事件。
- [advise._done](../../m7a_advisor/__init__.py#L164) 在返回顾问答案前 flush。最后一笔购买发生在该时刻之后，且之后没有新请求。本次可直接证明的缺口是最终文件没有该笔交易，不能仅从文件反推出唯一漏点。

**具体修正**

1. 单局沿用 [MatchContext](../../m7a_advisor/context.py)，保留 run_id、match_id、观测版本、req_id、plan_id、action_id、attempt_id、来源和动作语义键。不要把全局 last_attempt_id 当成多步计划的唯一索引。每笔输入持有自己的上下文，原生与顾问分开归因。
2. 将 [ReceiptLedger](../../m7a_advisor/receipts.py) 绑定到真正的动作入口和后置判据。候选只生成 planned；前置核验失败记 rejected 且 input_sent=false；发送边界记录 attempted；真实回执后才记 verified / no_effect / unknown。输入可能已发但回执丢失时必须先对账，不能退回原生路径重复消费。
3. 购买前只预留列，到账或合星后才消费。未发释放预留，未知时冻结对应卡列。账本异常不能静默许可高风险动作。买经验区分一次意图、按键次数、扣款和经验到账，部分到账先重算剩余需求。光环刷新、选项确认与售卖另建动作，不混计。
4. 在动作终态、节点切换、可控退出、异常退出的 finally 中落盘。持续写盘可合并，但最终 flush 必须在清空上下文前完成。进程重启需要单独恢复待对账记录，普通统计 JSON 不承担交易安全职责。若本次为接管，不能仅因重新生成 match_id 就将上一进程的不确定交易视作从未发生。
5. 取消、超时、旧回复和空建议各自记原因。回执日志只存必要标识、前后数值与原因，不保存凭据、提示全文或截图内容。统计写盘失败需明确报警，不应篡改交易结果。

**必须通过的回放**：使用本次 3-1 的“59 金 → 购买第 1 列丹恒·饮月 → 54 金 → 打开详情 → 未知页面 → 程序停止”。从真实主控购买入口驱动，只替换外部模型、画面和输入设备。测试不得直接调用 record_action_outcome 补齐结果。最后一次顾问请求结束后不再发新请求，读取磁盘应见同一条交易的 planned → attempted → verified，关键 ID 可关联，退出后成交仍保留。另测已发后断线、重复回执、卡列未变、余额冲突、账本写入失败和重新接管。未决交易重复输入为零。

### 4.2 出战状态必须与装备恢复互斥

[当前 _advance_board](../../March7thAssistant/tasks/weekly/currency_wars.py#L4444) 允许两次尝试。本次出现出战未确认后重新进入备战恢复，而实际截图已进入战斗。建议引入同节点的 `battle_entry_pending`，从首次输入可能发出开始生效。

- pending 时停止买卖、配装、关闭详情和重复出战。重取当前帧，将战斗 HUD、行动值、挑战进度、结算或节点变化作为独立证据，不能要求先读到备战标题。
- 识别到战斗就移交 _watch_battle；出现结算直接处理结算；明确的出战确认弹窗按原有授权和人数规则处理。仅在确认仍是同一稳定备战、无过渡动画、没有已发未决状态时允许重新规划。
- 回放“出战 → 过渡帧 → 旧备战帧 → 战斗 → 结算”与“未进入战斗且按钮仍可见”。第一组只发一次出战，进入战斗后装备和详情输入为零。第二组必须先重新核验，不能因单次超时直接重发。

<a id="protocol"></a>
## 5. P0-3 · V2 声明与实际出站版本分开验收

本局进程没设置 `M7A_ADVISOR_PROTOCOL`，实际报告 v1。新版 [advise](../../m7a_advisor/__init__.py#L137) 已有 v2 分支，候选为 None 时会以 `v2_without_candidates` 降级。当前 [商店调用](../../m7a_advisor/hooks.py#L395)、[阵容调用](../../m7a_advisor/hooks.py#L659) 仍未见完整候选集合传入。仅切换开关无法保证 V2 生效。统计 schema_version=2 也不能用于判断协议。

1. 按 scene 和 intent 从当前快照构建候选，复用 [candidates.py](../../m7a_advisor/candidates.py)、[snapshot.py](../../m7a_advisor/snapshot.py)。部署始终传真实 strategy.can_move，并在执行前重验；商店按真实列号；选项绑定同一弹窗实例；装备、腾位绑定具体对象。开局若暂未支持 V2，明确标注该场景为 v1。
2. 从 hooks 传入 intent、tag、observation_id、candidates 和候选集合标识。区分未构建 None、合法空集合 []、因提示过长被裁掉三种情况。空集合可直接跳过无意义请求，未构建或裁掉必须标记降级原因，不能执行未展示的 ID。
3. 核对 [build_v2](../../m7a_advisor/context_builder.py#L329) → [client](../../m7a_advisor/client.py#L215) → [桥](../bridge.py) → [background](../extension/background.js) → [content](../extension/content.js) → [JS 快检](../extension/advice.js) → [Python 权威校验](../../m7a_advisor/schemas.py#L264) 的双向链路。页面只返回已提供 ID。v1 兼容映射不得跳过候选合法性检查。
4. 每次请求按场景统计 requested_protocol、effective_protocol、candidate_count、omitted_fields、protocol_degraded、validation_result。配置快照与逐请求实际值分别保存，禁止把降级后的成功计为 V2 成功。
5. 测试从 `_next_deployment` 和商店主循环开始，捕获发送给模拟网页的真实载荷。必须看到非空候选、正确编号及版本，返回合法 ID 能落实到同一对象。负例包括错误 tag、跨场景、过期计划、重复 ID、同名异位、商店刷新、候选超长。非法输入次数为零；故意省略候选时能看到明确降级计数。

<a id="p1"></a>
## 6. P1 · 逐项打开与证明效果

### P1-A · 分域缓存

**已实现部分**：商店和阵容的 scoped 查找、按意图区分部分调用、失败退避及计划抑制已存在。本局为 legacy，cache_hits=0 不足以说明新缓存有缺陷，也不表示旧 memo 没有复用。

- 检查 [thin._choose_roster_compat](../../m7a_advisor/thin.py#L149) 以及直接调用 choose_roster 的旁路。所有调用明确区分 deploy、equip、overflow；shop 与 choice 单列。未读背包和确认空背包分别编码，禁止过滤未知物品导致编号移动。
- [hooks](../../m7a_advisor/hooks.py#L640) 的 scoped 异常路径要记录原因。区分首次推理前失败和推理返回后写缓存失败，后者不能落入 legacy 再问一次。只在交易确认后消费列，刷新要新建货架代次。
- 验收：重复同一稳定状态仅发一次请求。无关变化可复用，升星、锁格、预算影响可买集合或货架重排时正确失效。缓存写异常不增加出站次数，未决动作不会因切换意图而绕过限制。报告每场景 hit、miss、backoff、invalidated 和实际出站数。

### P1-B · 自适应视觉

**已实现部分**：[识图模块](../../m7a_advisor/vision_ocr.py) 和顾问入口已有 adaptive 分支。本局为 existing，6 次 ok 仅能证明识图请求成功返回。

- 在隔离配置设 `M7A_ADVISOR_VISION_POLICY=adaptive`。从真实 hooks 检查必要字段，保留 missing_fields、skip_reason、耗时和补充字段。结构化信息齐全时应跳过，卡名、价格、装备或羁绊存在关键缺口时才走已有视觉后端。
- 验收：完整状态 0 次外部识图；存在关键缺口且预算足够时 1 次；遮罩失败、超时或身份不明时不外发原图、不执行不确定交易。对照同一组离线样本，报告字段正确、缺失与误填数量，不为制造 skipped 而跳过必要识图。

### P1-C · 精确装备、配方冷却与卖卡

**已实现部分**：[exact 分支](../../m7a_advisor/hooks.py#L806) 能避免过滤后为空又回到原列表。此处只有过滤语义，不能证明给指定角色穿上指定装备。[thin.adv_equipment_order](../../m7a_advisor/thin.py#L323) 仍主要转交排序。

- 在 [装备执行器](../../March7thAssistant/tasks/weekly/currency_wars.py#L2857) 中贯通 [build_equipment_instances、build_equip_candidates、RecipeStabilityTracker 和 OverflowAdvisor](../../m7a_advisor/equip_overflow.py)。将 inventory_rev、材料实例、目标角色和动作种类带到实际输入；unknown、重排、同名不可区分时先重读。无可用目标就停止本次配装。
- [定位与回执](../../March7thAssistant/tasks/weekly/currency_wars.py#L3508) 的“配方未稳定”可能由按钮缺失、角色不符、已满、拒绝穿戴、配方区域变化等多种条件引起。拆分原因并记录 craft、pressed、board_rev、recipe_key。复用 ctx.recipes，只有确认为同一配方且状态未变化才应用冷却。建议最多额外观察两次，超过后跳过该候选，已发送先对账。
- 在腾位、溢出和 [_sell_reserve](../../March7thAssistant/tasks/weekly/currency_wars.py#L3792) 共用保护与面板复核。先算缺口，能合法上阵、合星或在授权下升级时优先评估。确认姓名、星级、保护标记、售价、按钮及无悬浮遮挡后才允许卖一张。按空位、自动补位、装备返还与金币对账，达到目标停止。
- 验收：指定 i3→f2 的回放检查真实输入使用的物品和目标；只把 f2 排到第一不能通过。重复不稳的同一配方有界退出，其他角色可继续。详情错配、工具栏遮挡、保护卡、价格未知、已发无回执均零新增出售输入。原始“尝试 0 次”样本应能区分未点出售与未完成对账。

<a id="p2"></a>
## 7. P2.1 · 独立策略是否真正参与整局

新版 [context.py](../../m7a_advisor/context.py#L30) 已持有 policy、ledger、cache、recipes，原来仅有局部对象的问题已有改进。本局为 compatible。[M7A 的独立模式条件](../../March7thAssistant/tasks/weekly/currency_wars.py#L4175) 和 [LINEUPS 选阵路径](../../March7thAssistant/tasks/weekly/currency_wars.py#L7265) 需要一起验收。

- 从实际模式初始化传入新开或接管标识，当前模式、已确认目标与保护信息只初始化一次。重读棋盘、重新进入商店、短暂断线不应清掉原计划的预算和 unknown。对局结束调用 end_match 并完成最后落盘。
- 确认 [AdvisorPolicy](../../m7a_advisor/policy.py) 的 propose、validate、record、recover 真实参与决策，或提供语义等价的生产调用证据。不要仅在初始化和测试中调用。将战术偏好与原生界面、单位保护、模式限制分离。
- 先 shadow 对照，再 independent。用同一合法但不属于预设交集的目标测试 default 和 s2_anaxa_high 两条路径。开局、商店、站位、装备、腾位均应可达。A820 仅对适用模式验证。降级时以新画面重算，尊重合法空动作，未决交易不得重放。
- 验收：同局实例标识一致、跨局隔离、接管不清除已有保护；shadow 不额外请求模型或发输入；independent 能保留预设外方向；关闭顾问恢复原生行为。不能完成的场景明确标为部分支持。

<a id="release"></a>
## 8. 实施、灰度与交付

### 8.1 顺序与约束

1. **第一批**只修工具栏检测、指针停靠、关窗与迟到出战状态。采用本次故障帧回归，不用真实旧局试点出售。
2. **第二批**接通账本终态和 V2 真实出站路径。在模拟输入环境复现成交后停机，核对最后落盘。
3. **第三批**单独验收 scoped、adaptive、exact。每次只改变一个配置。遇到关联依赖时明确注明依赖版本和已开启的前置功能。
4. **第四批**验收 shadow 和 independent。未完成前不要将兼容模式的游戏胜利计为独立策略效果。
5. 本次补丁为 140 行。原方案采用增删合计 150 行目标，[DiffBudget 测试](../../m7a_advisor/tests/test_m7a_hooks.py#L371) 当前 LIMIT 为 160。两者口径不一致，提交时报告实际增删与适用约束，优先按 150 控制，不自行扩大限额、绕过测试或压缩可读性。

### 8.2 运行配置矩阵

下列值为独立实验选项，不是本次已启用的组合。顾问总开关为 `M7A_GEMINI_ADVISOR=1`。下一次授权运行时，从目标进程和实际报表核对，不能只看启动终端 export。

| 变量 | 本局值 | 试验值 | 通过证据 |
|---|---|---|---|
| M7A_ADVISOR_PROTOCOL | v1 | v2 | 真实候选集合、逐请求 effective_protocol、V2 校验和降级计数 |
| M7A_ADVISOR_CACHE_POLICY | legacy | scoped | 命中、消费、失效与实际请求数量符合回放 |
| M7A_ADVISOR_VISION_POLICY | existing | adaptive | 字段完整与缺失两类样本均按预期分流 |
| M7A_ADVISOR_EQUIP_POLICY | priority | exact | 指定物品与目标、执行回执、配方冷却和售卖保护 |
| M7A_ADVISOR_POLICY | compatible | shadow → independent | 同局实例、非预设目标、原生回退与无重放 |

存在配置但无对应场景写“未覆盖”；配置被忽略或运行中降级写“未生效”，并记录原因；只在模拟环境跑通写“离线通过”。实局验收需要版本、对局标识、请求和动作事件、前后状态证据。不要承诺一次实局可以覆盖全部分支。

### 8.3 离线检查

在星铁根目录执行。使用独立临时目录和假 socket，不连接当前游戏、网页或真实模型。补充 T01～T07、真实生产执行入口、V2 跨层协议及配置矩阵回放。测试体不可直接替生产逻辑填写成功回执。

```sh
set -eu
export SR_PY=/Volumes/MX5002T/data/venvs/sr-venv/bin/python
export PYTHONDONTWRITEBYTECODE=1
df -h /Users/tycushu/ramdisk
export TMPDIR="$(mktemp -d /Users/tycushu/ramdisk/sr-check.XXXXXX)"
"$SR_PY" -m unittest discover -q
"$SR_PY" -m unittest discover -s m7a_advisor/tests -q
(
  cd GeminiForge-SR
  "$SR_PY" -m unittest discover -s tests -q
  node tests/advice_test.js
  node tests/advisor_wiring_test.js
  for f in extension/*.js; do node --check "$f"; done
)
git -C March7thAssistant diff --numstat -- tasks/weekly/currency_wars.py
git -C March7thAssistant diff -- tasks/weekly/currency_wars.py | cmp - GeminiForge-SR/patches/m7a_hooks.patch
git -C March7thAssistant apply --check --reverse ../GeminiForge-SR/patches/m7a_hooks.patch
```

### 8.4 回滚与交付模板

- 误售、误退出、错误目标、重复扣费、脱敏失败或未知交易重放时，立即暂停有关输入或外发，保留已脱敏证据，先核对实际状态。不要通过重开一局掩盖问题。
- 回滚逐项恢复兼容配置，桥与扩展协议成对回退。工具栏安全修正与顾问开关独立，关闭顾问不应重新引入危险点击。回滚前后保留未决交易。
- 交付逐项填写：工作包、修改文件与入口、请求配置、实际分支、回放用例、运行 ID 与时间段、关键回执、尚未覆盖的场景、关闭方法。补丁同步后报告增删行数，不以测试总数代替真实链路验证。

**可直接派发的任务**

> 先按本文第 3 节用 22:32:09 故障帧修复云游戏工具栏遮挡及角色详情恢复，覆盖停靠、拖拽、详情、装备和商店。再接通第 4～7 节的真实动作回执、V2 候选、缓存、视觉、装备腾位和整局独立策略。以真实生产入口驱动隔离回放，禁止测试手填成功事件。保留用户进度与已有配置，不在运行中的对局热更新。暂不做对话轮换和 P3。交付按实际证据区分已实现、离线通过、实局通过、未覆盖及未生效。

