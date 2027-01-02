# 货币战争 V4 接入与二次开发

## 流程阻塞统计

节点计划上限按进入顾问决策的次数计算。准备阶段的读帧不稳、切页和奖励检查不扣计划次数。决策后发现盘面变化仍计入上限。

从仓库根目录运行 `python scripts/advisor_metrics.py`，加 `--json` 可读取独立的 `flow.matches` 和 `flow.aggregate`。以下计数仅覆盖升级后进入整局调度的运行，含尚无交易的对局。历史运行不回填，未采集时显示 N/A 或 null。

- `runs` 为进入整局页面循环的次数，续跑再次计数。
- `predecision_blocks` 为调用本步顾问决策前，因 UnstableFrame 进入重规划的连续事件数。同一页面连续六次不稳只计一次。恢复后再次发生另计，决策后的画面变化不计入。
- `no_progress_exits` 为触发「连续多次没有进展」保护并退出的次数。一次停机可同时计入上述两项，不相加，不改变交易级 `blocks/100tx`。

启用 `M7A_GEMINI_ADVISOR=1` 且设置 `M7A_ADVISOR_MODE=execute` 时，单局 `currencywars`、循环 `currencywarsloop` 及日常周常调用进入整局模式。**借用已有 Edge 请使用下方模块入口。** 它只连接现有窗口，退出时不执行完成后操作。原版 `main.py` 单局和循环会在 V4 接手前启动游戏，不能保证现场不变。直接从原版独立任务进入 V4 时，若已设完成后操作，会在 V4 执行前拒绝接管。周常保留原任务链的启停规则。关闭开关时原任务仍走原版流程。

| 入口能力 | 当前支持 |
| --- | --- |
| `currencywarstemp` | 默认 `readonly`，只读备战、商店及可识别选项。显式 `execute` 处理当前节点，默认一份计划 |
| `probe` | 中途接管只读探针。检查画面稳定性和本地识别，顾问与账本均可缺省 |
| 整局执行 | 逐节点规划直至结算，每节点默认最多 12 份计划。循环入口可继续下一局 |
| `resume` | 无整局断点时只接管已有存档。有匹配断点时恢复原任务，包括周常未完成的积分核对和补打 |
| `step` | 借用原来的 playing 整局断点，只处理当前页的至多一笔交易，执行后返回 |
| `recover` | 只观察当前页面并对账，不调用顾问或重放输入 |
| 自定义后端 | 支持完整动作协议。随附 Edge 后端按页面和可见证据绑定动作，无法核实时不开放 |

单局和续局在读到整局胜负、确认离开结算页后返回胜负。循环在确认战败后仍可开下一局，异常会中止循环。周常以积分达标为准。仓库包含 [扩展和宿主源码](../../GeminiForge-SR/README.md)。实机需另行配置云游戏依赖、外部知识库及浏览器会话。离线测试使用临时数据，不能代替实机联调。

## 运行整局

以下示例沿用已经运行的 Edge 云游戏。先在目标账号完成只读联调，再把示例中的路径和账号别名换成本机值。执行会消耗游戏资源。

```sh
M7A_GEMINI_ADVISOR=1 M7A_ADVISOR_MODE=execute \
M7A_ADVISOR_SCOPE=my-edge-account M7A_ADVISOR_MATCH=series-001 \
M7A_ADVISOR_SOCKET=/path/to/advisor.sock uv run python -m tasks.weekly.currency_advisor currencywars
```

- 换为 `currencywarsloop` 可连续运行。周常由日常任务按原配置调用，无需新增任务。V4 读取当前博弈模式和职级难度，保留同模式存档，不自动放弃。独立入口结束后保留已有云游戏会话。
- 中断后沿用相同的 SCOPE、MATCH、博弈模式和原命令。若要从中途接管入口恢复，把上例的模式换成 `resume`，任务换成 `currencywarstemp`。没有匹配的存档就停下。已有局内画面但没有整局断点时，先核对账号与博弈模式再显式接管。
- 周常先核对积分和可领取奖励。已满或读不清时不开新局。每局后重查，分数未增加或达到三局上限即停止。周常共用一次任务总时限，循环每局单独计时。
- 整局的 `ready → starting → playing → settling → scoring → complete` 断点分别表示待开局、已记录开局或续局意图、局内、已确认战果、已离开结算待核对、已结束。结算动画中的胜负先落盘再翻页。节点胜败只供后续决策参考。暂停后废弃旧计划，恢复时从当前画面重建上下文。
- 出战后等待战斗或结算，按原设置监控自动战斗。若停在出战确认页，只有同局同节点的未决出战请求且未派发过确认时，整局续跑才允许完成确认。独立接管已显示的出战确认时，要求顾问单独授权「确认出战」。未识别选项、仍有未决交易或控件冲突时保留现场。

## R4 断点管理

以下命令只在本机访问指定账本，不启动游戏或顾问。状态目录与账号别名必须和实际运行时一致。先按原配置设置 `M7A_ADVISOR_STATE` 与 `M7A_ADVISOR_SCOPE`。

```sh
uv run --no-sync python -m tasks.weekly.currency_advisor.ledger status "$M7A_ADVISOR_STATE" "$M7A_ADVISOR_SCOPE"
```

- `run.series` 是续跑时应填写的 `M7A_ADVISOR_MATCH`。不要把子局号 `run.match` 当作任务组标识。仍在原局时，直接沿用原标识和博弈模式，按需执行 `step` 或 `resume`。不要为升级版本更换标识。
- `pending` 列出未决交易编号和状态，`interrupted_swap` 表示是否有未完成的换人。存在这两种情况时先按原标识运行 `recover`，需要整局补偿时按原标识续跑。管理命令不会废弃 `planned` 或清除未决锁。
- `archives` 列出归档编号、原局标识、阶段、节点及 UTC 时间。只读查询不会创建账本。完整交易详情仍可通过 `ledger inspect` 在本机查看。输出含本地标识，分享前请脱敏。

