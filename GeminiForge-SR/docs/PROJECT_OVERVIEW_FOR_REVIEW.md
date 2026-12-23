# M7A 主控 × Gemini Web 顾问项目技术说明（供外部架构评审）

> 本文档面向外部架构评审（如 GPT Review），梳理「崩坏：星穹铁道 · 货币战争 S2」自动化系统的最新架构、V3 节点合并计划、Gemini Notebook 持久化知识源、Magpie 无状态识图链路、P0–P2 实机修复、提示词精简与限额优化，以及当前待评审的核心架构问题。

## 1. 项目定位与核心目标

- **应用场景**：崩坏：星穹铁道「货币战争 S2」（类自走棋模式）云游戏端全自动对局。
- **核心分工**：
  - **March7thAssistant (M7A)** 作为**主控执行层**：负责云游戏画面 OCR/模板识别、鼠标点击、买牌/刷新/买经验、装备合成与穿戴、站位拖拽、战后开晶矿等高频事务操作，并在顾问不可用时提供完整原生兜底。
  - **Gemini Web（Notebook 对话页）** 作为**高层决策顾问**：负责开局羁绊倾向、节点级合并备战计划（买牌/刷店/买经验/站位与换人/合成与穿戴）、多选一弹层（投资环境/策略、武装箱、补给含免费刷新、遭遇、主角光环）与满席腾位卖卡等非固定套路决策。
- **知识库架构演进（Notebook 持久化知识源）**：
  - 从早期每局开场上传 `cw_knowledge.txt` 附件，升级为在 **Gemini Notebook** 中挂载持久化知识源（`starrail_cw_notebook_kb.md`，涵盖 S2 规则、角色站位/羁绊/费用表、全装备合成配方、增补机制及账号别名 `键山雏=开拓者`）。
  - 系统提示词 [extension/advisor.txt](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/extension/advisor.txt) 已精简至 **34 行**，实现零开场文件上传。
- **零外部付费推理成本设计**：
  - 主决策复用网页版 Gemini（通过专用浏览器扩展桥接，无需付费 API）；
  - 视觉补充通过本地 Magpie 调度免费 VLM 路由组（`group/ocr-free`）进行无状态单帧识图；实测 `opencode-zen-free/mimo-v2.6-flash-free` 会忽略 `reasoning_effort="none"` 导致空响应并回退传图，已验证 `opencode-zen-free/hy4-flash-free` 与 `opencode-zen/hy4-flash-free` 可稳定 0 思考 token 输出（单次约 2.7–5.1s）。
- **低侵入与补丁预算约束**：
  - M7A 核心调度文件 `March7thAssistant/tasks/weekly/currency_wars.py` 严格受限于 `DiffBudget.LIMIT = 160`（当前 **158 / 160**，与 [m7a_hooks.patch](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/patches/m7a_hooks.patch) 同步）；另对 `currency_wars_ui.py` 做了最小识别校准（选项卡片 X 轴从左到右排序、放宽装备格识别边框掩码）。未开启 `M7A_GEMINI_ADVISOR=1` 时保持 M7A 100% 原生行为。

## 2. 整体架构与数据流（V3 合并计划 + 自适应识图 + Notebook 顾问）

```mermaid
flowchart LR
    CG["云星铁 Edge (CDP 9222)\n带 M7A 启动标记"] <-->|"画面截图 / 鼠标点击拖拽"| M7A["March7thAssistant\ncurrency_wars.py / ui.py"]
    M7A -->|"薄入口调用"| THIN["m7a_advisor/thin.py\n(控制 / 预算 / 协议门控)"]
    THIN --> HOOKS["hooks.py + halo_advisor.py\n+ context.py (局内持久)"]
    HOOKS --> COORD["prep_coordinator.py\n(V3 计划编排与依赖校验)"]
    HOOKS --> IVIS["intent_vision.py\n(按意图缓存与跳过)"]
    IVIS -->|"需识图时: 遮罩 UID + 缩放"| VLM["vision_ocr.py\nMagpie (hy4-flash-free)"]
    VLM -->|"客观画面补充 (<=160字)"| CTX["context_builder.py\n(V2/V3 精简提示词)"]
    COORD --> CTX
    CTX -->|"纯文本 (image=None)"| SOCK["client.py -> advisor.sock\n(Unix Socket, 0600, <=60s)"]
    SOCK <-->|"Native Messaging"| BR["GeminiForge-SR bridge.py\n(Chrome for Testing CDP 9333)"]
    BR <-->|"content.js / draft_guard.js\nadvice.js / advisor.txt"| GEM["Gemini Notebook 对话页\n只返回严格 JSON"]
```

