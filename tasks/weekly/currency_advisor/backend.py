"""按动作组合本地实现。注册一对派发和回执函数才会向顾问公布该能力。"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace

from .executor import NotSent
from .ports import Check, EquipAttempt, Outcome, Selection
from .protocol import Op
from .snapshot import Snapshot


@dataclass(frozen=True)
class Binding:
    send: Callable[[Op, Snapshot, Check], Selection | EquipAttempt | None]
    receipt: Callable[[Op, dict, Snapshot], Outcome]


class BoundBackend:
    def __init__(self, read: Callable[[], Snapshot], bindings: Mapping[str, Binding]):
        self.observe = read
        self.bindings = dict(bindings)
        self.dispatch_skip = "skip" in self.bindings

    def read(self) -> Snapshot:
        state = self.observe()
        allowed = tuple(code for code in state.allowed if code in self.bindings or code == "skip"
                        or (code == "swap" and "mv" in self.bindings and "mv" in state.allowed))
        return replace(state, allowed=allowed)

    def dispatch(self, op, before, check):
        binding = self.bindings.get(op.code)
        if not binding or op.code not in before.allowed:
            raise NotSent("当前没有该动作的执行接口")
        check()
        return binding.send(op, before, check)

    def verify(self, op, before, after):
        binding = self.bindings.get(op.code)
        return binding.receipt(op, before, after) if binding else "unknown"


def economic_receipt(op: Op, before: dict, after: Snapshot) -> Outcome:
    """经济操作要求余额与动作自身的证据同时成立。无法确认返利等额外变化时保留锁。"""
    if (op.code == "b" and before["page"] == "SHOP"
            and after.stage == before["stage"]
            and after.gold is not None and before["gold"] is not None):
        from .edge_board import BENCH_OVERLAY_SPECS
        spec = BENCH_OVERLAY_SPECS.get(after.page)
        if spec is not None:
            _, expected_kind, _, expected_name = spec
            bought = next((c for c in before["shop"] if c["column"] == op.arg), None)
            spent = before["gold"] - after.gold
            level_ok = after.level is None or before.get("level") is None or after.level == before["level"]
            exp_ok = (after.exp is None or before.get("exp") is None
                      or list(after.exp) == list(before["exp"]))
            if (bought and spent == bought["cost"] and level_ok and exp_ok
                    and after.choices and "pick" in after.allowed
                    and (expected_kind is None or after.choice_kind == expected_kind)
                    and (expected_name is None or bought["name"] == expected_name)):
                return "verified"
            return "unknown"
        if after.page == "CHOICE":
            from ..currency_wars_ui import ITEM_CHOICES
            from .edge_perception import _is_shop_special_item
            bought = next((c for c in before["shop"] if c["column"] == op.arg), None)
            spent = before["gold"] - after.gold
            level_ok = after.level is None or before.get("level") is None or after.level == before["level"]
            exp_ok = (after.exp is None or before.get("exp") is None
                      or list(after.exp) == list(before["exp"]))
            if (bought and _is_shop_special_item(bought["name"])
                    and after.choice_kind in ITEM_CHOICES
                    and spent == bought["cost"] and level_ok and exp_ok
                    and after.choices and "pick" in after.allowed):
                return "verified"
            return "unknown"
    if op.code == "xp" and before["page"] == "BENCH_FULL" and after.page == "BOARD":
        after = replace(after, page="BENCH_FULL")
    if (after.stage != before["stage"] or after.page != before["page"]
            or after.gold is None or before["gold"] is None):
        return "unknown"
    spent = before["gold"] - after.gold
    if op.code == "xp":
        if spent != before["xp_cost"] or after.level is None or before["level"] is None:
            return "unknown"
        if after.level > before["level"] or (
                after.level == before["level"] and before["exp"] and after.exp
                and after.exp[1] == before["exp"][1] and after.exp[0] > before["exp"][0]):
            return "verified"
    if op.code == "b":
        old = {c["column"]: (c["name"], c["cost"], c["stars"]) for c in before["shop"]}
        current = {c.column: (c.name, c.cost, c.stars) for c in after.shop or ()}
        bought = old.pop(op.arg, None)
        if bought and spent == bought[1] and op.arg in after.sold_out and current == old:
            return "verified"
        if bought and spent == bought[1] and op.arg not in after.sold_out:
            from .edge_perception import _is_shop_special_item
            replaced = current.pop(op.arg, None)
            before_empty = set(before.get("empty") or ())
            after_empty = set(after.empty)
            if (_is_shop_special_item(bought[0]) and replaced is not None and replaced != bought
                    and current == old
                    and before_empty and after_empty < before_empty
                    and len(before_empty) - len(after_empty) == 1):
                return "verified"
    if op.code == "rf" and after.shop and spent == before["refresh_cost"]:
        changed = before["shop"] != after.facts()["shop"]
        if changed and (spent > 0 or (before["free_refreshes"] and after.free_refreshes is not None
                                     and before["free_refreshes"] - after.free_refreshes == 1)):
            return "verified"
    return "unknown"


def _portrait_close(left, right) -> bool:
    if not left or not right:
        return False
    try:
        return (int(left, 16) ^ int(right, 16)).bit_count() <= 24
    except ValueError:
        return left == right


def field_underread(gear, equipment, bench_gear):
    """场上漏计的装备必须有具名详情，且撤回后可见件数完全相符。"""
    return (gear == 0 and bool(equipment) and bench_gear == len(equipment)
            and all(name and name != "未知成品" for name in equipment))


def move_receipt(op: Op, before: dict, after: Snapshot) -> Outcome:
    src, dst = op.arg
    if after.stage != before["stage"] or after.page != before["page"]:
        return "unknown"
    delta = int(src[0] == "B") - int(dst[0] == "B")
    capacity = before["capacity"]
    if delta and (not capacity or after.capacity != (capacity[0] + delta, capacity[1])):
        return "unknown"
    old = next((u for u in before["pieces"] if u["slot"] == src), None)
    now = next((u for u in after.pieces if u.slot == dst), None)
    if not (old and now and src in after.empty
            and (now.name, now.stars) == (old["name"], old["stars"])):
        return "unknown"
    # 装备图标计数 None 表示未读出（跨区常见），有肖像佐证时不作为身份冲突；双方都读到时须一致。
    # 场上（前台/后台）装备图标偶发漏读为 0、但详情已核实具名装备时，撤回备席后读数与详情件数吻合才放行。
    old_equipment = tuple(old.get("equipment") or ())
    corrected = (src.startswith(("F", "R")) and dst.startswith("B")
                 and field_underread(old["gear"], old_equipment, now.gear)
                 and (not now.equipment or now.equipment == old_equipment))
    gear_ok = old["gear"] is None or now.gear is None or old["gear"] == now.gear or corrected
    if old.get("portrait") and now.portrait:
        return "verified" if (_portrait_close(old["portrait"], now.portrait) and gear_ok) else "unknown"
    return "verified" if (now.gear is not None and now.gear == old["gear"]) else "unknown"