只有确认需要搁置原断点时才执行归档。先停止该账号的执行进程，备份状态目录，核对服务端存档。将下方示例替换为查询得到的两个完整标识。

```sh
uv run --no-sync python -m tasks.weekly.currency_advisor.ledger archive "$M7A_ADVISOR_STATE" "$M7A_ADVISOR_SCOPE" --series 'series-001' --match 'series-001/原子局号'
```

归档只移动本地进度，保留历史交易、目标和上下文，清除本局临时扫描缓存。不会放弃或结算服务端存档。归档后原标识被保留。若要接回原局，从查询结果取得未恢复的归档编号，核对同一账号和存档，在没有当前断点时执行以下命令。

```sh
uv run --no-sync python -m tasks.weekly.currency_advisor.ledger restore "$M7A_ADVISOR_STATE" "$M7A_ADVISOR_SCOPE" --series 'series-001' --match 'series-001/原子局号' --id 1
```

恢复仅还原本地断点，不重放任何动作。先重新查询核对，再显式运行 `step` 或 `resume`。归档和恢复共用账号写锁，事务失败会回滚，不能覆盖当前断点或重复使用已恢复的编号。R3 账本无需手动改表。归档后请使用 R4 或更高的兼容版本管理该账本。

## R4 角色详情与操作诊断

- 续跑停在明示角色详情时，先核对节点和角色身份。详情关闭在 1920×1080 棋盘内检查两处空白区，优先 (480,260)，备用 (460,522)。只有同一面板持续可见时才补点一次。返回后连续两帧核对页面、节点、余额和人数。出现未知转场或迟到回执时不再补点。接管时看不清节点或角色身份请先人工回到原棋盘。
- 按账号、子局、节点和原槽位缓存可复核的无装备角色，最长 10 分钟。重新核对肖像摘要、星级、费用和站位。变更的槽位重新开详情，溢出与主角预览不复用。已有报价在出售前仍需逐次复核，报价冲突时本局扫描缓存失效。缓存留在本地，不向顾问发送肖像。
- 设置 `M7A_ADVISOR_STATS=1` 查看结构化诊断。先查 `navigation` 的 `detail_open/detail_close/shop_open/shop_close`、槽位、节点、最后页面、点击次数和观察帧数，再看 `scan.scanned` 和 `scan.reused`。这两个计数分别表示实际开详情的卡位数与复用数。若未出现 `request`，先排查准备阶段。
- 要核对每次备战的交互量，按节点 `stage` 统计 `scene=prep_plan` 的 `request` 条数。外部请求的 `input_chars` 是本次提示字符数，含纠错或核图时各自发送的文本，不含图片和扩展预置指令。`request.timeout_ms` 表示本次发给宿主的剩余预算，单位为毫秒，不表示实际耗时。
- `input.sent` 只说明设备调用返回。用 `action` 和 `receipt` 的 `tx` 关联本地交易、动作、耗时、轮询次数及最终状态。未核实回执时保留交易锁。统计不包含截图、整屏 OCR、角色名或账号标识。

## R3 开局目标与受控单步

开局以整局取胜为首要目标。将 [goals.example.json](goals.example.json) 复制到本地，设置 `M7A_ADVISOR_GOALS` 指向副本。默认不指定羁绊组合，在不影响取胜时偏好未解锁的卡牌和投资。按实际图鉴手工填写，例如下方每个子数组代表一组待解锁羁绊。

```json
{"locked_synergies":[["羁绊甲","羁绊乙"],["羁绊丙","羁绊丁"]],"prefer_new_cards":true,"prefer_new_investments":true}
```

文件使用 UTF-8，最多 8 KiB。最多 16 组，每组 1 至 6 个不同名称，每名 1 至 24 字符，组合 JSON 总长不超过 600 字符。重复组合、未知字段或非布尔开关将停止开局。目标保存在原局账本，新局才读取修改。外部顾问在第一次实际决策时一并给出本轮预算，从 `context.objectives` 读取目标，`uncollected_columns` 按商店原始列号标记。生命不超过 40 时只保留胜利优先，隐藏图鉴偏好和标记。请同步更新扩展使用的 [advisor.txt](advisor.txt)。

需要复现某一步时，沿用原先的账号别名、任务组标识、状态目录及博弈模式。先核对画面和账号。以下命令会实际操作游戏。

```sh
M7A_GEMINI_ADVISOR=1 M7A_ADVISOR_MODE=step M7A_ADVISOR_STATS=1 \
M7A_ADVISOR_SCOPE=my-edge-account M7A_ADVISOR_MATCH=series-001 \
M7A_ADVISOR_SOCKET=/path/to/advisor.sock uv run python -m tasks.weekly.currency_advisor currencywarstemp
```

- 仅允许 `playing` 断点，画面节点须可读并与断点相同。存在未决交易或半完成换人时先用 `recover` 对账。普通 `execute` 仍禁止绕开整局断点。
- 只处理当前棋盘、商店、备席溢出或选择页。若停在可核实的同节点角色详情，先尝试关闭并回到棋盘或备席溢出页。按可见证据开放 `b/s/mv/eq/xp/rf/pick/reroll` 的子集。空计划停手。升级只买一次经验，刷新最多一次，不允许整轮重选、连续动作、出战、跳过、换人或合成。不自动重规划、开局、结算或跨节点继续。详情、选中和确认可包含多个鼠标事件。
- 单步商店只看当前页，发送 `shop_decision`。满备席且无法证明可合成时不开放购买。需要联合棋盘核对时使用 `resume`。单步交易归原子局，整局进度不向前改写。重启后向原对话发送完整观测。