### 关键链路说明
1. **游戏侧（Edge CDP 9222）**：携带 `--march-7th-assistant-sr-cloud-game` 启动标记，沿用独立登录态；`heap_guard.py` 后台周期清理 Edge 控制台堆。
2. **自适应无状态识图（`intent_vision.py` + `vision_ocr.py`）**：
   - 按场景/意图与盘面指纹决定是否跳过或复用视觉缓存；需识图时遮罩左下角 UID、限宽 1600px 转 JPEG，调用 Magpie（`reasoning_effort="none"`）。
   - 提示词强约束 VLM **严禁输出策略建议**，仅回传客观画面事实及 `[未解锁图鉴]` 小黄书角标，输出裁剪至 `<=160` 字。
3. **纯文本决策与浏览器防卡死（`GeminiForge-SR`）**：
   - 默认纯文本（`image=None`）绕开网页端图片上传 `"Couldn't upload"` 卡死；若发生图片回退传图，`content.js` 具备 `uploadError()`、`clearFailedUploads()` 与 `advisor_stale_reset`（50s 复位）。
   - `draft_guard.js` 清理草稿框残留；`bridge.py` 已修复非 owner 短连接 `Session.release()` 误删活跃 `advisor.sock` 的严重断桥问题。

## 3. 三代决策协议与执行闭环（V1 -> V2 -> V3）

| 协议版本 | 适用场景 | 核心约束与候选语义 | 执行与防错机制 |
|---|---|---|---|
| **V1 (`[SR-ADV]`)** | `opening_goal`（开局定羁绊） | 返回 `primary_bonds`（≤3）、`avoid`、`reason` | 与预设或通用策略对接，记录 `本局目标`（供 1 位面过渡参考） |
| **V2 (`[SR-ADV2]`)** | `choice_pick`（投资/补给含免费刷新/武装箱/遭遇/主角光环 `Page.HALO`）、`roster_adjust`（`deploy` / `sell` / `equip` / `final_equip`） | 只能从本轮 `候选` 列表挑选合法 ID（`M*` / `SW*` / `S*` / `C*` / `E*`），按优先级排序，不动作回 `pick:[]` | 消除模型幻觉槽位与索引偏移；零候选与非生死线单散件本地短路 |
| **V3 (`[SR-ADV3]`)** | `prep_plan`（节点备战合并计划） | 单次规划有序 `steps`：`B1..B5`（买牌）、`X1` / `X_UP`（直达升级）、`D*` / `SW1..SW6`（站位/一步换人）、`C*` / `E*` / `CE*`（合成/穿戴/一步合成穿戴）、`R1` / `R_UNTIL`（有界刷新），附 `max_spend`、`reserve_gold`、`after` 依赖 | 固定规范阶段序 `买牌 -> 升级 -> 站位/换人 -> 合成/穿戴 -> 刷新`；前置步骤失败立即阻断依赖步骤；已下线 V3 内的 V2 `shop_decision` 冗余回退 |

### V3 核心动作语义与原子执行
- **一步换人 `SW`**：满人口（`used == capacity`）且备席存在空位中转格时，自动将「`field -> empty_bench` 再 `bench -> field`」封装为单个 `SW1..SW6` 候选（仅当备席卡严格强于场上卡且非核心/非光环误换时生成）。
- **直达升级 `X_UP`**：循环点击买经验直至升至目标等级或金币不足；每次点击通过 `thin.xp_up_should_continue` 与 `currency_wars.py::_buy_exp` 校验金币/经验变化，杜绝半途静默退出；若 `X_UP` 失败，立即阻断所有 `after: ["X_UP"]` 的 `R1` / `R_UNTIL`。
- **一步合成穿戴 `CE`**：在 `prep_plan` 中直接生成 `CE1=合成X并给Y(slot,已装k/3)穿戴[i1,i2]`，一步完成合成并穿戴，省去后续独立 `roster_adjust.equip` 交互。

