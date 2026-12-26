# V4 感知识别与执行可靠性专项重构说明

## 1. 基线指标（基于 `ledger.sqlite3` 全量 404 笔真实交易）

| 指标 | 重构前基线 | 说明 |
|---|---:|---|
| 历史真实交易总数 | 404 | `v4-live-01`（266 笔）+ `v4-live-02`（138 笔） |
| 阻塞/恢复事件数 | 46 | **11.39 次 / 百笔交易**（`v4-live-01`: 12.0，`v4-live-02`: 10.1） |
| 错误交易率 | **0.00%** | 0 / 404 笔误核销 |
| 阻塞按动作分布 | `mv`: 17, `eq`: 6, `craft`: 6, `pick`: 6, `xp`: 5, `b`: 3, `rf`: 2, `fight`: 1 | 局部感知与全量快照耦合为主因 |
| 阻塞按页面分布 | `BOARD`: 36, `SHOP`: 5, `CHOICE`: 2, `DRAGON_BOND`: 1, `GARDEN`: 1, `RANGER`: 1 | `SHOP` 侧主要为单列 OCR 异常与特殊物品 |

## 2. 架构设计（保留 Gemini 战略决策权、账本、锁与人工接管）

```mermaid
flowchart LR
    A["DECISION PATH\nEdgeReader (3-frame strict)"] --> B["Gemini Advisor\n(Strategic Decisions Only)"]
    B --> C["Executor._step()\n(Ledger Lock + Pre-check)"]
    C --> D["Tier 1: ReceiptReader\n(1-frame scoped read,\nUNKNOWN vs empty)"]
    D --> E["ImpactScope Projection\n(ignore out-of-scope flicker)"]
    E --> F["Tier 2: 2-Frame Corroboration\n(identical projection x2)"]
    F -->|verified| G["Ledger Commit\n(verified)"]
    F -->|eq/craft gear unknown\nlive only| H["Tier 3: Detail Panel Fallback\n(read-only inspect_item_receipt)"]
    H -->|verified| G
    F -->|still unknown| I["Tier 4: Optional ReceiptVLM\n(disabled by default,\ncannot bypass invariants)"]
    I -->|still unknown| J["Preserve Lock\n(Manual / Recover)"]
```

### 2.1 字段级未知状态（`observation.py`）
- 引入 `UNKNOWN` 单例哨兵与 `FieldValue(status, value, reason)`，明确区分「确认空值（`empty` / `0` / `()`）」与「无法确认（`unknown`）」。
- `ShopSlotState(column, status, card, reason)` 将商店 5 列逐列标注为 `card` / `empty` / `unknown`，严禁把读取失败的列静音丢弃或误认为售空。
- `PartialObservation` 仅用于回执核验路径，携带 `unknown_fields`、`shop_slots`、`frame_digest` 与 `tier`；局部回执快照始终设置 `allowed=()`，绝不流向 Gemini 作为可执行决策快照。

### 2.2 动作影响范围（`IMPACT_SCOPES` & `receipt_projection`）
- 为全部 13 种动作声明 `required` 与 `ignored` 字段集合。
- `_observe()` 在 `ReceiptReader` 路径下仅对 `receipt_projection(op, before, obs)` 做双帧一致性比对：
  - `xp` 忽略 `hp`、`traits`、`pieces`、`enemy_affixes` 抖动；
  - `eq`/`craft` 仅绑定目标角色与背包库存；
  - `b`/`rf` 仅绑定商店目标列、其余列占用不变性与精确扣费。
- 任何**范围内**关键字段变化都会立即改变投影，阻止误核销。

### 2.3 决策快照与回执读取解耦（`receipt_reader.py` + `adapter.py`）
- **决策路径**：继续使用 `EdgeReader`（3 帧全量多帧投票），确保 Gemini 决策所依赖的全局状态严格一致。
- **回执路径**：新增 `EdgeBackend.read_receipt(op, before)`，单帧抓图（省去 3× 冗余整屏 OCR），并在 `SHOP` 单列不可读时退化为 `PartialObservation` 供 `verify_scoped_shop_receipt()` 严格核验。
- **R9s `tx404` 特殊箱子原地刷新**：在 `backend.economic_receipt()` 与 `verify_scoped_shop_receipt()` 中同步支持特殊商店物品（如 `阿哈·简易武装箱`）购买后：同节点、精确扣费、目标列原地替换为新商品、其余列未变/未误买，且备席空位严格减少 1 格。