## R3 点击、投资与切页

- 在已连接的 Edge 会话内核对 `Page.getLayoutMetrics.cssVisualViewport`，需要 1920×1080、缩放 1、偏移 0。先停到 (12,12)，移动到目标并停留，按下，释放并等待，再移出。释放时 `buttons=0`。可用 `M7A_ADVISOR_CLICK_SECONDS=0.08,0.10,0.08` 设置悬停、最短按住、释放后等待，每项 0.02 到 1 秒。暂停时仍释放已按下的按键。退出后的桌面视口不作为本次输入依据。
- [investment.py](../../tasks/weekly/currency_advisor/investment.py) 核对选项、卡组、位置和点亮的确认按钮。目标整组需要两帧一致的选中标签或新增双侧亮边。已有预选、错卡、缺少组员、仅按钮点亮时不提交。提交后仍核对后续页，自动跳转和中断恢复需要画面明确给出完整结果。仅跳到棋盘时不能补记成功。证据不足保留交易锁，禁止重放。亮边阈值、图鉴角标与结果标签仍须实机校准。
- [preparation.py](../../tasks/weekly/currency_advisor/preparation.py) 统一处理商店开关。连续两帧确认目标面板。只有原节点、余额、按钮和面板持续稳定且未收到切换回执时才允许补点一次。迟到回执、过渡帧和商品变化会阻止补点。购买、投资、刷新不复用这个重试机制。

## 整局备战与会话

整局入口在商店打开时采集原始列号、星级、费用和刷新额度，再收起商店核对棋盘。首份 `prep_plan` 同时包含两页的可见事实。顾问可以一次安排卖卡、买卡、升级、调位、穿装和出战。执行器按动作切换到对应页面，重新核对节点、余额、商品和角色。仅将实际派发时的单页观测写入交易账本。重新打开商店时商品或报价改变会使原计划失效。买卡后回到棋盘会再读详情，无法识别的新位置不能作为后续目标。

- 通过 [MultiView](../../tasks/weekly/currency_advisor/ports.py) 接入自定义多页后端。`planning_view(current)` 合并观测，`focus(op, current, check)` 切换到可操作的页面并返回新快照。Edge 实现见 [preparation.py](../../tasks/weekly/currency_advisor/preparation.py)。单页后端继续使用 `Backend`。
- 启动前在扩展里选定带有目标知识库的 Gemini Notebook 对话，并加载 [advisor.txt](advisor.txt)。所有请求都带 `rotate_session=false`，包括首轮、跨位面、重启续局和核图失败后的纯文本请求。旧的轮数和位面轮换配置不再生效。`session_epoch` 仅用于识别过期请求。外部宿主负责保留对话及 Notebook 关联，断线后请核实关联再续跑。
- 首次请求、换节点或场景、重新接管时发送完整观测，覆盖上次盘面。同节点同场景使用增量，保留本轮 `allowed`，仅发送有变化的字段和新增回执。商店不变时省略商品，变更时按原始列号整体替换。`null` 清除旧值，空商店用 `[]` 表示。当前棋盘已有的内容不再通过摘要重复发送。可用 `M7A_ADVISOR_MEMO` 附加最多 240 字符备忘，请勿填写密钥或账号。
- 整局模式从 SHOP 开始且支持跨页（MultiView）的一轮计划最多 360 秒，包含首扫、顾问决策、动作和买卡后回棋盘的重扫。普通单页商店仍为 240 秒，其他页面为 120 秒，均受任务剩余时限约束。M7A 通过 SocketAdvisor 执行备战 `prep_plan` 时，单份决策最多 60 秒，核图和纠错共用此预算，仍受计划和总时限约束。只读、受控单步及其他场景的决策时限仍为 45 秒。超时取消请求，原对话不重发，不采用迟到回复。确认切页后若多帧读数不稳定，原地补读一次，不重复点击。遥测中 `navigation` 的 `reread` 表示补读，`replan` 的 `view_changed` 或 `unstable_frame` 表示原画面已变化或无法稳定读取。
- 两张以上同名同星无装备备席角色都能匹配新场位时，仅在一个备席腾空、一个场位新增且其余候选仍能在原位核实时确认来源。移动回执仍须连续两次核对角色、星级、装备、源位置和上场人数。
- 备战以一次回复安排所有能确定的动作为目标。前台为空时，若出战按钮可见、人口和空位足够且有可部署的前台角色，可在同一计划中先部署再出战。顾问必须显式授权出战，执行前仍核对实际前台和人数。输入前遇到读帧不稳时最多补读一次，必须与计划对应的完整快照一致。刷新、目标变化或回执不明时不能盲目续用后续动作。
- 局内摘要保留最近确认的节点、等级、生命、金币、羁绊和高费角色统计。普通新增提示 `drops` 排除近期同名购买和已确认的晶矿掉落。整局拾取晶矿时，核对同节点晶矿减少、原备席角色未变、新占用空位和费用，再与详情读取的角色名、卡位、肖像及费用复核。通过后写入 `orb_drops`，最多三次，格式为 `[节点, [[角色名, 费用], ...]]`。中断前尚未完成核对、合并升星或未看到拾取过程的角色不追认来源。
- 敌方词缀通过职级、棋盘和商店上的显式标签读取，羁绊独立。仅把与已知数量一致的名单写入 `context.effects.affixes`，职级基线在 `rank`。换位面清除上一位面的名单，苍龙濯世只在洗除回执确认后更新。接入视觉回调后，首节点缺词缀时每位面最多调用一次，失败重启也不会重复请求。回调可返回 `敌方词条：坚韧、强袭` 这样的明确文本。未接入时保留未知。
- 顾问可见的角色数据没有肖像摘要。大阵容使用 `piece_fields` 描述 `pieces` 每行的字段顺序。超过 4000 字符时优先舍弃可选知识摘录，必要事实仍超限时停止发送。
- 光环 `reroll: "all"` 需要左右两个刷新按钮及至少两次免费额度。按左、右顺序各核价并单独记账，第一侧未确认或另一侧已经变化时不继续点击。精密拆装扳手的无限次标记为 `-1`，核对工具仍在、角色装备清空及物品入包。

