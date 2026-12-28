"""只从已确认的局内观测提取摘要。没有出处证据时只提示新增，不推断掉落来源。"""

from collections import Counter


def board_summary(state):
    if state.page not in ("BOARD", "SHOP") or state.occupied is None:
        return None
    if len(state.occupied) != len(state.pieces):
        return None  # 避免把漏认后的重新识别当作新增
    high = Counter(p.name for p in state.pieces if p.cost in (4, 5))
    return dict(stage=state.stage, level=state.level, hp=state.hp, gold=state.gold,
                high=dict(high), traits=list(state.traits),
                field=[[p.slot, p.name, p.stars, p.gear] for p in state.pieces if p.slot.startswith(("F", "R"))])


def board_context(state, context, purchases, confirmed=()):
    current = board_summary(state)
    if current is None:
        return {}
    old = context.get("summary")
    if old is not None and not isinstance(old, dict):
        return {}  # 保留调用方提供的自定义摘要
    updates = {"summary": current}
    if (old and old.get("stage") and old["stage"] != state.stage
            and isinstance(old.get("hp"), int) and isinstance(state.hp, int)):
        updates["hp_delta"] = {"from": old["stage"], "to": state.stage, "delta": state.hp - old["hp"]}
        # 保留跨节点净变化，单次回血不能覆盖此前的损失。缺帧不推断战果。
        updates["hp_history"] = [*context.get("hp_history", []), updates["hp_delta"]][-4:]
    if old and "high" in old:
        added = Counter(current["high"]) - Counter(old["high"])
        excluded = set(purchases) | {name for name, _ in confirmed}
        names = sorted(added.keys() - excluded)
        if names:
            updates["drops"] = [*context.get("drops", []), [state.stage, names]][-3:]
    return updates