### 2.4 分级识别流程（Tier 1–4）
1. **Tier 1（本地单帧局部读取）**：`ReceiptReader.read_receipt()`，输出 `PartialObservation` 与字段级 `unknown_fields`。
2. **Tier 2（多帧影响范围复核）**：`Executor._observe()` 要求连续 2 帧 `receipt_projection` 一致且满足动作硬性不变量。
3. **Tier 3（独立详情证据）**：仅在线执行（`recovery_stage is None`）且 `eq`/`craft` 连续 3 帧确认扣料但被动装备角标不可读时，只读打开并关闭一次目标详情面板核对真实件数（`recover` 始终保持零点击）。
4. **Tier 4（可选 VLM 辅助接口）**：预留 `ReceiptVLM` 协议与 `EdgeBackend.vlm` 挂载点（默认关闭）；仅做辅助核验，不得绕过硬性资源/背包/节点不变量，不得直接清锁。

## 3. 本地星级与装备数量分类模型可行性评估

### 3.1 真实数据集统计（85 张 12-25～12-26 实机截图，859 个占用槽位）
| 维度 | 分布明细 |
|---|---|
| 区域分布 | `front`: 207，`back`: 273，`bench`: 379 |
| 星级分布（`card_stars`） | `1★`: 510，`2★`: 264，`3★`: **19**，`None`: 66 |
| 装备数分布（`card_equipment`） | `0`: 469，`1`: 317，`2`: 41，`3`: 32，`None`: **0** |

### 3.2 本机运行时与推理延迟基准（macOS arm64 CPU）
| 方案 | 可用性 | 单槽平均耗时 | 备注 |
|---|---|---:|---|
| 现有星级启发式 | 已部署 | **0.134 ms** | 12-25～12-26 样本中 66 个 `None`（含未开启武装箱/暗化帧） |
| 现有装备启发式 | 已部署 | **1.773 ms** | P0 放宽后 859 槽位 **0 个 `None`** |
| Tiny MLP 代理（`48×24×3 → 16 → 4`，CPU） | `onnxruntime` / `openvino` 已安装 | **0.146 ms** | 无 `torch` / `sklearn` / `scipy`，训练需离线环境导出 ONNX |

### 3.3 风险与推荐路线
- **主要风险**：
  1. **严重类别不平衡**：当前 `3★` 仅 **19** 例、`2/3 件装备` 仅 `41 / 32` 例，直接训练端到端黑盒分类器极易过拟合背景光晕和角色肖像。
  2. **域偏移**：新赛季特效、护盾光晕、武装箱/叠层暗化会显著漂移 RGB 分布。
  3. **不可解释误判风险**：无置信度门槛的分类器一旦把 `2★` 误判为 `3★` 或把 `2` 件误判为 `3` 件，会引入错误交易。
- **推荐架构（渐进式混合方案）**：
  1. 维持**现有启发式为主路径**（零额外误报、零模型维护成本）。
  2. **前置采集**：在执行端自动按 `(zone, stars/gear)` 落盘脱敏裁剪图（尤其是 `3★`、多件特权/叠加层数装备），目标每类 `>= 500` 张标注样本并经独立详情面板自动打标（弱监督零人工成本）。
  3. **置信度门控兜底**：在离线训练环境导出轻量级 ONNX CNN（`< 200 KB`），仅通过 `onnxruntime` CPU 在启发式返回 `None` 时作为候选兜底（且要求温度缩放后置信度 `>= 0.98` + 双帧一致），否则回落 Tier 3 详情面板。

## 4. 验收目标（持续实机跟踪）
- **连续无人干预运行能力**：单局 `1-1 → 3-7` 无需人工清锁或重启；
- **每百笔交易阻塞次数**：从基线 **11.39 次 / 百笔** 降至 **`< 2.0 次 / 百笔`**；
- **错误交易率**：严格保持 **`0.00%`**（所有负样本回放与实机校验必须为 0 误核销）。