### 战斗等待

单场初始等待 600 秒。仅使用 1920×1080 战斗顶栏的节点和总进度，连续两次同节点观测取较低值，超过已确认最高值才记为推进。到期前 180 秒内有新推进且仍在战斗则延长 180 秒，同一推进不能反复续期。单场最多 1800 秒，任务总时限、控制租约和停止请求仍优先。等待本身不重发出战，不重置自动战斗开关尝试次数。进入结算页立即结束等待，100% 字样本身不证明胜利。

启用统计后查看 `battle_wait` 的 baseline、advanced、extended、ended、timeout。progress 是确认过的最高百分比，window_seconds 是本场累计等待上限，extensions 是延长次数。没有可用进度或进度长期停滞仍会超时。回放依据为 live-12 的 battle_timeout_b69af493.png 和 battle_060728.jpg，时间窗口是本地运行策略。

### 备战商店与终局复核

- 只在明确显示「免费刷新」、没有冲突报价或自动换店、且九个备席均可核对时，允许次数未标明的免费单刷。此时 `free_label=true`、`refresh_cost=0`，不推算次数。只能单独发送一条 `{"rf":[1,"目标名"]}`，支持无目标单刷。次数可信时沿用逐笔减一核验。报价变化后旧计划停止。
- 未标次数的回执以不同图像的两次稳定观测为准。节点、等级、金币和备席占用须不变，原售空列重新上货，至少三列明确变化且后继报价可辨。局部列缺失只用于核验，不能作为下一次操作依据。无法核实则保留交易锁，禁止补刷。
- 已确认升级、满席出售后首次腾位、3-7 购卡后仍有余额或缺少已核实的终局商店决策时，整局模式重访商店。按节点与已核销交易去重，未执行的出战后缀交给顾问重新规划。同等级终战复核包含调位、换人和装备前缀。无有效提升可确认出战。
- `context.eco.targets` 每行为角色、距二星还缺的一星张数、估算购卡总价、留够购卡钱后最多付费刷新次数。未核实付费价或购卡资金已不足时末列为 null。此上限未扣额外储蓄，仍须满足当轮 ms 和 rg。`split` 标明卖出会拆对的槽位。以上是比较依据，不产生自动消费授权。
- 遥测用 `shop_revisit` 查回访原因，`shop_opportunity` 区分 free_once、free、paid 和 blocked，`roll_plan` 记录顾问授权上限和目标个数，实际次数以 verified 的 rf 交易为准。`receipt.trigger=free_label_pair` 表示免费单刷已获双帧核验。

## 当前节点的动作

每个请求只允许 `allowed` 中的动作。页面变化后重新读取，无法确认时停止。

`ops: []` 不派发业务动作。Edge 的 `skip` 会点击可确认的跳过或离开按钮。单节点接管在本节点结束，整局模式继续观察后续页面。

| 页面 | 动作 |
| --- | --- |
| 商店 | `b` 买指定商品列，`rf` 刷新 |
| 备战席溢出 | `roster_adjust` 每轮只允许一个 `s`、从备席部署到场上空位的 `mv` 或一次 `xp`。商店遮挡时先收起。不能核对场上布局时不开放部署 |
| 备战棋盘 | `s` 出售，`xp` 买经验，`mv` 移动，`swap` 两步换人，`eq` 穿戴，`craft` 合成并穿戴，`use` 使用工具，`fight` 出战，`skip` 跳过 |
| 茶歇、共舞、任命、从师、苍龙、双龙吟、奇兽花园、骇入、机心巧匠 | `pick` 选择已识别的免费选项，共舞按两名角色的组合选择 |
| 投资、物品、光环等选项 | `pick` 选择，`reroll` 在允许时重选，`skip` 在允许时跳过 |

工具参数使用 `use: ["拆装扳手", "F1"]` 或精密拆装扳手对应名称及卡位。冶金炉的第二项为背包物品名，例如 `["冶金炉", "火力风暴潮"]`。投影仪以卡位为目标，须核对实际品种、费用、次数和备席空间。背包读取三列，拆装按保守的 12 格可见容量估算，余量无法确认时停止。

棋盘首次识别会打开并关闭角色详情，核对姓名、站位、装备和出售报价。账本只保存用于对账的肖像特征摘要，不保存头像图片。切换区域时会按不同缩放比例复核头像。光环的主角人选与光环效果分别需要一次 `pick`，目标身份不明时不会确认效果。出战回执仅确认进入战斗或结算，不表示获胜。

溢出后若新奖励立即补位，除了原卡画像发生明确变化，还要核实出售所得金币和人数，或部署目标身份和人数。不会擅自改卖其他人。光环替换提示仅取消并重新决策。带费用等级的聘用书、具名主角与光环、普通遭遇按可见选项排序，缺少控件证据时停止。

