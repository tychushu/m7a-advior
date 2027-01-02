"""在副本上演算资源，不调用游戏。未知产出不能作为下一步的可用资源。"""

from collections import Counter
from dataclasses import dataclass, field, replace

from ..currency_wars_equipment import A820_RECIPES, BASIC, FULL_LOADOUT_ITEMS
from . import InvalidPlan
from .protocol import Advice, Op, TOOLS
from .snapshot import Snapshot


def _non_tool_inventory(source) -> tuple[str, ...]:
    if isinstance(source, Snapshot):
        tools = dict(source.tools)
        items = source.inventory
    else:
        tools = dict(source.get("tools", ()))
        items = source.get("inventory", ())
    return tuple(x for x in items if x not in tools)


def _craft_no_effect_substage(record) -> str | None:
    if record.status != "no_effect" or "craft" not in record.action:
        return None
    reason = record.reason or ""
    if reason.startswith(("craft_drag_prompt", "recover:craft_drag_prompt")):
        return "craft_drag_prompt"
    if reason.startswith(("craft_confirm_produce", "recover:craft_confirm_produce")):
        return "craft_confirm_produce"
    if reason in ("craft_snapshot_unchanged", "craft_values_unchanged"):
        return "craft_drag_prompt"
    if (reason == "recover" and isinstance(record.after, dict)
            and record.after.get("page") in ("BOARD", "INVENTORY_CRAFT")
            and _non_tool_inventory(record.after) == _non_tool_inventory(record.before)):
        return "craft_drag_prompt"
    return None


@dataclass(frozen=True)
class BlockedCraft:
    parts: tuple[str, str]
    product: str
    substage: str
    reason: str
    layout: tuple[str, ...]
    turn: int


@dataclass
class History:
    bought: set[str] = field(default_factory=set)
    sold: set[str] = field(default_factory=set)
    consumed: set[tuple[str, int]] = field(default_factory=set)
    unfinished: set[tuple[str, str]] = field(default_factory=set)
    blocked_crafts: dict[tuple[str, str], BlockedCraft] = field(default_factory=dict)
    refused_equips: set[tuple] = field(default_factory=set)
    ineffective_equips: set[tuple] = field(default_factory=set)
    ineffective_reforges: set[tuple] = field(default_factory=set)
    illegal_zones: set[tuple[str, str]] = field(default_factory=set)

    def equip_refused(self, stage, item, target):
        return (stage, item, target.slot, target.name, target.stars, target.gear,
                tuple(target.equipment)) in self.refused_equips

    def blocked_craft(self, state: Snapshot, parts) -> BlockedCraft | None:
        pair = tuple(sorted(parts))
        entry = self.blocked_crafts.get(pair)
        if entry is None:
            return None
        return entry if _non_tool_inventory(state) == entry.layout else None

    def active_blocked_crafts(self, state: Snapshot) -> tuple[BlockedCraft, ...]:
        layout = _non_tool_inventory(state)
        available = {tuple(sorted(r[:2])) for r in state.recipes}
        return tuple(
            entry for pair, entry in self.blocked_crafts.items()
            if entry.layout == layout and pair in available
        )

    @classmethod
    def read(cls, records):
        result = cls()
        for record in records:
            if (record.status in ("rejected", "no_effect") and record.reason == "illegal_move"
                    and "mv" in record.action):
                src, dst = record.action["mv"]
                for p in record.before.get("pieces", ()):
                    if p["slot"] == src and p.get("name"):
                        result.illegal_zones.add((p["name"], dst[0]))
            if record.status == "no_effect" and "eq" in record.action:
                item, slot = record.action["eq"]
                for p in record.before.get("pieces", ()):
                    if p["slot"] == slot:
                        target = (record.before["stage"], item, slot, p["name"], p["stars"], p["gear"],
                                  tuple(p.get("equipment", ())))
                        if record.reason == "eq_condition_refused":
                            result.refused_equips.add(target)
                        else:
                            result.ineffective_equips.add((*target, _non_tool_inventory(record.before)))
            if record.status == "no_effect" and record.action.get("use", [])[:1] == ["冶金炉"]:
                result.ineffective_reforges.add((record.before["stage"], record.action["use"][1],
                    dict(record.before.get("tools", ())).get("冶金炉"), _non_tool_inventory(record.before)))
            if (substage := _craft_no_effect_substage(record)) is not None:
                a, b, _pos = record.action["craft"]
                pair = tuple(sorted((a, b)))
                product = next((p for x, y, p in record.before.get("recipes", ()) if tuple(sorted((x, y))) == pair), "")
                result.blocked_crafts[pair] = BlockedCraft(
                    pair, product, substage, record.reason or substage,
                    _non_tool_inventory(record.before), record.turn,
                )
            if record.status == "partial" and "craft" in record.action:
                a, b, pos = record.action["craft"]
                result.blocked_crafts.pop(tuple(sorted((a, b))), None)
                for x, y, product in record.before["recipes"]:
                    if sorted((x, y)) == sorted((a, b)):
                        if record.after:
                            added = Counter(_non_tool_inventory(record.after)) - Counter(_non_tool_inventory(record.before))
                            if added.total() == 1:
                                product = next(iter(added))
                        result.unfinished.add((product, pos))
            if record.status != "verified":
                continue
            if "craft" in record.action:
                a, b, _pos = record.action["craft"]
                result.blocked_crafts.pop(tuple(sorted((a, b))), None)
            if "eq" in record.action:
                result.unfinished.discard(tuple(record.action["eq"]))
            if "b" in record.action:
                column = record.action["b"]
                result.consumed.add((record.before["shop_version"], column))
                result.bought.update(c["name"] for c in record.before["shop"] if c["column"] == column)
            if "s" in record.action:
                slot = f"B{record.action['s']}"
                result.sold.update(p["name"] for p in record.before["pieces"] if p["slot"] == slot)
        return result


