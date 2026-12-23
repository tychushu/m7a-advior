# M7A 云游戏悬浮工具栏冲突修复与 P0～P2 生产生效修正清单

> **生成时间**：2026-12-17 22:55（美东）  
> **依据**：Codex 最新实局排查（3-1 停机现场）+ 仓库源码逐行核对。  
> **范围**：仅覆盖 P0～P2.1 的生产生效修复（不含对话轮换 P2.2 与 P3）。

---

## 一、故障现场与已核实事实

- **对局进度**：2-7 首领战胜，**100 血、10 连胜**进入第三位面 3-1（Lv.9、10/10 满编、54 金）；M7A 于 `22:32:09` 因持续无法识别页面、ESC 恢复失败而自动停止（游戏现场仍保留）。
- **顾问表现**：接管段共 6 次调用（阵容 5、商店 1），视觉 6/6 成功、顾问 6/6 接受、0 回退（平均 12.26s），购买丹恒·饮月成功；故障点在**游戏界面识别与恢复层**，不在顾问通信。
- **关键证据**：
  - 错误截图：`March7thAssistant/userdata/logs/screenshots/error_2026-12-17_22-32-09_347905.png`
  - 运行日志：`March7thAssistant/userdata/logs/runs/20261217-222154-4b85.log`
  - 统计文件：`~/Library/Application Support/GeminiForge-SR/logs/advisor_stats.json`
- **已确认事实 vs 待复现归因**：
  - **已确认**：截图显示云游戏左上角悬浮工具栏展开，直接遮挡 `BOARD_STAGE = (226, 25, 558, 122)`（节点号与「备战阶段」文字），同时右侧角色详情面板未关闭；而 `currency_wars_ui.py#L848` 的详情识别强依赖 `self.stage and self.find("备战阶段", area=BOARD_STAGE)`，导致整屏连续被判为未知页面。
  - **高度可疑（待实机复现）**：`currency_wars.py` 多处将 `(12, 12)` 作为空白点击/停靠坐标，恰好落在云游戏左上角悬浮球/工具栏触发区。

---

## 二、P0-1 · 彻底解决 `(12, 12)` 与云游戏悬浮工具栏冲突

### 1. 必须替换的 5 处鼠标坐标（`March7thAssistant/tasks/weekly/currency_wars.py`）
| 行号 | 上下文 | 现有写法 | 风险 |
|---:|---|---|---|
| `L84` | `POINTER_REST` | `POINTER_REST = (12, 12)` | 拖拽结束后鼠标停靠左上角，易悬停/触发悬浮球 |
| `L1673` | `_close_detail()` | `lambda f: (12, 12)` | 关闭角色详情时直接点进左上角工具栏区 |
| `L2187` | `_close_shop()` | `((12, 12),) if closes < 2 else ()` | 商店/黑市兜底关闭点击左上角 |
| `L3424` | 装备关闭 | `lambda f: (12, 12)` | 关闭装备面板点击左上角 |
| `L7068` | 备战弹层/开拓商店关闭 | `lambda f: (12, 12)` | 关闭备战覆盖层点击左上角 |

### 2. 严禁误改的 7 处同值参数（图像缩放尺寸，非鼠标坐标）
以下 `cv2.resize(..., (12, 12))` 为**肖像缩略图对比分辨率**，**禁止全局替换**：
- `currency_wars.py`：`L1447`、`L1507`、`L1542`、`L1566`、`L1603`、`L1744`、`L1828`、`L1829`。

### 3. 具体修复方案
1. **统一安全空白区坐标**：在 `currency_wars.py` 定义安全空白点（例如中上空白区或避开左上角悬浮球/顶部资源栏/底部商店与备席的安全点，如 `(960, 48)` 或在云游戏模式下由实时无控件区域选取），替换上述 5 处 `(12, 12)`。
2. **悬浮工具栏遮挡检测与自动收起**：当 `BOARD_STAGE` 不可见但棋盘/商店/详情特征元素可见时，先尝试点击安全空白区或再次点击收起左上角悬浮工具栏，再重新判定页面。
3. **角色详情独立判据（`currency_wars_ui.py`）**：补充不依赖 `BOARD_STAGE` 文本可见的详情页判据（如右侧详情面板特有按钮/出售按钮/关闭特征），避免左上角被临时遮挡时误判为未知页面。
4. **补丁预算控制**：`currency_wars.py` 当前 diff 为 `+121/-19`（合计 **140 行**，上限 150 行，仅余 10 行）。将坐标选择/遮挡辅助逻辑优先放在外置辅助或精简复用统一常量，改完同步更新 `GeminiForge-SR/patches/m7a_hooks.patch`（若改动 `currency_wars_ui.py` 需单独说明）。

---

## 三、P0-2 ～ P1 · 已开发功能未在生产链路生效的 3 处缺口

