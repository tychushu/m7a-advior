"""同局同节点的角色扫描结果，无装备卡可持久化，带装卡另核对进程内图标。"""

from dataclasses import asdict, replace
from time import time

import cv2

from .perception import normalize_name
from .snapshot import Piece


class ScanCache:
    def __init__(self):
        self.data = {}
        self.save = None
        self.equipped = {}

    def forget_equipment(self, op):
        # 派发前失效，未知回执也不能沿用旧装备。移动和道具可能改变多个落点。
        if op.code in ("eq", "craft"):
            self.equipped.pop(op.arg[-1], None)
        elif op.code in ("mv", "swap"):
            for key in op.arg:
                self.equipped.pop(key, None)
        elif op.code in ("use", "pick", "fight"):
            self.equipped.clear()
        elif op.code == "s":
            self.equipped.pop(f"B{op.arg}", None)

    @staticmethod
    def icons(frame, slot):
        # 与 Frame.card_equipment 的图标带对齐。只保留内存中的缩略图，拒绝空白或遮挡。
        x, y = slot.point
        band = frame.crop((x - 76, y + 66, x + 76, y + 100))
        if band.shape != (34, 152, 3) or band.std(axis=(0, 1)).max() < 12:
            return None
        return cv2.resize(band, (38, 9), interpolation=cv2.INTER_AREA)

    def remember_equipped(self, frame, slot, unit):
        if (not unit.gear or unit.gear != len(unit.equipment) or not unit.roles
                or not unit.portrait or unit.sale is not None or not unit.name):
            return
        icons = self.icons(frame, slot)
        if icons is not None:
            self.equipped[unit.slot] = (frame.stage, frame.page.name, time(), unit, icons)

    def _equipped_hit(self, frame, slot, token, stars, entry):
        stage, page, timestamp, unit, icons = entry
        if (stage != frame.stage or page != frame.page.name or not 0 <= time() - timestamp <= 600
                or stars != unit.stars or frame.card_cost(slot) != unit.cost
                or frame.card_equipment(slot) != unit.gear or not hasattr(frame, "card_role")):
            return None
        front, back = frame.card_role(slot)
        if ("F" if front else "") + ("R" if back else "") != unit.roles:
            return None
        if token != unit.portrait:
            if unit.cost is None or not self._unique_portrait(token, unit.slot):
                return None
        current = self.icons(frame, slot)
        if current is None:
            return None
        # 每个小块均须相符，避免整体均值掩盖单件替换。命中不更新基准。
        diff = cv2.absdiff(icons, current)
        return replace(unit, portrait=token) if diff.max() <= 8 and diff.mean() <= 2 else None

    def _unique_portrait(self, token, key):
        # 复用原有 256 位摘要的噪声容限。带装和空装格一起排除相似肖像。
        if len(token) != 64:
            return False
        portraits = {k: p["portrait"] for k, p in self.data.get("units", {}).items()}
        portraits.update({k: row[3].portrait for k, row in self.equipped.items()})
        try:
            fingerprint = int(token, 16)
            matches = [k for k, mark in portraits.items()
                       if len(mark) == 64 and (int(mark, 16) ^ fingerprint).bit_count() <= 24]
        except (TypeError, ValueError):
            return False
        return matches == [key]

    def bind(self, data, save):
        self.equipped.clear()
        self.data = data
        self.save = save

    def invalidate(self):
        self.equipped.clear()
        self.data = {}
        if self.save:
            self.save({})

    def lookup(self, frame, slot, key, token, stars):
        if key in self.equipped:
            hit = self._equipped_hit(frame, slot, token, stars, self.equipped[key])
            if hit:
                return hit
            del self.equipped[key]
        data = self.data
        if (data.get("stage") != frame.stage or data.get("page") != frame.page.name
                or not 0 <= time() - data.get("time", 0) <= 600):
            return None
        prior = data["units"].get(key)
        if (not prior or prior["slot"] != key or prior["gear"] != 0 or prior["equipment"]
                or prior["stars"] != stars or prior["cost"] != frame.card_cost(slot)
                or frame.card_equipment(slot) != 0):
            return None
        if hasattr(frame, "card_role"):
            front, back = frame.card_role(slot)
            if ("F" if front else "") + ("R" if back else "") != prior["roles"]:
                return None
        if prior["portrait"] != token:
            # 云游戏相邻帧的明暗差会改变少量摘要位。近似命中还须能核对定位和唯一来源。
            if not hasattr(frame, "card_role") or not prior["roles"] or prior["cost"] is None:
                return None
            if not self._unique_portrait(token, key):
                return None
        return Piece(**{**prior, "name": normalize_name(prior["name"]), "equipment": (), "portrait": token})

    def update(self, stage, page, entries, reused):
        units = {k: asdict(unit) for k, (unit, _) in entries.items()
                 if unit.gear == 0 and not unit.equipment and unit.roles and unit.cost is not None
                 and unit.portrait and unit.name}
        # 对账使用最新肖像，缓存仍与上次读取详情时的肖像比较，避免逐帧漂移。
        self.equipped = {k: entry for k, entry in self.equipped.items()
                         if k in entries and (k in reused or entry[3] == entries[k][0])}
        reused = reused.intersection(units)
        for key in reused:
            units[key] = self.data["units"][key]
        # 命中缓存时不延长原有效期。报价在实际出售前仍须打开详情重新核实。
        data = dict(stage=stage, page=page, time=self.data["time"] if reused else time(), units=units)
        if data != self.data:
            if self.save:
                self.save(data)
            self.data = data