def mergeable(pieces, card):
    return card.stars < 3 and sum(p.name == card.name and p.stars == card.stars for p in pieces) >= 2


def _deployable_bench_move(units, empty: set[str], illegal_zones: set[tuple[str, str]]) -> tuple[str, str, str] | None:
    field_names = {u.name for s, u in units.items() if not s.startswith("B") and u.name}
    field_empty = sorted(s for s in empty if s[0] in ("F", "R"))
    if not field_empty:
        return None
    for slot in sorted(s for s in units if s.startswith("B")):
        unit = units[slot]
        if not unit.name or not unit.roles or unit.name in field_names:
            continue
        for dst in field_empty:
            if dst[0] in unit.roles and (unit.name, dst[0]) not in illegal_zones:
                return slot, unit.name, dst
    return None


def price(op: Op, state: Snapshot) -> int:
    if op.code == "b":
        cost = next((card.cost for card in state.shop or () if card.column == op.arg), None)
    elif op.code == "rf":
        cost = state.refresh_cost
    elif op.code == "xp":
        cost = state.xp_cost
    else:
        return 0
    if type(cost) is not int or cost < 0 or (op.code != "rf" and cost == 0):
        raise InvalidPlan(op.code, "未确认本次价格")
    return cost


def validate(plan: Advice, state: Snapshot, history: History) -> list[dict]:
    """整轮派发前预检。连续经验与刷新每次都要用实际回执重新检查。"""
    if state.page == "BENCH_FULL" and plan.ops:
        action = plan.ops[0]
        if len(plan.ops) != 1 or action.code not in ("s", "mv", "xp"):
            raise InvalidPlan("ops", "备席溢出时每轮只能执行一次腾位操作")
        if action.code == "mv" and (not action.arg[0].startswith("B") or action.arg[1].startswith("B")):
            raise InvalidPlan("mv", "溢出时只允许从备席部署到场上", action)
    units = {piece.slot: piece for piece in state.pieces}
    empty = set(state.empty)
    slots = Counter(state.inventory)
    recipes = {tuple(sorted((a, b))): product for a, b, product in state.recipes}
    charges = dict(state.tools)
    if len(units) != len(state.pieces) or empty.intersection(units):
        raise InvalidPlan("pieces", "角色位置冲突")
    gold, spent, bag = state.gold, 0, state.bag_space
    used, limit = state.capacity or (None, None)
    sold = set(history.sold)
    bag_changed = False
    expected = []
    for op in plan.ops:
        code, arg = op.code, op.arg
        if code not in state.allowed:
            raise InvalidPlan(code, "后端没有开放这个动作")
        reforge = code == "use" and arg[0] == "冶金炉"
        positions = ()
        if code == "s":
            positions = (f"B{arg}",)
        elif code in ("mv", "swap"):
            positions = arg
        elif code in ("eq", "craft", "use") and not reforge:
            positions = (arg[-1],)
        expected.append({pos: (units[pos].name, units[pos].stars) if pos in units else None
                         for pos in positions})
        cost = price(op, state)
        if cost:
            if gold is None or spent + cost > plan.spend_limit or gold - cost < plan.reserve:
                raise InvalidPlan("ms/rg", "本轮预算不足")
            spent += cost
            gold -= cost
        if code == "s":
            pos = f"B{arg}"
            unit = units.get(pos)
            if not unit or not unit.name or unit.gear != 0 or unit.name in history.bought:
                raise InvalidPlan(code, "不能卖出指定角色")
            if unit.portrait and not unit.sale:
                raise InvalidPlan(code, "未确认当前角色出售报价")
            if gold is not None and unit.sale is not None:
                gold += unit.sale
            sold.add(unit.name)
            del units[pos]
            empty.add(pos)
        elif code == "b":
            if not state.shop_version or (state.shop_version, arg) in history.consumed:
                raise InvalidPlan(code, "商品版本未知或该列已消费")
            card = next(c for c in state.shop if c.column == arg)
            if mergeable(units.values(), card):
                # 只确认合成所需的两张牌，生成位置由新画面确定。
                pair = [p.slot for p in units.values() if (p.name, p.stars) == (card.name, card.stars)]
                for pos in pair[:2]:
                    del units[pos]
            else:
                bench = sorted(s for s in empty if s.startswith("B"))
                if card.name in sold or not bench:
                    raise InvalidPlan(code, "同节点回买或备席已满")
                empty.remove(bench[0])
        elif code == "xp":
            if state.level is None or state.exp is None or arg <= state.level:
                raise InvalidPlan(code, "经验或目标等级无效")
            # 这里只预测后续人口。实际派发移动前仍按升级回执重读容量。
            if limit is not None:
                limit += arg - state.level
        elif code in ("mv", "swap"):
            src, dst = arg
            unit = units.get(src)
            if not unit or not unit.name or (dst[0] != "B" and dst[0] not in unit.roles):
                raise InvalidPlan(code, "illegal_move", op)
            if src.startswith("B") and not dst.startswith("B") and any(
                    u.name == unit.name and s != dst and not s.startswith("B") for s, u in units.items()):
                raise InvalidPlan(code, "同名角色不可上阵", op)
            if code == "swap":
                if (not used or "mv" not in state.allowed or src[0] != "B" or dst[0] == "B" or dst not in units or not units[dst].name
                        or not any(s.startswith("B") for s in empty)):
                    raise InvalidPlan(code, "换人需要场上目标与空备席")
                # 第二步后两张卡均已换位，后续计划不得继续引用原备席。
                if dst[0] not in units[dst].roles:
                    raise InvalidPlan(code, "原角色无法回滚至原位")
                spare = min(s for s in empty if s.startswith("B"))
                units[spare] = replace(units[dst], slot=spare)
                empty.remove(spare)
            else:
                if dst not in empty:
                    raise InvalidPlan(code, "target_occupied", op)
                delta = int(src[0] == "B") - int(dst[0] == "B")
                if delta and used is None:
                    raise InvalidPlan(code, "无法确认当前上场人数")
                if delta < 0 and not used:
                    raise InvalidPlan(code, "上场人数与目标位置冲突")
                if delta > 0 and used >= limit:
                    raise InvalidPlan(code, "部署人数超过已确认上限", op)
                if used is not None:
                    used += delta
                empty.remove(dst)
            units[dst] = replace(units.pop(src), slot=dst)
            empty.add(src)
        elif code in ("eq", "craft", "use"):
            *items, pos = arg
            if code == "use":
                tool = items[0]
                if state.tools and not (tool == "精密拆装扳手" and charges.get(tool) == -1):
                    if charges.get(tool, 0) <= 0:
                        raise InvalidPlan(code, "工具次数不足")
                    charges[tool] -= 1
                if reforge:
                    if slots[tool] < 1 or slots[pos] != 1 or pos == "未知成品" or pos in TOOLS:
                        raise InvalidPlan(code, "需确认唯一的重铸材料和冶金炉")
                    if (not bag_changed and (state.stage, pos, dict(state.tools).get(tool),
                            _non_tool_inventory(state)) in history.ineffective_reforges):
                        raise InvalidPlan(code, f"{pos}重铸未生效，背包与工具次数未变，请调整计划", op)
                    slots[pos] -= 1
                    bag_changed = True
                    continue
            elif any(item in TOOLS for item in items):
                raise InvalidPlan(code, "不能将工具当作装备穿戴")
            target = units.get(pos)
            if not target or not target.name or target.gear is None:
                raise InvalidPlan(code, "未确认装备目标")
            if "未知成品" in items:
                raise InvalidPlan(code, "未知成品不可用于 eq/craft/use")
            if code == "eq" and history.equip_refused(state.stage, items[0], target):
                raise InvalidPlan(code, f"游戏已拒绝{items[0]}穿戴到{pos}，当前角色状态未变，请调整计划", op)
            if (code == "eq" and not bag_changed and (state.stage, items[0], pos, target.name, target.stars,
                    target.gear, target.equipment, _non_tool_inventory(state)) in history.ineffective_equips):
                raise InvalidPlan(code, f"{items[0]}到{pos}未生效，背包和目标无变化，请改用其他方案", op)
            if code == "craft":
                product = recipes.get(tuple(sorted(items)))
                if not product:
                    raise InvalidPlan(code, "配方不合法")
                if not bag_changed and (blocked := history.blocked_craft(state, items)):
                    raise InvalidPlan(
                        code,
                        f"当前背包排列下「{items[0]}+{items[1]}」在 {blocked.substage} 阶段未生效（{blocked.reason}），改变背包材料前暂不可重复合成",
                        op,
                    )
                if (product, pos) in history.unfinished and slots[product]:
                    raise InvalidPlan(code, "成品已在背包，请直接穿戴")
            if Counter(items) - slots:
                raise InvalidPlan(code, "背包材料不足")
            if code == "use":
                if items[0].endswith("拆装扳手"):
                    full_loadout = [x for x in target.equipment if x in FULL_LOADOUT_ITEMS]
                    needed = 1 if target.gear == 3 and len(full_loadout) == 1 else target.gear
                    if not target.gear or bag is None or bag < needed:
                        raise InvalidPlan(code, "拆卸需要足够的背包空位")
                    bag -= needed
                    units[pos] = replace(target, gear=0, equipment=())
                if tool == "投影仪":
                    bench = sorted(x for x in empty if x.startswith("B"))
                    if not bench:
                        raise InvalidPlan(code, "投影需要空备席")
                    empty.remove(bench[0])
                if not charges.get(tool, 0):
                    slots.subtract(items)
                    bag_changed = True
            else:
                if target.gear >= 3:
                    raise InvalidPlan(code, "装备已满")
                if code == "eq" and items[0] in BASIC and target.gear:
                    raise InvalidPlan(code, f"{pos} 已有装备，{items[0]} 只能直接穿给 gear=0 的角色")
                if code == "eq" and any(frozenset((items[0], worn)) in A820_RECIPES
                                        for worn in target.equipment):
                    # 棋盘件数可能漏读，详情已确认的材料仍可能触发自动合成。
                    raise InvalidPlan(code, f"{pos} 已有可合成材料，不能按普通穿戴处理，请更换目标或调整计划", op)
                equipped = items[0] if code == "eq" else product
                if equipped in FULL_LOADOUT_ITEMS and target.gear:
                    raise InvalidPlan(code, f"{pos} 已有装备，{equipped} 只能穿给 gear=0 的角色")
                slots.subtract(items)
                bag_changed = True
                units[pos] = replace(target, gear=3 if equipped in FULL_LOADOUT_ITEMS else target.gear + 1)
                if bag is not None:
                    bag += len(items)
        elif code == "rf":
            if state.free_label:
                if (cost != 0 or state.free_refreshes is not None or not state.shop_version
                        or len(plan.ops) != 1 or arg[0] != 1):
                    raise InvalidPlan(code, "免费次数未标明，只能独立授权一次 rf，刷后重读报价")
            elif not state.shop_version or (cost == 0 and (type(state.free_refreshes) is not int or state.free_refreshes <= 0)):
                raise InvalidPlan(code, "刷新版本或免费次数未知")
        elif code == "pick" and arg > len(state.choices):
            raise InvalidPlan(code, "选项已变化")
        elif code == "reroll" and arg not in state.rerolls:
            raise InvalidPlan(code, "该方向不能免费重选")
        elif code == "fight":
            if used is None or used > limit or not any(x.startswith("F") for x in units):
                raise InvalidPlan(code, "无法确认合法出战阵容")
            if used < limit and "mv" in state.allowed:
                candidate = _deployable_bench_move(units, empty, history.illegal_zones)
                if candidate is not None:
                    slot, name, dst = candidate
                    raise InvalidPlan(
                        code,
                        f"当前上场人数未满（{used}/{limit}），备席仍有可部署角色（如 {slot} {name}→{dst}），请先 mv 上场再出战",
                        op,
                    )
    return expected
