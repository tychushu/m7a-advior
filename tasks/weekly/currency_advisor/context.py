"""只从已确认的局内观测提取摘要。没有出处证据时只提示新增，不推断掉落来源。"""

from collections import Counter


def board_context(state, context, purchases, confirmed=()):
    if state.page not in ("BOARD", "SHOP") or state.occupied is None:
        return {}
    if len(state.occupied) != len(state.pieces):
        return {}  # 避免把漏认后的重新识别当作新增
    old = context.get("summary")
    if old is not None and not isinstance(old, dict):
        return {}  # 保留调用方提供的自定义摘要
    high = Counter(p.name for p in state.pieces if p.cost in (4, 5))
    current = dict(stage=state.stage, level=state.level, hp=state.hp, gold=state.gold,
                   high=dict(high), traits=list(state.traits))
    updates = {"summary": current}
    if old and "high" in old:
        added = high - Counter(old["high"])
        excluded = set(purchases) | {name for name, _ in confirmed}
        names = sorted(added.keys() - excluded)
        if names:
            updates["drops"] = [*context.get("drops", []), [state.stage, names]][-3:]
    return updates