单节点接管默认只执行一份计划。设置 `M7A_ADVISOR_MAX_PLANS` 大于 1 后，Edge 可在确认购买成功后收起商店并重新读取棋盘，也可在同一节点重选后、补给多选尚未选满时或选定主角后继续询问。每份计划都单独校验。未获得新的计划时停止操作。不会支付重选费用或确认替换已有光环。

整局及 resume 可显式设为 1 到 24，默认 12。参数作用于每个节点，3-7 和已读取占用的备战盘面会向顾问提供含本轮在内的剩余计划数。提高上限可能增加网页请求量。单节点接管仍限 1 到 12。

顾问看到的 `context.summary.field` 是最近完整盘面的在场列表，列为位置、姓名、星级、装备件数。当前盘面已有同样信息时省去重复摘要。`hp_history` 保留最多四次跨节点净变化。结算标题「挑战结束」原样记录，不推断胜负。启用统计时，`valid` 记录已通过校验的 ms、rg、动作数和末项类型，实际派发和生效以交易记录为准。

部署纠错会标明冲突步骤、原始位置、角色可用区域与部署人数。整局每节点至多额外重读一次纠错后仍非法的部署计划，占用原有计划额度。卖卡或换人首步在同节点棋盘预检变化时作废旧计划。首步已拒绝且无待核对交易时可清理该换人意图，不能据此解除第二步或补偿步骤的锁。

## 外部知识库接口

配置外置文件后，还会按 S2 Notebook 的列表格式索引带品质的投资策略与角色羁绊。策略选择页优先查询投资说明，避免与同名装备混用。羁绊摘录仅用于分析，不能证明档位已激活，也不改变实际可部署区域。

默认关闭。需要时用 `M7A_ADVISOR_KB_DIR` 指向包含 `starrail_cw_notebook_kb.md` 和 `s2add.md` 的目录，或者同时指定 `M7A_ADVISOR_EVENTS_KB` 和 `M7A_ADVISOR_ENCOUNTERS_KB`。显式文件路径优先。两份文件必须不同，使用 UTF-8，每份最多 8 MiB。支持 Markdown 二至六级标题加正文、表格首列名称。空库、重名冲突或缺文件会在输入前报错，只读对账不依赖知识库。

```sh
M7A_ADVISOR_KB_DIR=/path/to/kb uv run python scripts/check_kb_health.py
```

也可通过 [KnowledgeSource](../../tasks/weekly/currency_advisor/knowledge.py) 实现 `lookup(name) -> str | None`，以 `Runtime(..., kb=source)` 注入。仅按本轮可见选项、角色、商品、物品和特性精确检索。组合项拆分后逐项核对，保留身份后缀。进程内顾问读取 `Query.knowledge`，Socket 顾问读取提示里的 `knowledge`。命中摘录将随这一轮的顾问请求发送，每条最多 240 字符，超出提示预算时优先去掉摘录。路径、整库与原始图片不发送。检索结果不增加任何动作权限。

## 先做只读联调

1. 在联调机器上运行下方脚本。它只检查本机既有 Edge 调试端口和顾问健康状态，分别报告结果。未运行或未配置时返回非零状态，不启动浏览器或监听服务。
2. 在已有的 1920×1080 Edge 游戏会话运行 `probe`。它不需要顾问 Socket，不发送输入、不打开详情、不写交易。连续读取三帧，画面不稳时最多尝试三轮。输出页面、节点、可见动作、商品数、选项数和知识命中数，不输出原始 OCR、截图或知识正文。探针仅核验当前可见信息，无法核实隐藏身份和实际点击回执。
3. Socket 就绪只代表宿主可用且没有待处理请求。通过后再运行 `readonly` 验证顾问往返。切换为 `execute` 会真实操作游戏。

```sh
M7A_ADVISOR_SOCKET=/path/to/advisor.sock uv run python scripts/check_advisor_runtime.py
M7A_GEMINI_ADVISOR=1 M7A_ADVISOR_MODE=probe uv run python -m tasks.weekly.currency_advisor currencywarstemp
```

离线可直接向 [probe](../../tasks/weekly/currency_advisor/probe.py) 注入返回游戏帧的 `capture` 和控制器，无需启动浏览器。

使用简体中文 PC 界面，连接已在运行的 Edge 云游戏。顾问端需要本机 Chrome 扩展、Native Messaging 宿主和当前用户拥有的 0600 Unix Socket。仓库不安装这些外部组件。保留原宿主的长度前缀、2 MiB 上限及 `advisor_health / advise / cancel` 约定。运行示例中的路径应替换为本机实际路径。

```sh
M7A_GEMINI_ADVISOR=1 M7A_ADVISOR_MODE=readonly M7A_ADVISOR_SOCKET=/path/to/advisor.sock uv run python -m tasks.weekly.currency_advisor currencywarstemp
```

在已关联 Notebook 的对话中使用 [advisor.txt](advisor.txt)，将解析后的对象交给 [advice.js](advice.js) 的 `validateAdvice(value, turn, allowed)`。从本次请求的 `state.allowed` 读取允许项，若宿主没有转发该字段，须在扩展侧提供与当前接入能力一致的列表。不传第三个参数仅支持买牌。浏览器侧校验通过后原样返回决策，Python 再核对当前盘面、资源和控制权。当前应用默认纯文本，截图及肖像不进入账本或提示。

## 隔离状态与恢复

