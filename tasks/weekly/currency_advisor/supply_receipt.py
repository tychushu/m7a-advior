"""单选补给后遇到黑市时，用同局上一战的库存和备席交叉核验。"""

from collections import Counter
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class SupplyReward:
    stage: str
    hp: int
    level: int
    capacity: tuple
    gear: str
    stock: tuple
    bench: tuple
    field: tuple
    space: int

    def added_slot(self, bench):
        old, now = dict(self.bench), dict(bench)
        if len(now) != len(bench) or not old.items() <= now.items():
            return None
        added = now.keys() - old.keys()
        if len(added) == 1:
            slot, = added
            if now[slot] == 1:
                return slot
        return None

    def board_key(self, state):
        if (state.page != "BOARD" or state.stage != self.stage or state.hp != self.hp
                or state.gold is None or state.level != self.level or state.capacity != self.capacity
                or state.bag_space != self.space - 1 or not state.occupied or state.combat or state.choices):
            return None
        stock = tuple(item for item in state.inventory if item not in dict(state.tools))
        if Counter(stock) != Counter(self.stock + (self.gear,)):
            return None
        bench = [(i, stars) for zone, i, stars, _ in state.occupied if zone == "bench"]
        field = tuple((z, i, stars) for z, i, stars, _ in state.occupied if z != "bench")
        added = self.added_slot(bench)
        if added and field == self.field:
            return state.stage, state.gold, state.hp, added, stock
        return None


def expected_reward(journal, match, tx, before, op):
    if (op.code != "pick" or before.get("choice_kind") != "补给阶段" or before.get("page") != "CHOICE"
            or dict(before.get("choice_counts", ())) != {"selected": 0, "required": 1}
            or not before.get("hp") or not hasattr(journal, "load_run") or journal.interrupted_swap()):
        return None
    run = journal.load_run() or {}
    stage = before["stage"]
    if (not re.fullmatch(r"[1-3]-[2-8]", stage or "") or run.get("match") != match
            or run.get("phase") != "playing" or run.get("stage") != stage):
        return None
    choices = before["choices"]
    if type(op.arg) is not int or not 1 <= op.arg <= len(choices):
        return None
    gear = choices[op.arg - 1].partition(" / ")[2]
    if not gear or gear == "未知成品" or sum(c.partition(" / ")[2] == gear for c in choices) != 1:
        return None
    records = journal.history(match, stage, all_stages=True)
    if len(records) < 2:
        return None
    previous, pending = records[-2:]
    plane, node = map(int, stage.split("-"))
    old = previous.before
    if (pending.id != tx or pending.before != before or pending.action != op.wire()
            or pending.status not in ("attempted", "unknown")
            or previous.stage != f"{plane}-{node-1}" or run.get("last_node") != previous.stage
            or previous.status != "verified" or previous.action != {"fight": True}
            or (previous.after or {}).get("page") != "BATTLE" or old.get("page") != "BOARD"
            or not old.get("occupied") or not old.get("capacity") or not old.get("level")
            or not old.get("bag_space") or gear in old.get("inventory", ())):
        return None
    stock = tuple(item for item in old["inventory"] if item not in dict(old["tools"]))
    bench = tuple((i, stars) for zone, i, stars, _ in old["occupied"] if zone == "bench")
    field = tuple((z, i, stars) for z, i, stars, _ in old["occupied"] if z != "bench")
    return SupplyReward(f"{plane}-{node+1}", before["hp"], old["level"], tuple(old["capacity"]),
                        gear, stock, bench, field, old["bag_space"])
