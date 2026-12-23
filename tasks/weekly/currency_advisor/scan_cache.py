"""同局同节点的角色扫描结果，仅缓存可重新核对的无装备卡。"""

from dataclasses import asdict
from time import time

from .snapshot import Piece


class ScanCache:
    def __init__(self):
        self.data = {}
        self.save = None

    def bind(self, data, save):
        self.data = data
        self.save = save

    def invalidate(self):
        self.data = {}
        if self.save:
            self.save({})

    def lookup(self, frame, slot, key, token, stars):
        data = self.data
        if (data.get("stage") != frame.stage or data.get("page") != frame.page.name
                or not 0 <= time() - data.get("time", 0) <= 600):
            return None
        prior = data["units"].get(key)
        if (not prior or prior["slot"] != key or prior["portrait"] != token
                or prior["stars"] != stars or prior["cost"] != frame.card_cost(slot)
                or frame.card_equipment(slot) != 0):
            return None
        if hasattr(frame, "card_role"):
            front, back = frame.card_role(slot)
            if ("F" if front else "") + ("R" if back else "") != prior["roles"]:
                return None
        return Piece(**{**prior, "equipment": ()})

    def update(self, stage, page, entries, reused):
        units = {k: asdict(unit) for k, (unit, _) in entries.items()
                 if unit.gear == 0 and not unit.equipment and unit.roles and unit.cost is not None
                 and unit.portrait and unit.name}
        # 命中缓存时不延长原有效期。报价在实际出售前仍须打开详情重新核实。
        data = dict(stage=stage, page=page, time=self.data["time"] if reused else time(), units=units)
        if data != self.data:
            if self.save:
                self.save(data)
            self.data = data