当前 `advisor_stats.json` 的 `effective_config` 证明代码已升级，但默认仍在兼容态运行：
```json
{"protocol": "v1", "policy": "compatible", "vision_policy": "existing", "cache_policy": "legacy", "equip_policy": "priority"}
```
且存在 **3 处生产接入缺口**（即便打开对应开关也会失效或降级）：

### 缺口 1（P0）：动作账本未闭环，`actions` 全为 0
- **现状**：`thin.record_action_outcome()` 已实现但**未被 M7A 生产执行点调用**，且最后一次购买（`22:30:56`）后未触发 `stats.flush()`，导致 `planned / attempted / verified / no_effect / unknown` 全为 0，无法核算真实执行率。
- **修复**：在 `currency_wars.py` 真实执行与结果核对边界接入 `record_action_outcome()`（可合并进轻量回执钩子以省 diff 行数），并在动作终态及异常退出前执行 `flush()`：
  - **移动**：`_next_deployment` 发出前 `attempted`，成功换位 `verified`，未变化 `no_effect`，异常/断连 `unknown`。
  - **买牌 / 刷店 / 买经验**：确认扣费与货架/经验变化记 `verified`，未确认扣费暂缓记 `no_effect` 或 `unknown`。
  - **出售 / 配装 / 多选一**：确认消失/装备更新/转场记 `verified`，详情停滞（「已尝试 0 次」）记 `no_effect` 而非已发出售。

### 缺口 2（P0）：V2 协议在生产调用处会触发 `v2_without_candidates` 自动降级
- **现状**：`m7a_advisor/__init__.py` 支持 `protocol="v2"`，但若 `candidates=None` 会主动降级回 `v1`（`degraded_reason = "v2_without_candidates"`）；目前 `hooks.py` 的 `choose_purchase` / `choose_roster` / `choose_choice` 尚未在生产调用时构建并传入 `candidates`。
- **修复**：在 `hooks.py` 接入 `candidates.build_deploy_candidates`（传入真实 `strategy.can_move`）、`build_shop_candidates`、`build_choice_candidates`，当 `protocol_mode() == "v2"` 时将 `candidates` 与 `intent`/`tag` 传入 `advise()`，确保出站包真正携带候选 ID 且无静默降级。

### 缺口 3（P1）：`RecipeStabilityTracker` 未接入 `_equip_team` 执行循环
- **现状**：`MatchContext.recipes` 已实例化，但 2-7 实局中花火仍连续出现 3 次「装备配方未稳定」（每次约 12 秒）。
- **修复**：在 `_equip_team`（`currency_wars.py#L2857`）配装配方不稳定分支接入 `ctx.recipes`（通过 `thin` 轻量助手），同一 `(board_rev, recipe_key)` 最多额外观察 2 次，第 3 次触发本棋盘冷却，直接跳过继续检查其他无冲突装备。

### 灰度启用顺序（修复上述缺口后按 §6.2 阶梯开启）
1. **基线**：先不改开关跑 1 局，确认 `(12, 12)` 工具栏遮挡消失且 `actions.planned / attempted / verified / no_effect` 账本不再全为 0。
2. **视觉**：`M7A_ADVISOR_VISION_POLICY=adaptive`（验证 `skipped` 与 `missing_fields` 触发合理）。
3. **协议**：`M7A_ADVISOR_PROTOCOL=v2`（确认出站含候选 ID、无 `v2_without_candidates` 降级）。
4. **缓存**：`M7A_ADVISOR_CACHE_POLICY=scoped`（确认 `cache_hits > 0` 与 `roster_adjust` 降频）。
5. **配装与策略**：`M7A_ADVISOR_EQUIP_POLICY=exact` → `M7A_ADVISOR_POLICY=shadow` → `independent`。

---

## 四、验收标准与离线门禁

### 1. 新增回归用例要求
- **坐标安全测试**：静态/AST 检查 `currency_wars.py` 中所有点击/停靠路径不再出现 `(12, 12)`，同时断言 7 处 `cv2.resize(..., (12, 12))` 保留完好。
- **遮挡恢复回放**：构造 `BOARD_STAGE` 被遮挡但详情/棋盘特征存在的帧，验证不触发连续未知页面停机。
- **账本与 V2 贯通测试**：真实 `CurrencyWars` 入口回放中，产生 `planned -> attempted -> verified/no_effect` 完整事件并 `flush`；开启 `M7A_ADVISOR_PROTOCOL=v2` 时出站含候选 ID、无 `v2_without_candidates` 降级。
- **配方冷却回放**：模拟同一棋盘连续 3 次配方未稳定，第 3 次进入冷却并继续后续装备检查。

### 2. 全量离线门禁（星铁根目录执行）
```sh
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
```