仅执行及恢复需要同时设置 `M7A_ADVISOR_SCOPE` 和 `M7A_ADVISOR_MATCH`。SCOPE 为账号与游戏实例固定别名，MATCH 为整组固定别名。整局循环自动区分子局。续局、重试、对账必须沿用原值。换组时更换 MATCH，切换账号换 SCOPE。已记录开局意图时只能续对应存档，未决交易须先对账。当前依赖调用者提供这些标识，不能仅凭节点号识别账号或存档。不要通过换标识或删除文件解除锁定。

`M7A_ADVISOR_STATE` 指向专用持久化目录，默认在 M7A 数据目录的 `currency_advisor` 下。目录必须属于当前用户且权限为 0700，文件为 0600。使用本地磁盘上的真实路径，避免符号链接、网络盘、临时盘或共享目录。使用以下命令只读检查整局断点、交易列表及中断的换人。

```sh
uv run python -m tasks.weekly.currency_advisor.ledger inspect /absolute/path/to/state my-edge-account
```

进程内 `LocalAdvisor` 仍收到 `opening_goal` 回调，只提供开局预算建议，返回空 ops，ms 和 rg 填预算。

**执行会实际消耗游戏资源。** 确认只读联调通过、目标账号和存档正确后，才在单次命令中设置 `M7A_ADVISOR_MODE=execute`。不建议把开关写进全局环境。遇到未决记录时，保持当前对局和对应页面，改用以下恢复命令。恢复无需 Socket。默认对账时限为 60 秒，最多观察 16 次，仍受任务剩余时间限制。启用遥测时可用 `recover_poll` 查看每次观察的耗时和候选状态，以最终 `receipt` 和账本结果为准。

穿戴对账时，`gear_before` 和 `gear_now` 是目标位置的装备数，`item_delta` 是目标物品的背包数量变化。灰银框基础装备也参与计数。仅物品消失不足以解除交易锁，还需核对原角色和装备数。

```sh
M7A_GEMINI_ADVISOR=1 M7A_ADVISOR_MODE=recover \
M7A_ADVISOR_SCOPE=my-edge-account M7A_ADVISOR_MATCH=match-001 \
M7A_ADVISOR_STATE=/absolute/path/to/state uv run python -m tasks.weekly.currency_advisor currencywarstemp
```

- `planned` 尚未获准派发，重启后废弃。`attempted` 在派发前提交。崩溃遗留的 `attempted` 和 `unknown` 均阻止该实例的所有新交易。
- `verified` 需要画面发生相关变化，并连续两次确认业务结果。`no_effect` 需要明确未生效的证据。对于 `xp`，在同节点 `BOARD`/`BENCH_FULL` 页面下，若核心资源（金币、等级、经验、升级费用，且人口上限无冲突）经连续稳定观察完全未变；对于 `eq` 与 `craft`，在同节点 `BOARD → BOARD` 页面下，若核心资源（金币、等级、经验、人口上限无冲突）、背包物品计数（排除工具，且无扣料半生效）及目标角色身份/星级/装备数均完全未变（忽略无关槽位 `pieces` 抖动），经现场至少 4 次连续稳定读盘且满足最小等待窗口（恢复对账至少 3 次连续稳定读盘）后自动结案为 `no_effect` 并解锁，绝不自动重放，由下一轮顾问基于最新盘面重规划；半生效、读数缺失、人口上限冲突或页面变化仍保持 `unknown` 锁定。其他动作的超时或画面不动仍不自动判定为未生效。
- 重连后部署目标未识别时，先按金币、等级经验、人数和逐格占用确认移动轨迹，再用当前卡面上抬量及前后台透视校正核对备席肖像，并检查费用、站位、星级、装备与其他可能匹配的角色。换人第二笔核销后仍需整盘复核。若交易已核销但换人锁仍在，检查 `swap_identity_missing`、`swap_identity_conflict` 的槽位，不能重放第二步。
- 备席部署后若黑市主理人遮挡，recover 或 resume 对账可在两帧黑市的金币、等级、经验、备席占用变化与原记录相符、节点无冲突且关闭点为空白时，尝试一次面板关闭（navigation market_close，trigger=move_recover）。关闭不核销交易，仍须验证棋盘移动回执。不要重拖或手动购买。
- 移动上场后若奇兽花园遮住前台，`recover_poll` 可能显示 `garden_hidden`，此时保留锁。若页面已合法收起为 `PREP_COLLAPSED`，仅对无换人、BOARD 备席到前台、状态为 unknown 且同节点 GARDEN 回执的原记录进行只读对账。核对节点、金币、等级经验、全盘占用和部署人数、原位腾空、目标肖像、星级、费用及装备，连续两次一致才确认。恢复不会点击收起、自动选择或重放，不得强行解锁。
- 共舞中断时，`partial` 可表示只选中授权组合的一部分。重新授权后只补缺失的卡片。完整选中但无法确定是否已提交时保持锁定。
- 合成的 `partial` 表示已连续核对材料扣除和成品入包，穿戴尚未完成。当前计划停止，后续直接使用 `eq`，同一目标仍有成品可用时禁止再次扣料。
- 如果人工已核实一笔操作完全没有生效，可仅在本次恢复命令中附加 `M7A_ADVISOR_CONFIRMED_NO_EFFECT=交易编号`。仅当编号、原局和连续两次完整观测均匹配交易前的事实时才记为人工确认。证据不足时保持锁定。
- 两步换人在第一步前保留独立意图。第二步明确未发送或未生效，且原位、角色和临时位置仍可确认时，才补偿一次。只读对账仅观察布局。整局恢复时，若第一步已核实、第二步没有派发，且当前盘面完整匹配第一步回执，可回滚一次。身份、人数、余额或原位不符则保持锁定。切回原版前请先处理未决操作，原版不会访问顾问账本。