## 4. 核心子系统与模块清单

### 4.1 `m7a_advisor/`（29 个运行模块，按职责分组）

| 分组 | 模块 | 核心职责 |
|---|---|---|
| **接入与编排** | `thin.py`、`hooks.py`、`__init__.py` | M7A 薄入口路由、全局开关与预算门控、截图/状态适配、节流缓存、协议选择 |
| | `prep_coordinator.py`、`prep_plan.py` | V3 合并计划生成、拓扑序与阶段序校验、依赖阻断、计划内步骤复用（`serve_deploy_from_plan`） |
| | `halo_advisor.py` | 主角光环（`Page.HALO` 选牌与免费刷新）及补给阶段 0 金免费刷新委托 |
| **快照、候选与提示词** | `snapshot.py`、`candidates.py` | 无损棋盘/背包/商店/选项快照（区分空/禁用/未知/未观测）与合法候选 ID 构造 |
| | `context.py` | `MatchContext` 持久化敌人词条、已生效投资环境/策略、当前主角光环、按节点过期的 `high_value_drops` 及静态 `role_cost` / `role_bonds` 表 |
| | `context_builder.py`、`schemas.py` | V1/V2/V3 分场景裁剪提示词拼装与严格 JSON 结构校验 |
| **装备与防抖** | `equip_authority.py`、`equip_overflow.py`、`final_equip.py`、`local_equip.py` | 背包 `rev` 实例级绑定、装备溢出处理、终局 `final_equip` 决策边界、本地配方解析 |
| | `exp_bench.py`、`econ_oscillation.py`、`policy.py` | 买经验/备席边界控制、防同节点卖后再买回与跨计划站位来回震荡、策略阈值 |
| **视觉、缓存与可靠性** | `intent_vision.py`、`vision_ocr.py`、`ocr_metrics.py` | 自适应识图跳过/缓存、Magpie 无状态识图、OCR 命中与耗时统计 |
| | `cache.py`、`health.py`、`health_gate.py`、`rail_recovery.py`、`control.py` | Scoped 动作缓存、健康度门控、异常轨道恢复、运行时状态机控制 |
| | `receipts.py`、`stats.py`、`fallback.py`、`client.py`、`heap_guard.py` | 动作回执追踪、`advisor_stats.json` 实时落盘、回退归因、Unix Socket 通信、Edge 堆清理 |

