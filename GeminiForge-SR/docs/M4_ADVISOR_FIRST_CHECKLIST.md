# M4 顾问全权决策改造清单（交 Hermes 执行）

> 状态（2026-12-16 23:35）：六项均已落地，`m7a_advisor/tests` 113 / `GeminiForge-SR/tests` 38 / 根目录 43 通过；
> 说明与偏差（`default` 策略路径未接线，配置仍用 `s2_anaxa_high`）见 `../reports/verification.md` 末节。

> **目标**：将「货币战争」的全部策略决策权（开局目标、买牌/刷新/买经验、多选一、布阵/卖卡/配装）彻底交给网页版 Gemini 顾问；M7A 仅负责视觉识别、点击/拖动执行、战斗推进、战后开启晶矿/武装箱及异常恢复。仅在顾问未连接、超时或返回非法动作时，才允许走 M7A 原生兜底。

---

## 一、核心修改清单（6 项）

### 1. 解除预设阵容与核心配装锁（彻底摆脱那刻夏等预设干扰）
- **位置**：
  - `March7thAssistant/tasks/weekly/currency_wars.py`：
    - `_set_strategy_for_mode()`（L7251–L7268）
    - `_equipment_waiting()`（L2669–L2680）
    - `_shop()`（L2323–L2332）
- **现状问题**：
  - 启用预设策略（如 `s2_anaxa_high`）时，`self.equipment_focus` 会锁死非核心角色的配装，只要核心没穿满 3 件，背包里的装备就一直囤着不穿。
  - 若把配置改成 `currencywars_strategy: default`（无预设配队），M7A 又会跳过 `_adv_shop_purchase()` 和 `choose_lineup()`。
- **改法**：
  1. 在 `_equipment_waiting()` 开头加：`if _adv() is not None: return None`（或启用顾问时置 `self.equipment_focus = None`），允许所有上阵角色积极穿装备。
  2. 在 `_shop()` L2323：`if self.default_strategy and _adv() is None:` 才走 `default_front_offer`；只要 `_adv() is not None`，无论是否 `default_strategy` 都先问 `_adv_shop_purchase()`。
  3. 推荐配置 `currencywars_strategy: default` 跑顾问主导局（此时 `self.lineup` 为 `None`，没有任何预设阵容模板干扰买牌、布阵和卖卡；`opening_goal` 仍可触发一次用于向 Gemini 明确本局羁绊目标，不强制改 `self.lineup`）。

---

### 2. 打通积极配装链路并修掉 `@staticmethod` Bug
- **位置**：
  - `March7thAssistant/tasks/weekly/currency_wars.py`：`_equip_board()`（L2641–L2667）、`_equip_team()`（L2869、L2886）、`_a820_visible_equipment()`（L3094–L3099）
  - `m7a_advisor/hooks.py`：`choose_roster()`（L396–L419）、`filter_equipment()`（L442–L463）
- **现状问题**：
  - `_a820_visible_equipment()` 是 `@staticmethod`，L3099 调用 `self._adv_equipment_order(...)` 在 A820 模式下会报 `NameError`。
  - 标准博弈走 `_equip_team()`（L2869/L2886）或 `_equip_board()`（`default_strategy` 时 L2654–L2667），这两处目前都没走顾问排序；且 `choose_roster()` 没把当前背包装备传给 Gemini。
- **改法**：
  1. 修掉 `_a820_visible_equipment()` 的 `self` 问题：改为直接传 `self._adv_equipment_order` 或去掉 `@staticmethod`（同步检查 L3095 所有调用点）。
  2. 在 `_equip_team()` 的 L2869 与 L2886 将 `equipment_order(...)` 替换为 `self._adv_equipment_order(...)`；在 `default_strategy` 的 `_equip_board()` L2655 中，若顾问 `choose_roster(board)` 给出了 `equips` 目标槽位，优先把这些槽位排在 `deployed` 前面尝试配装（仍按星级/费用兜底）。
  3. 在 `m7a_advisor/hooks.py` 的 `choose_roster()` 中，允许传入可选 `inventory`（从 `frame.inventory_equipment()` 提取的名称列表，放入 `state["extra"]`），让 Gemini 知道背包里有哪些散件/成品并给出 `equips`。

---

### 3. 商店决策闭环：真正执行 `roll`（刷新）与 `buy_xp`（买经验）
- **位置**：
  - `March7thAssistant/tasks/weekly/currency_wars.py`：`_shop()`（L2411–L2435）、`_shop_needs_visit()`（L2279–L2295）、`_can_buy_exp()` / 买经验分支（L4287）
  - `m7a_advisor/hooks.py`：`choose_purchase()`（L241–L268）、新增 `shop_flag()` / `clear_shop_memo()`
- **现状问题**：
  - 目前 `_adv_shop_purchase()` 收到 `roll: true` 或 `buy_xp: true` 时只打印日志，M7A 仍按 `strategy.should_refresh()` 和原生经验阈值决定是否刷新/升级；在 `default_strategy` 下甚至直接禁止付费刷新（L2412–L2414）。