### 伴随奖励回执

以下是 S2 简体中文界面上已交叉核实的伴随收入。只在常规扣费无法解释余额时检查，要求同节点同页、两次连续且不同的画面摘要、相同动作证据和奖励提示。按原报价记录支出，在线整局停止当前计划并重新观察。奖励提示消失后不能凭余额等式补录成功。

| 场景 | 适用证据和限制 |
|---|---|
| 买经验同时触发节节高升 | 游戏投资策略「节节高升」说明每次升级给 1 金。须有同名提示、等级及人口上限各升一级、已部署人数不变、经验翻页、报价未变，余额按报价少扣 1 金。来源为 2026-12-27 游戏日志 22:00:01 投资页及 22:16:03–05 升级提示 |
| 付费刷新完成不死狼委托 | 仅适用于同屏显示「不死狼」「委托已完成」及 12 金奖励，本次刷新前后均无免费次数、五列商品全部换名、等级经验和报价一致、备席空格与可见占用相符且已识别角色无冲突。来源为同日日志 21:23:47–48 本局奇遇「刷新商店 10 次，金币×12」及 22:49:09–11 完成提示。不能泛化为每十次刷新固定返金 |
| 二手市场刷新奖励 | S2 官方配置「二手市场」说明刷新 20 次后获得 30 金和员工投影仪。仅在同帧有名称及独立的 30 数字、净变化等于 30 减报价、五列逐列换名、等级经验与备席核对通过时验收刷新。重启后提示已消失的旧交易，还需已验证的投资环境、对应任务组日志目录中含 tx 编号的原派发日志（同回合点击后两帧提示）、账本保存的交易后快照和两帧不同的新商店画面一致。没有推断自动刷新计数，也没有代替投影仪核验。 |

合成时严分光速螺旋桨与光速螺旋桨·特权。以太钻头和轮滑鞋的未确认特权预览可核对为未生效，不替顾问确认异名配方。若两件材料确实扣除、背包仅新增对应特权成品，记录 partial，按实际成品重新规划。依据为同日 21:37:13 的合成弹窗与 21:42:54 后的背包和穿戴记录。

## 如何替换组件

[MatchFlow](../../tasks/weekly/currency_advisor/match.py) 负责整局进度、决策次数、对账与周常补打。通过 `Driver` 提供页面和转场，通过 `RunJournal` 提供交易与整局断点，通过工厂按子局创建 `Runtime`。替换游戏端时参考 [EdgeMatch](../../tasks/weekly/currency_advisor/edge_match.py)，在离开整局结果页前调用 `on_result`，在实际开局或续局前调用 `before_start`。局内的感知与输入由独立的 [EdgeBackend](../../tasks/weekly/currency_advisor/adapter.py) 提供。入口装配见 [entry.py](../../tasks/weekly/currency_advisor/entry.py)。

组合入口为 [entry.py](../../tasks/weekly/currency_advisor/entry.py)，接口见 [ports.py](../../tasks/weekly/currency_advisor/ports.py)。核心模块不需要导入 M7A 配置、OCR 或浏览器。每个对局构建一个 `Runtime`，不在多个线程共享 SQLite 连接。

| 更换对象 | 最少需要提供的内容 |
| --- | --- |
| 本地策略 | `LocalAdvisor(choose)` 接收 Python 函数，每次传入完整快照，返回 V4 决策字典 |
| 外部顾问 | `Advisor.exchange(message, *, deadline, check)`。处理健康、决策、取消，等待时调用 check，使用单调时钟绝对截止时间 |
| 读取盘面 | `read() -> Snapshot`。返回新观察，显式提供 allowed、稳定商品版本、角色位置和可用空位。位置 F/R/B 分别表示前台、后台和备席，均从 1 开始。未确认的数值保持 None |
| 增加动作 | `Binding(send, receipt)`。send 只发一次，输入前复核身份并调用 check。确定未派发才可抛 NotSent。receipt 接受动作、交易前事实字典和当前快照，返回 verified、no_effect 或 unknown。合成可返回 partial，表示材料已扣除且成品已入包，穿戴尚未确认；不得重放原合成。不得在判定中产生输入 |
| 存储 | 实现 Journal，包括互斥写入、持久递增回合、未决交易、换人意图、上下文与历史。默认使用 [Ledger](../../tasks/weekly/currency_advisor/ledger.py) |
| 暂停和人工接管 | Control 提供 checkpoint、check_stop、is_paused、control_epoch。独立接管也可在运行线程调用 runtime.invalidate()。外部手动点鼠标不会自动产生接管事件 |
| 感知与图像 | 传入 kb、vision 或 redacted_image。默认不提供后两项。只允许明确请求或白名单识别失败时使用已脱敏图片，调用者负责在提供图片前完成脱敏 |
| 统计 | 传入 emit 回调，或启用 `M7A_ADVISOR_STATS=1`。只记录计数、动作、触发原因、错误类型、收发大小和时长。禁止输出密钥、原始截图、提示或回复 |

可选接口 `Continuation.advance(before, after, check)` 用于同节点内的页面续接。`Preparation.prepare(check)` 仅在执行模式进行有界详情查看，不改变游戏资源。`Restoration.restore(facts)` 恢复本地身份核对依据，不产生输入。未决交易恢复只读观察并对账，不调用顾问或重放输入。证据不足时保持锁定。

提示和账本不保存原始截图或肖像。外部顾问会收到必要的盘面文字数据，账本保存本地交易事实。启用图像接口前须自行完成脱敏。