### 4.2 `GeminiForge-SR/`（浏览器桥接与扩展）
- [bridge.py](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/bridge.py)：Native Messaging 宿主机桥接，维护 `advisor.sock` 单一所有权。
- [extension/content.js](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/extension/content.js)、[extension/draft_guard.js](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/extension/draft_guard.js)、[extension/advice.js](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/extension/advice.js)：页面注入、草稿防残留清理、JSON 提取校验与超时复位。
- [extension/advisor.txt](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/extension/advisor.txt)：34 行精简版系统提示词（配合 Notebook 知识源）。
- [patches/m7a_hooks.patch](file:///Volumes/MX5002T/data/Documents/starrail/GeminiForge-SR/patches/m7a_hooks.patch)、`report_advisor.sh`、`start_advisor.sh`：M7A 同步补丁、统计报表与启停脚本。

## 5. 近期关键修复与提示词/限额优化

### 5.1 P0–P2 实机复盘修复清单
- **P0 执行器闭环**：修复 `X_UP` 半途静默中断；强制 `prep_plan` 规范阶段序并实现 `after` 前置失败阻断；修复 `overflow` 未按 `pick` 顺序出售且在生成 `S*` 时直接过滤带装角色。
- **P1 状态与 UI 校准**：修复升级加人口后 `serve_deploy_from_plan` 漏发上阵候选（记录 `planned_capacity` 并在空人口时兜底生成）；`_open_detail` 要求 `before_click`、`_close_detail` 要求连续 2 帧棋盘以防前台详情串台；选项卡片按 X 坐标排序消除 `choice_pick` 索引偏移；放宽装备格边框掩码并用静态表补全角色费用与羁绊。
- **P2 剪枝与接管**：零候选及非生死线单散件本地短路；新增一步 `CE` 合成穿戴；主角光环与补给 0 金免费刷新接入顾问决策。

### 5.2 最新提示词精简与 Gemini 5 小时限额优化
针对网页版 Gemini 5 小时限额受 **请求轮数 × 累计对话长度** 驱动的特点，已完成以下精简（全部位于 `m7a_advisor/`）：
1. **满人口候选剪枝**：`used >= capacity` 时不再生成无意义的 `下场到备席` 候选；`SW*` 上限 6 条。
2. **高价值掉落按节点过期**：`get_high_value_drops(cur_node)` 仅在掉落当节点提醒一次，不再跨十几轮重复广播。
3. **角色行去默认值**：`_unit_text` 省略默认 `双栖` 与 `装0/3`（仅在 `仅前`/`仅后` 或 `装1/3`+ 时输出）。
4. **紧凑 JSON 尾注**：将每轮 110–180 字完整 JSON 样例压缩为单行 `仅回单JSON(v2/v3,...)`。
5. **V2 按意图裁剪无关区块**：`deploy` 省略商店/背包；`sell` 仅保留备席/羁绊/`S*`（省略场上/商店/背包/VLM）；`equip` 省略商店/备席/VLM；`choice_pick` 省略商店/备席/掉落；`hp <= 40` 时自动省去 `本局目标`。
6. **V3 商店去重与 VLM 裁剪**：存在 `B1..` 买牌候选时省略重复 `商店：` 行；`vision` 截断收紧至 `160` 字。

**典型中盘 2-4（7 场上 / 4 备席 / 5 商店 / 3 背包）实测字符数降幅**：
- `V3 prep_plan`：约 `1,916` 字 → **821 字（-57%）**
- `V2 deploy`：约 `1,399` 字 → **752 字（-46%）**

## 6. 当前验证状态与测试覆盖

- **`m7a_advisor/tests`**：**654 项全部通过（OK）**，覆盖 `DiffBudget`（`158 / 160` <= `160`）、`test_prompt_slimming.py`、`test_p0_p2_fixes.py`、`test_swap_xup_runtil.py`、`test_persistent_context_drops.py`、`test_halo_advisor.py`、`test_v3_coordinator_e2e.py` 等。
- **`GeminiForge-SR/tests`**：最近一次验证通过 Python 43 项 + JS 55 项（含 `advice_test.js`、`advisor_wiring_test.js`、`draft_guard_test.js`）。
- **待实机整局验收**：最新「提示词精简 + 满人口剪枝 + `hy4-flash-free` VLM」组合已通过全部离线单测，待 Gemini 网页版 5 小时额度恢复后进行整局实机验证。

## 7. 待外部 GPT 评审的关键问题

1. **Gemini Web 5 小时限额与长会话二次方上下文成本**：单轮提示词已压至 ~750–820 字，但在单局 25–35 轮对话下，同一 Notebook 会话末尾仍需重复读取前序所有轮次。**是否值得在进入 2-1 / 3-1 位面时自动无感新开 Notebook 会话，并注入一份极简局势摘要？**
2. **V3 `prep_plan` 与多轮刷新的循环收敛性**：在 2-7 / 3-7 残血大搜场景下，`R_UNTIL` 与刷新后重规划 `prep_plan` 之间如何设置最合理的终止与防死循环边界，既不漏掉关键升星也不在低概率下空耗轮次与金币？
3. **`currency_wars.py` Diff 预算逼近上限（158 / 160）**：后续若需新增底层执行能力（如更精准的装备槽识别、特殊事件节点拦截），在不动主文件或极小改动的前提下，**如何进一步将逻辑与状态判定下沉到 `m7a_advisor/thin.py`？**
4. **Magpie 免费 VLM 与本地 OCR 的最小必要分工**：当前已按意图做视觉缓存/跳过，**哪些场景可完全信任本地 OCR + 静态表（零 VLM 调用），哪些场景（如未解锁图鉴小黄书角标、复杂投资策略/敌人词条）必须保留 VLM？**
5. **多步原子执行的回执校验（`SW` 两步换人、`CE` 合成穿戴）**：在云游戏画面延迟或偶发掉帧时，如何设计更稳健的盘面确认与重试边界，进一步降低 `item_left_bag` 等未知回执占比？