- **改法**：
  1. **刷新（`roll`）**：在 `_shop()` L2411–L2430，若 `_adv() is not None` 且本节点最近一次 `choose_purchase` 返回 `roll=True`：
     - 只要 `price is not None and shop_board.gold is not None and shop_board.gold >= price` 且本节点顾问主动刷新次数 `< 3`（防无限刷空经济），直接执行 `_refresh_shop()`；
     - 刷新成功后**清除当前节点的 shop memo**，下一轮循环重新向 Gemini 询问新商店的 5 张牌；若顾问 `roll=False` 则直接 `break` 关店。
  2. **买经验（`buy_xp`）**：在准备阶段经验检查处（L4287 `_can_buy_exp`），若顾问 `shop_decision` 返回 `buy_xp=True` 且金币够 `price`、等级未满，则允许触发 `_buy_exp()`（同样受单节点上限保护）。
  3. **访问商店**：`_shop_needs_visit()` 在 `_adv() is not None` 时不因 `default_strategy` 跳过商店。

---

### 4. 满席/腾位卖卡接入 `sell_slots()`
- **位置**：
  - `March7thAssistant/tasks/weekly/currency_wars.py`：`_free_reward_slot()`（L1960–L1973）、`_recover_overflow_board()`（L1975–L1995）
- **现状问题**：
  - `m7a_advisor/hooks.py` 已实现 `sell_slots()`，但 `currency_wars.py` 未调用，满席时 M7A 按预设/默认星级费用排序卖卡，可能卖掉顾问刻意留着凑羁绊的卡。
- **改法**：
  - 在 `_free_reward_slot()` 挑选 `saleable` 与 `_recover_overflow_board()` 排序 `candidates` 时，若 `_adv() is not None`，先取 `adv.choose_roster(board)` 的 `sell_slots(board, decision)`，把顾问指定要卖且可安全出售的槽位排在最前面；顾问未指定或不可卖时再走原生排序兜底。

---

### 5. 站位部署尊重顾问「不移动」决策 + 降低 `roster_adjust` 频次
- **位置**：
  - `m7a_advisor/hooks.py`：`_roster_key()`（L43–L54）、`resolve_moves()`（L421–L439）
  - `March7thAssistant/tasks/weekly/currency_wars.py`：`_adv_deployment()`（L7229–L7239）
- **现状问题**：
  1. 当顾问认为当前阵型已经合理、返回 `moves: []`（但可能有 `sell`/`equips`）时，`resolve_moves()` 返回 `None`，导致 `_adv_deployment()` 回退到 `strategy.deployment(board)`，把顾问的阵型强行改回 M7A 预设。
  2. `_roster_key()` 把 `gold` 和 `hp` 放进了指纹，买张牌或掉点血就重问一次 `roster_adjust`。
- **改法**：
  1. 区分「顾问未给可用决策（`decision is None` / 解析失败）」与「顾问明确给合法空 `moves: []`」：当 `decision is not None` 且 `moves` 为空列表，且当前前排非空（`board.front_count > 0`）且未超人口（`board.used <= board.capacity`）时，`_adv_deployment()` 返回 `()`（保持当前站位不动），不再回退到 `strategy.deployment(board)`；仅当 `decision is None`、或 `moves` 含非法槽位、或前排为空/超人口时才回退原生 `strategy.deployment(board)`。
  2. `_roster_key()` 移除 `gold` 与 `hp`，仅保留 `(stage, level, used, capacity, slots...)`。

---

### 6. 控制 M7A 补丁体积与测试更新
- **要求**：
  - 尽量把适配、状态缓存、限流逻辑收口在 `m7a_advisor/hooks.py` 与 `m7a_advisor/thin.py` 中，M7A 仓库内只改动 `tasks/weekly/currency_wars.py` 的极薄调用点。
  - 若本次新增 `roll` / `buy_xp` / `sell` / `equip` 钩子使 `currency_wars.py` 的 diff 超过 100 行，保持在尽量精简的范围内（如 `<= 150` 行）并同步更新 `m7a_advisor/tests/test_m7a_hooks.py` 中的 `DiffBudget.LIMIT` 注释与阈值，重新生成 `GeminiForge-SR/patches/m7a_hooks.patch` 并验证 `git apply --check --reverse`。

---

## 二、验收标准（Hermes 完成后需逐项核对）

1. **开关关闭隔离**：未设 `M7A_GEMINI_ADVISOR=1` 时，`m7a_advisor` 零导入，所有钩子返回与上游逐字段一致。
2. **全量单测通过**：
   - `m7a_advisor/tests`（含新增的 `default_strategy` 配装、商店 `roll`/`buy_xp`、刷新清 memo、`sell_slots` 优先、空 `moves: []` 不回退、`_a820_visible_equipment` 修复验证）全部通过；
   - `GeminiForge-SR/tests`、`starrail/` 上级回归测试、JS 测试全部通过。
3. **实局验证（推荐 `currencywars_strategy: default`）**：
   - 顾问选定的角色不被预设阵容卖掉或强行换位；
   - 背包有可用装备时，上阵角色积极穿戴（不再囤到血量见底或最终节点）；
   - 顾问请求的 `roll` / `buy_xp` / `sell` 能真实触发并核对前后变化；
   - 晶矿、开箱、战斗推进、异常恢复与 `sr_heap_guard` 仍由 M7A 自动完成，整局平滑运行。