### 接入 Python 策略

把下面的 `advisor` 传给 `Runtime` 或 `analyze` 即可离线开发决策逻辑，无需 Socket 和浏览器扩展。示例始终返回空计划，便于先检查读盘结果。

```python
from tasks.weekly.currency_advisor.provider import LocalAdvisor, Query


def choose(query: Query) -> dict:
    query.check()
    return {"t": query.turn, "ms": 0, "rg": 0, "ops": []}


advisor = LocalAdvisor(choose)
```

只读调试可以调用 `analyze(read_board, control, advisor=advisor)`，其中 `analyze` 来自 `tasks.weekly.currency_advisor.controller`。`read_board()` 每次返回新观察得到的 `Snapshot`。框架前后各读取一次，盘面变化就丢弃结果。此路径不需要账本或写入接口。

`Query` 提供 `snapshot`、场景、回合号、局内上下文副本和近期回执副本。策略只应从 `snapshot.allowed` 中选动作。字段或预算错误时框架最多重问一次，使用新回合号并通过 `correction` 给出原因。校验、执行和对账与外部顾问共用。进程内仅加载可信代码，长耗时策略须遵守单调时钟截止时间 `deadline`，在等待期间调用 `check()`。框架会丢弃迟到结果，无法强制中断阻塞的 Python 函数。

### 绑定游戏操作

下面示例把自定义的读盘函数和移动函数接到同一执行器。传入的 `read_board` 需要返回已确认姓名、星级、装备数、可部署区域、上场人数上限、当前人数和空位的快照。`send_move` 在输入前应实时检查。声明 `mv` 和 `swap` 即可复用双步换人。无需在移动函数内另发顾问请求或重试。

```python
from tasks.weekly.currency_advisor.backend import Binding, BoundBackend, move_receipt
from tasks.weekly.currency_advisor.controller import Runtime
from tasks.weekly.currency_advisor.ledger import Ledger


def process_node(directory, scope, match, read_board, send_move, advisor, control):
    backend = BoundBackend(read_board, {"mv": Binding(send_move, move_receipt)})
    with Ledger(directory, scope) as journal:
        runtime = Runtime(backend, advisor, control, journal, match)
        return runtime.step(scene="prep_plan")
```

- `Runtime.step()` 处理一轮，`drive(max_plans=N)` 在同节点且盘面确有变化时按需重新规划。每份计划独立授权，刷新后旧购物单立即作废。单节点接管默认一份，整局每节点默认 12 份。同一轮驱动共用一个时限。遇到停滞或未知页面保留现场。
- 长驻调用方可重复使用同一 Runtime。调用 `remember(result=..., summary=..., memo=...)` 持久化局内摘要和最近三场战果。
- 原子动作及字段见 [protocol.py](../../tasks/weekly/currency_advisor/protocol.py) 和 [advisor.txt](advisor.txt)。扩展新动作类型时同时更新协议、阶段顺序、预检、JS、共享样例和实际后端绑定。单纯替换已有动作的实现只需要更换 Binding。操作名称不能映射为任意方法名。
- `M7A_ADVISOR_DRAG_SECONDS` 可指定六个以逗号分隔的秒数，例如 `0.05,0.10,0.08,0.45,0.10,0.10`。依次控制到起点、按住、起拖、移动、终点停留、释放后稳定。只影响显式使用 EdgeInput.drag 的绑定。
- 知识库检查脚本也支持 `--events` 和 `--encounters`。实际文件缺失时脚本返回失败。

## 改动边界与验收依据

当前实现按 main 的整局、循环和周常调用链接入。V4 专用识别放在 [edge_perception.py](../../tasks/weekly/currency_advisor/edge_perception.py)，不覆盖原版 UI 的识别方法。上游已有文件只改动 `tasks/weekly/currency_wars.py`。独立启动、暂停代次和六段拖动分别在新增的 `launch.py`、`control.py` 和 `edge_input.py`。关闭开关时原任务不装配 V4 后端。

| 检查范围 | 离线验收 |
| --- | --- |
| 宿主通道和协议 | 临时 Unix Socket 分帧、权限、错误码、取消、迟到回复及 Python 与 JS 共享样例 |
| 感知和动作 | 模拟画面和合成像素，覆盖商店、备席、背包、光环及特殊事件。组合计划按实际页面对账，换货后不得误买 |
| 上下文与恢复 | 首轮全量、同节点增量、跨位面复用对话、断点重启、换人补偿、未决锁、周积分复查与暂停失效 |
| 外部接口 | 临时 Markdown 校验检索接口。实机仍需核对 OCR 区域、特殊边框、刷新额度、网络延迟和真实回执。未提供的外部资源不计入实机验收 |

## 离线验收

```sh
uv run python -m pytest tests/test_tasks/test_currency_advisor.py tests/test_tasks/test_advisor_*.py tests/test_module/test_advisor_input.py
uv run python -m pytest tests/test_tasks/test_advisor_launch.py -k v4_match
node --check tools/currency_advisor/advice.js
node --test tests/test_tools/currency_advisor.test.js
uv run python scripts/check_kb_health.py
```

另见 [Edge 动作和恢复测试](../../tests/test_tasks/test_advisor_edge.py)。测试使用临时本地 Socket、真实临时 SQLite 和模拟浏览器，覆盖完整入口、重启、半完成换人、去重、预算、旧帧与控制权。用例见 [执行链](../../tests/test_tasks/test_advisor_runtime.py) 与 [接入测试](../../tests/test_tasks/test_currency_advisor.py)。最后一条命令独立检查真实知识库，需要提供外部文件。
