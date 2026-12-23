"""晶矿拾取回执。暂存卡位特征，只把随后经详情复核的角色名和费用交给顾问。"""

from ..currency_wars_ui import Page
from .edge_board import position, signature


def _orbs(frame):
    orbs = frame.reward_orbs()
    if not orbs and frame.stage == "1-1" and frame.capacity and frame.capacity[0] == 0:
        orbs = frame.opening_orbs()
    return len(orbs)


def _bench(frame):
    return {position(s): s for s in frame.bench_slots() if not s.blocked}


class OrbRewards:
    def __init__(self):
        self.stage = None
        self.candidates = {}

    def observe(self, before, after):
        self.candidates.clear()
        self.stage = before.stage
        if (not self.stage or after.stage != self.stage or before.page != Page.BOARD or after.page != Page.BOARD
                or before.capacity != after.capacity or not before.capacity or after.preparation_banner
                or after.shop_open or before.gold is None or after.gold is None or after.gold < before.gold):
            return
        collected = _orbs(before) - _orbs(after)
        if collected <= 0:
            return
        old, new = _bench(before), _bench(after)
        if not old or old.keys() != new.keys():
            return
        added = []
        for key, slot in old.items():
            fresh = new[key]
            if slot.occupied:
                if not fresh.occupied or not after.slot_portrait_matches(fresh.point, before.slot_mark(slot.point)):
                    return
            elif fresh.occupied:
                added.append(fresh)
        if len(added) > collected:
            return
        for slot in added:
            cost = after.card_cost(slot)
            if cost in (4, 5) and (token := signature(after.slot_mark(slot.point))):
                self.candidates[position(slot)] = cost, token

    def confirm(self, state):
        # 只允许紧接拾取的首份决策使用。换节点、切到事件或中断后不追认。
        candidates, self.candidates = self.candidates, {}
        if not candidates or state.stage != self.stage or state.page not in ("BOARD", "SHOP"):
            return []
        confirmed = []
        for piece in state.pieces:
            if not piece.portrait or piece.slot not in candidates or not piece.name:
                continue
            cost, token = candidates[piece.slot]
            if cost == piece.cost and (int(token, 16) ^ int(piece.portrait, 16)).bit_count() <= 24:
                confirmed.append([piece.name, cost])
        return confirmed
