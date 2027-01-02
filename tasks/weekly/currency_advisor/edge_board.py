"""棋盘的主动详情读取、被动肖像核对和单次动作。只在显式 prepare 时翻看详情。"""

from dataclasses import replace
from time import monotonic

import cv2
import numpy as np

from .. import currency_wars_ui as ui
from ..currency_wars_strategy import SPECIAL
from . import AdvisorError, UnstableFrame, ViewChanged
from .backend import field_underread, move_receipt
from .executor import NotSent
from .detail import BOARDS, close as close_detail, detail_page
from .perception import normalize_name
from .snapshot import Piece
from .scan_cache import ScanCache


def position(slot):
    return {"front": "F", "back": "R", "bench": "B"}[slot.zone] + str(slot.index + 1)


def available(frame):
    if frame.page not in BOARDS or frame.shop_open or frame.preparation_banner:
        raise UnstableFrame("请等待备战棋盘稳定")
    slots = frame.slots()
    if not slots or not frame.field_count_matches(slots):
        if frame.page != ui.Page.BENCH_FULL or not frame.capacity:
            raise UnstableFrame("卡位与上场人数不一致")
        # 溢出提示会遮住场上角色。此时只能核对备席，不能推断场上空位。
        slots = frame.bench_slots()
    return {position(s): s for s in slots if not s.blocked and s.point not in frame.locked_bench_slots}


def signature(mark):
    # 仅在本地账本保留明暗变化摘要。重启后不得仅凭位置认定角色。
    face = cv2.cvtColor(mark[1:47, 6:54], cv2.COLOR_RGB2GRAY)
    if face.std() < 12:
        return ""
    gray = cv2.resize(face, (17, 16), interpolation=cv2.INTER_AREA)
    return np.packbits(gray[:, 1:] > gray[:, :-1]).tobytes().hex()


def _front_as_bench(area, x):
    """按 1080p 前台卡面的宽高比例和中心偏移还原备席肖像。"""
    # 前台宽约 7%，高度反而略短。等比缩小会让逐行采样的肖像摘要错位。
    tilt = (x - 960) / 3000
    transform = np.float32([[1.07, tilt, 46.25 - 46 * 1.07 - 52 * tilt], [0, 0.98, 54.5 - 56 * 0.98]])
    return cv2.warpAffine(area, transform, (92, 96), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def _back_as_bench(area, x):
    """在 1920×1080 棋盘上把后台肖像还原到备席比例，保留原有的匹配门槛。"""
    # 后台比备席宽约 11%，高度基本不变。卡边的倾斜方向随相对屏幕中心的位置变化。
    # 以裁剪区内略微上移的卡面中心为锚点，逆向采样，避免按宽度同时放大高度。
    tilt = (x - 960) / 3000
    transform = np.float32([[1.11, tilt, 47 - 46 * 1.11 - 52 * tilt], [0, 1, 0]])
    return cv2.warpAffine(area, transform, (92, 96), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def _bench_as_back(area, source_x):
    """把备席画面投影到原后台格。倾斜方向取决于原格在棋盘上的位置。"""
    # 1920×1080 实测后台宽约 1.12 倍，高度近似不变。按半像素中心采样，
    # 保留原始肖像摘要所用的边缘方向，避免横纵等比缩放把五官错开。
    tilt = (source_x - 960) / 3000
    transform = np.float32([[1.12, tilt, 47.5 - 46 * 1.12 - 52 * tilt], [0, 1, 0.5]])
    return cv2.warpAffine(area, transform, (92, 96))


def _bench_as_front(area, source_x, bench_x=960):
    """把备席画面投影到原前台格。按 1080p 前台卡面相对备席的宽高比、倾斜与备席横偏校正。"""
    tilt = (source_x - 960) / 3000
    shift = (bench_x - 960) / 400
    transform = np.float32([[1.08, tilt, 47.0 + shift - 46 * 1.08 - 52 * tilt], [0, 0.97, 54.5 - 56 * 0.97]])
    return cv2.warpAffine(area, transform, (92, 96))


def _matches(frame, slot, unit, mark):
    if mark is not None and frame.slot_portrait_matches(slot.point, mark):
        return True
    if mark is None:
        current = signature(frame.slot_mark(slot.point))
        if current and (int(current, 16) ^ int(unit.portrait, 16)).bit_count() <= 24:
            return True
    # 备席与前后台卡面缩放不同，前台与后台之间也有细微差异。仅对跨区候选作多尺度匹配。
    if (mark is None and slot.zone in ("front", "back") and position(slot) == unit.slot
            and frame.page == ui.Page.BOARD and hasattr(frame, "_card_lift") and (lift := frame._card_lift(slot))):
        # 撤回后补偿到原位时，仍保留同一格的原始摘要，先消除白框上抬再比较。
        x, y = slot.point
        token = signature(frame.slot_mark((x, y - lift)))
        if token and (int(token, 16) ^ int(unit.portrait, 16)).bit_count() <= 24:
            return True
    source_zone = {"F": "front", "R": "back", "B": "bench"}.get(unit.slot[:1])
    if source_zone is None or source_zone == slot.zone:
        return False
    field_pair = source_zone != "bench" and slot.zone != "bench"
    x, y = slot.point
    area = frame.crop((x - 46, y - 56, x + 46, y + 40))
    aligned = None
    if field_pair:
        if (slot.zone == "back" and unit.slot.startswith("F")
                and frame.page in (ui.Page.BOARD, ui.Page.RAIL_SHOP)):
            index = int(unit.slot[1:]) - 1
            if 0 <= index < len(ui.FRONT_X):
                aligned = _bench_as_front(_back_as_bench(area, x), ui.FRONT_X[index])
        elif (slot.zone == "front" and unit.slot.startswith("R")
                and hasattr(frame, "back_row")
                and frame.page in (ui.Page.BOARD, ui.Page.RAIL_SHOP)):
            source_x = next((cx for i, cx in enumerate(frame.back_row(), 1) if unit.slot == f"R{i}"), None)
            if source_x is not None:
                aligned = _bench_as_back(_front_as_bench(area, x), source_x)
    elif slot.zone == "back":
        aligned = _back_as_bench(area, x)
    elif slot.zone == "front" and (
        mark is not None
        or (frame.page in (ui.Page.BOARD, ui.Page.PREP_COLLAPSED)
            and "F" in unit.roles and unit.cost is not None and frame.card_cost(slot) == unit.cost
            and unit.gear == frame.card_equipment(slot) == 0
            and frame.card_stars(slot, separate_glow=True) == unit.stars)
    ):
        aligned = _front_as_bench(area, x)
    elif (slot.zone == "bench" and unit.slot.startswith("R")
          and frame.page in (ui.Page.BOARD, ui.Page.RAIL_SHOP)):
        # 后台有多种格数。只按本帧实际布局还原，不能从备席编号推断后台坐标。
        source_x = next((cx for i, cx in enumerate(frame.back_row(), 1) if unit.slot == f"R{i}"), None)
        if source_x is not None:
            aligned = _bench_as_back(area, source_x)
    elif (slot.zone == "bench" and unit.slot.startswith("F")
          and frame.page in (ui.Page.BOARD, ui.Page.RAIL_SHOP)):
        index = int(unit.slot[1:]) - 1
        if 0 <= index < len(ui.FRONT_X):
            aligned = _bench_as_front(area, ui.FRONT_X[index], x)
    if aligned is not None:
        if mark is not None:
            if cv2.matchTemplate(aligned, mark[1:47, 6:54], cv2.TM_CCOEFF_NORMED).max() >= 0.78:
                return True
        else:
            # 重启后只剩 256 位肖像摘要，必须先校正卡面，再取与原格相同的窗口。
            for dy in (-4, 0, -8, -12, 4, 8):
                for dx in (0, -1, 1, -2, 2):
                    token = signature(aligned[25 + dy:86 + dy, 16 + dx:76 + dx])
                    if token and (int(token, 16) ^ int(unit.portrait, 16)).bit_count() <= 24:
                        return True
    if field_pair:
        scales = (0.94, 1.0, 1.04, 1.08, 1.12) if source_zone == "front" else (0.90, 0.95, 1.0, 1.05)
    else:
        scales = (1.04, 1.12, 1.20) if unit.slot.startswith("B") else (0.96, 0.89, 0.83)
    if mark is not None:
        face = mark[1:47, 6:54]
        return any(cv2.matchTemplate(area, cv2.resize(face, None, fx=r, fy=r),
                                     cv2.TM_CCOEFF_NORMED).max() >= 0.78 for r in scales)
    # 重启后仅有摘要，缩放回原区的尺寸再比对。宁可保留锁，也不猜测移动结果。
    for scale in scales:
        resized = cv2.resize(area, None, fx=1/scale, fy=1/scale)
        cx, cy = round(46/scale), round(56/scale)
        for offset in (0, -4, -8, -12, 4, 8):
            top = cy + offset - 31
            if top < 0:
                continue
            token = signature(resized[top:top + 61, cx-30:cx+30])
            if token and (int(token, 16) ^ int(unit.portrait, 16)).bit_count() <= 24:
                return True
    return False


def _rail_card(frame, slot):
    """开拓商店下的高亮备席卡会上抬 12 像素。只校正读图位置，不改变操作坐标。"""
    if slot.zone != "bench":
        return slot
    x, y = slot.point
    # 1080p 上抬卡的上、下白框均须横贯卡面，避免把星标或肖像亮斑当作卡框。
    for top in (y - 75, y + 48):
        band = frame.crop((x - 52, top, x + 52, top + 3))
        if np.count_nonzero((band.min(axis=2) >= 200).sum(axis=1) >= 70) < 2:
            return slot
    return replace(slot, point=(x, y - 12))


def _matching_empty_slots(icons, contrast):
    """高亮的空槽也可能略超 24。只接受有常规空槽作参照的三个灰甲占位图。"""
    if len(icons) != 3 or not (20 <= min(contrast) < 24 <= max(contrast) < 25):
        return False
    reference = icons[int(np.argmin(contrast))]
    for icon in icons:
        if (icon.shape != (54, 52, 3) or icon.dtype != np.uint8
                or icon.max() > 95 or np.ptp(icon, axis=2).max() > 14):
            return False
        # 灰甲有空领口、亮双肩和实心胸甲，下半部两侧均为暗底。
        bright = icon.mean(axis=2) >= 45
        if (bright[13:17, 20:32].mean() > 0.2 or bright[31:40, 20:32].mean() < 0.9
                or min(bright[15:26, 2:12].mean(), bright[15:26, 40:50].mean()) < 0.35
                or bright[31:42, :11].any() or bright[31:42, 41:].any()):
            return False
        # 三个固定裁剪框的中心有少量偏差。只在各自框内比对，不借用相邻格。
        if cv2.matchTemplate(icon, reference[3:-3, 3:-3], cv2.TM_CCOEFF_NORMED).max() < 0.95:
            return False
    return True


def _sale_offer(detail, name):
    """区分报价暂时读不到和明确不可售。后者不能靠等待跳过。"""
    if (not name or name in SPECIAL or detail.employee_deployment_locked()
            or detail.preparation_banner or detail.shop_open):
        return None, None, "unavailable"
    button = ui.point(detail.find("出售", area=ui.DETAIL_SELL))
    if not button:
        return None, None, "button_missing"
    icons = detail.equipped_slots()
    contrast = [icon.std(axis=(0, 1)).max() for icon in icons]
    recheck = any(value >= 24 for value in contrast)
    if recheck and not _matching_empty_slots(icons, contrast):
        return None, None, "equipment"
    price = detail.sell_price
    if price is None:
        return button, None, "price_unreadable"
    return button, price, "empty_slots" if recheck else ""


def _detail(io, frame, slot, *, scanning=False):
    stage = frame.stage
    mark = frame.slot_mark(slot.point)
    key = position(slot)

    def same_target(f):
        return (f.page == frame.page and f.stage == stage and f.gold == frame.gold
                and f.capacity == frame.capacity and available(f).get(key) == slot
                and f.slot_portrait_matches(slot.point, mark))

    for _ in range(2):
        fresh = io.frame()
        if same_target(fresh):
            break
    else:
        raise ViewChanged("打开详情前目标或棋盘已变化")
    io.emit("navigation", op="detail_open", slot=key, stage=stage, page=fresh.page.name, status="click")
    # 仅普通棋盘扫描场上角色可补一次查看。备席可能是箱子，交易与恢复也不走此路径。
    retry = (scanning and frame.page == ui.Page.BOARD and slot.zone in ("front", "back")
             and frame.gold is not None and frame.capacity is not None and not frame.halo_preview())
    previous_digest = None
    polls = 0

    def recheck(f):
        nonlocal retry, polls, previous_digest
        if not retry:
            return
        polls += 1
        try:
            e1, e2 = f.card_equipment(slot), frame.card_equipment(slot)
            unchanged = (f.page == ui.Page.BOARD and not f.halo_preview() and same_target(f)
                         and f.card_stars(slot, separate_glow=True) == frame.card_stars(slot, separate_glow=True)
                         and (e1 is None or e2 is None or e1 == e2))
        except (UnstableFrame, KeyError, ValueError):
            unchanged = False
        if not unchanged:
            retry = False
            return
        if polls < 3:
            return
        from .receipt_reader import _frame_digest
        digest = _frame_digest(f)
        if polls == 3:
            previous_digest = digest
            return
        retry = False
        if previous_digest and digest and previous_digest != digest:
            io.check()
            io.emit("navigation", op="detail_open", slot=key, stage=stage, page=f.page.name,
                    status="retry", trigger="unchanged_target", polls=polls)
            io.inspect(slot.point)

    io.inspect(slot.point)
    opened = io.wait(
        lambda f: (f.stage in (None, stage) and detail_page(f) in (ui.Page.DETAIL, ui.Page.PARTNER_DETAIL))
        or f.page == ui.Page.CHOICE,
        message=f"未确认打开角色详情（{key}）", op="detail_open", slot=key,
        **({"on_poll": recheck} if retry else {}),
    )
    if detail_page(opened) not in (ui.Page.DETAIL, ui.Page.PARTNER_DETAIL):
        raise ViewChanged(f"打开角色详情（{key}）时切入选项页")
    return opened


def _halo_target_restored(frame, front_units):
    """重启后无活帧肖像时，交叉核对同帧 HALO_FRONT→HALO_TARGET 模板匹配与透视校正后的账本肖像摘要。"""
    if not front_units or not hasattr(frame, "crop"):
        return ""
    tx, ty = ui.HALO_TARGET
    target_area = frame.crop((tx - 40, ty - 43, tx + 40, ty + 27)).astype(np.float32)
    area = frame.crop((tx - 46, ty - 56, tx + 46, ty + 40))
    if target_area.shape[0] < 37 or target_area.shape[1] < 41 or area.shape[:2] != (96, 92):
        return ""
    scored = []
    for unit in front_units:
        index = int(unit.slot[1:]) - 1
        if not (0 <= index < len(ui.HALO_FRONT) and index < len(ui.FRONT_X)):
            continue
        fx, fy = ui.HALO_FRONT[index]
        front_face = frame.crop((fx - 18, fy - 22, fx + 18, fy + 11)).astype(np.float32)
        if front_face.shape[:2] != (33, 36) or front_face.std(axis=(0, 1)).max() < 12:
            continue
        tpl = cv2.resize(front_face, (41, 37), interpolation=cv2.INTER_LINEAR)
        score = float(cv2.matchTemplate(target_area, tpl, cv2.TM_CCOEFF_NORMED).max())
        scored.append((score, unit, index))
    if not scored:
        return ""
    scored.sort(key=lambda item: item[0], reverse=True)
    best_score, best_unit, _ = scored[0]
    second_score = scored[1][0] if len(scored) > 1 else 0.0
    if best_score < ui.HALO_PORTRAIT_MIN_SCORE or best_score - second_score < 0.20:
        return ""
    dists = []
    for _, unit, index in scored:
        if not unit.portrait:
            return ""
        tilt = (ui.FRONT_X[index] - 960) / 3000
        best_dist = 256
        for dy in (-2, -1, 0, 1, 2):
            for dx in (-2, -1, 0, 1, 2):
                cx, cy = 45.5 + dx, 47.5 + dy
                transform = np.float32([[1.17, tilt, 30 - 1.17 * cx - tilt * cy],
                                        [0, 1.25, 24 - 1.25 * cy]])
                token = signature(cv2.warpAffine(area, transform, (60, 61)))
                if token:
                    best_dist = min(best_dist, (int(token, 16) ^ int(unit.portrait, 16)).bit_count())
        dists.append((best_dist, unit.slot))
    dists.sort(key=lambda item: item[0])
    best_dist, dist_slot = dists[0]
    second_dist = dists[1][0] if len(dists) > 1 else 256
    if dist_slot != best_unit.slot or best_dist > 36 or second_dist - best_dist < 32:
        return ""
    return best_unit.slot


class Roster:
    """详情只提供姓名与资格，后续每帧独立确认卡位、星级、装备和肖像。"""

    def __init__(self):
        self.stage = None
        self.overflow = False
        self.entries = {}
        self.vacated = set()
        self.placed = set()
        self.moved_from = {}
        self.cache = ScanCache()

    def restore(self, facts):
        self.stage = facts["stage"]
        self.overflow = facts.get("page") == "BENCH_FULL"
        self.entries.clear()
        self.vacated.clear()
        self.placed.clear()
        self.moved_from.clear()
        for data in facts.get("pieces", ()):
            if data.get("portrait"):
                unit = Piece(**{**data, "equipment": tuple(data.get("equipment", ()))})
                self.entries[unit.slot] = (unit, None)

    def evict(self, slot):
        """已核实出售后移除原位记录，避免同回合后续移动把已售空位当作残留同名卡。"""
        self.entries.pop(slot, None)
        self.vacated.discard(slot)
        self.placed.discard(slot)
        self.moved_from.pop(slot, None)

    def note_move(self, src, dst):
        """记录本回合已核实的移动，避免同回合后续同名卡移动把前一次腾出/占用的格位算作冲突。"""
        origin = self.moved_from.pop(src, None)
        if src in self.entries:
            self.vacated.add(src)
            origin = src
        else:
            self.placed.discard(src)
        self.vacated.discard(dst)
        if dst not in self.entries:
            self.placed.add(dst)
            if origin is not None:
                self.moved_from[dst] = origin
        else:
            self.moved_from.pop(dst, None)

    def scan(self, io, initial, *, front_only=False):
        self.stage = initial.stage
        self.overflow = initial.page == ui.Page.BENCH_FULL
        self.entries.clear()
        self.vacated.clear()
        self.placed.clear()
        self.moved_from.clear()
        if initial.page not in BOARDS or initial.shop_open or not initial.stage:
            return
        initial_page = initial.page
        overflow = initial_page == ui.Page.BENCH_FULL
        if overflow and (initial.gold is None or not initial.capacity):
            raise UnstableFrame("备席溢出时无法核实余额或部署人数")
        started = monotonic()
        scanned = 0
        reused = set()
        cacheable = not overflow and not front_only and not initial.halo_preview()
        slots = current_slots = available(initial)
        frame = initial
        for key, original in slots.items():
            if overflow and original.zone != "bench":
                continue
            if not original.occupied or (front_only and original.zone != "front"):
                continue
            io.check()
            if frame.page != initial_page:
                raise ViewChanged("打开详情前棋盘已变化")
            slot = current_slots.get(key)
            if (frame.stage != initial.stage or frame.capacity != initial.capacity or frame.gold != initial.gold
                    or slot != original or not frame.slot_portrait_matches(slot.point, initial.slot_mark(slot.point))):
                raise UnstableFrame("读取详情期间棋盘已变化")
            mark = frame.slot_mark(slot.point).copy()
            token = signature(mark)
            stars = frame.card_stars(slot, separate_glow=True)
            if not token or not stars:
                continue
            cached = self.cache.lookup(frame, slot, key, token, stars) if cacheable else None
            if cached:
                self.entries[key] = cached, mark
                reused.add(key)
                continue
            scanned += 1
            cost = frame.card_cost(slot)
            detail = _detail(io, frame, slot, scanning=True)
            precheck = None
            try:
                if detail_page(detail) != ui.Page.DETAIL or detail.employee_deployment_locked():
                    continue
                name = detail.employee_name(local=True)
                # 详情滑入首帧可能缺字（爻光→光）或误读白露。仅扫描补读，不设交易别名。
                if not name or name == "日露":
                    io.emit("navigation", op="detail_name", status="reread", stage=self.stage, slot=key)
                    expected = "白露" if name == "日露" else None
                    for _ in range(2):
                        fresh = io.frame()
                        if (fresh.stage not in (None, self.stage) or detail_page(fresh) != ui.Page.DETAIL
                                or fresh.employee_deployment_locked()):
                            raise ViewChanged("角色详情姓名未连续确认，已停止扫描")
                        observed = fresh.employee_name(local=True)
                        if not observed and not expected:
                            # 两帧都无姓名，按原流程跳过。刚取的第二帧就是关闭前的复核帧。
                            precheck = fresh
                            break
                        if not observed or observed == "日露" or (expected and observed != expected):
                            raise ViewChanged("角色详情姓名未连续确认，已停止扫描")
                        expected = observed
                    else:
                        detail, name = fresh, expected
                if not name:
                    continue
                name = normalize_name(name)
                role = detail.find("前台", "后台", "前后台", area=ui.DETAIL_ROLE)
                front, back = ("前" in role.text, "后" in role.text) if role else frame.card_role(slot)
                roles = ("F" if front else "") + ("R" if back else "")
                gear = frame.card_equipment(slot)
                equipment = tuple(v or "未知成品" for v in detail.equipped_names())
                sale = (_sale_offer(detail, name)[1] or None) if key.startswith("B") and gear == 0 else None
                unit = Piece(key, name, stars, gear, roles, sale, equipment, cost, token)
            finally:
                frame = close_detail(io, self.stage, detail, slot=key, precheck=precheck)
                current_slots = available(frame)
                if (frame.page != initial_page or frame.gold != initial.gold or frame.capacity != initial.capacity
                        or current_slots.get(key) != original):
                    raise ViewChanged("关闭详情时备战状态已变化")
                if not frame.slot_portrait_matches(slot.point, mark):
                    raise UnstableFrame("关闭详情后目标已变化")
            self.entries[key] = unit, mark
            if cacheable and unit.gear and frame.card_equipment(slot) == unit.gear:
                self.cache.remember_equipped(frame, slot, unit)
        io.check()
        if cacheable:
            self.cache.update(self.stage, initial_page.name, self.entries, reused)
        io.emit("scan", page=initial_page.name, stage=self.stage, scanned=scanned, reused=len(reused),
                equipped_reused=sum(bool(self.entries[k][0].gear) for k in reused),
                elapsed_ms=round((monotonic() - started) * 1000))

    def _unique_moved_match(self, frame, slot, matches, stars, gear):
        """同名多张卡均命中肖像时，若唯一候选项星级与装备件数一致、原位已空且其余同名卡仍在原位未变，则确认该移动来源。"""
        exact = [u for u in matches if u.stars == stars and u.gear == gear]
        if len(exact) != 1:
            return None
        candidate = exact[0]
        if candidate.slot.startswith("B") == (slot.zone == "bench"):
            return None
        slots = available(frame)
        if candidate.slot not in slots or slots[candidate.slot].occupied:
            return None
        if candidate.cost is not None and hasattr(frame, "card_cost") and frame.card_cost(slot) != candidate.cost:
            return None
        if candidate.roles and hasattr(frame, "card_role"):
            front, back = frame.card_role(slot)
            if ("F" if front else "") + ("R" if back else "") != candidate.roles:
                return None
        for other in matches:
            if other.slot == candidate.slot:
                continue
            original = slots.get(other.slot)
            if (original is None or not original.occupied
                    or frame.card_stars(original, separate_glow=True) != other.stars
                    or frame.card_equipment(original) != other.gear
                    or not _matches(frame, original, *self.entries[other.slot])):
                return None
        return candidate

    def _moved_copy(self, frame, slot, matches, stars, gear):
        """部署或撤回同名卡时，只接受唯一的跨区移动，其他候选须在备席原位。"""
        target = position(slot)
        if (frame.page != ui.Page.BOARD or target in self.entries
                or gear != 0 or any(u.stars != stars or u.gear != 0 or u.equipment for u in matches)):
            return None
        slots = available(frame)
        occupied = {k for k, s in slots.items() if s.occupied}
        origin = self.moved_from.get(target)
        vacated = (self.entries.keys() - occupied) - (self.vacated - {origin})
        extra = {k for k in ((occupied - self.entries.keys()) - (self.placed - {target}))
                 if k == target or slots[k].zone != "bench"
                 or frame.card_stars(slots[k], separate_glow=True) is not None}
        if extra != {target} or len(vacated) != 1:
            return None
        source = vacated.pop()
        if source not in slots or not any(u.slot == source for u in matches):
            return None
        if not source.startswith(("F", "R") if slot.zone == "bench" else "B"):
            return None
        for unit in matches:
            if unit.slot == source:
                continue
            original = slots[unit.slot]
            if (original.zone != "bench" or frame.card_stars(original, separate_glow=True) != stars
                    or frame.card_equipment(original) != 0
                    or not _matches(frame, original, *self.entries[unit.slot])):
                return None
        return self.entries[source][0]

    def _equipped_copy(self, frame, slot, stars, matches):
        """只认后台唯一撤回的带装卡。原备席同名裸卡须仍在原位，并能互证肖像。"""
        target = position(slot)
        slots = available(frame)
        occupied = {k for k, s in slots.items() if s.occupied}
        origin = self.moved_from.get(target)
        vacated = (self.entries.keys() - occupied) - (self.vacated - {origin})
        if ((occupied - self.entries.keys()) - (self.placed - {target})) != {target} or len(vacated) != 1:
            return None
        source = vacated.pop()
        if source not in slots or not source.startswith("R"):
            return None
        unit = self.entries[source][0]
        gear_confirmed = len(unit.equipment) == 1 and (
            unit.gear == 1 or (unit.gear == 0 and unit.equipment[0] != "未知成品")
        )
        if (not gear_confirmed or unit.stars != stars or unit.cost is None
                or "R" not in unit.roles or any(p.name != unit.name for p in matches)):
            return None
        copies = [p for p, _ in self.entries.values() if p.name == unit.name and p.slot != source]
        if len(copies) != 1:
            return None
        other = copies[0]
        if (not other.slot.startswith("B") or other.gear != 0 or other.equipment
                or (other.stars, other.cost, other.roles) != (stars, unit.cost, unit.roles)):
            return None
        original = slots[other.slot]
        if frame.card_equipment(original) != 0 or frame.card_stars(original, separate_glow=True) != stars:
            return None
        for card in (slot, original):
            front, back = frame.card_role(card)
            if frame.card_cost(card) != unit.cost or ("F" if front else "") + ("R" if back else "") != unit.roles:
                return None
        if frame.slot_portrait_score(slot.point, frame.slot_mark(original.point)) < 0.90:
            return None
        # 备席格中心取整可能相差一像素。仍要求命中原备席摘要，且不能命中异名卡。
        x, y = slot.point
        tokens = {signature(frame.slot_mark((x + dx, y))) for dx in (-1, 0, 1)}
        hits = {p.slot for p, _ in self.entries.values() if p.portrait and any(
            token and (int(token, 16) ^ int(p.portrait, 16)).bit_count() <= 24 for token in tokens)}
        if other.slot in hits and hits <= {other.slot, source}:
            return unit
        return None

    def _restored_bench(self, frame, slot, stars):
        """重启后原位肖像未命中时，避免灰度和缩小图像两次取整翻转微弱的明暗差。"""
        # 溢出解除时原位可能已经自动补入新卡，不能据此追认原角色。
        if self.overflow or frame.page not in (ui.Page.BOARD, ui.Page.RAIL_SHOP) or slot.zone != "bench":
            return None
        unit, mark = self.entries[position(slot)]
        if (mark is not None or unit.stars != stars or unit.gear != 0 or unit.equipment
                or not unit.roles or unit.cost is None or frame.card_equipment(slot) != 0
                or frame.card_cost(slot) != unit.cost or not hasattr(frame, "card_role")):
            return None
        front, back = frame.card_role(slot)
        if ("F" if front else "") + ("R" if back else "") != unit.roles:
            return None
        # 不改变账本摘要和 24 位门槛。只接受唯一匹配且仍在原位的角色。
        token = signature(frame.slot_mark(slot.point).astype(np.float32))
        if not token:
            return None
        matches = [u for u, _ in self.entries.values()
                   if u.portrait and (int(token, 16) ^ int(u.portrait, 16)).bit_count() <= 24]
        return unit if matches == [unit] else None

    def restored_deployment(self, frame, src, dst):
        """仅在整盘占用符合预期后，用原备席摘要独立验证上场格。"""
        if self.stage != frame.stage or not src.startswith("B") or src not in self.entries:
            return None
        slots = available(frame)
        if (src not in slots or slots[src].occupied or dst not in slots or not slots[dst].occupied
                or dst in self.entries or frame.page != ui.Page.BOARD):
            return None
        slot = slots[dst]
        return self._restored_field(frame, slot, frame.card_stars(slot, separate_glow=True), source=src)

    def _restored_field(self, frame, slot, stars, *, source=None):
        """把场上卡还原到备席视角。跨格只核对已通过全盘占用检查的指定来源。"""
        if self.overflow or frame.page not in (ui.Page.BOARD, ui.Page.RAIL_SHOP) or slot.zone not in ("front", "back"):
            return None
        key = position(slot)
        if slot.zone == "front" and frame.page != ui.Page.BOARD:
            return None
        unit, mark = self.entries[source or key]
        if (mark is not None or not unit.portrait or unit.stars != stars or unit.gear is None
                or not unit.roles or key[0] not in unit.roles or unit.cost is None
                or frame.card_equipment(slot) != unit.gear or frame.card_cost(slot) != unit.cost
                or not hasattr(frame, "card_role") or not hasattr(frame, "crop")):
            return None
        front, back = frame.card_role(slot)
        if ("F" if front else "") + ("R" if back else "") != unit.roles:
            return None
        x, y = slot.point
        # 上抬量来自当前格的上下白框，与星级和站位读数使用相同坐标系。
        y -= frame._card_lift(slot) if hasattr(frame, "_card_lift") else 0
        area = frame.crop((x - 46, y - 56, x + 46, y + 40))
        aligned = (_back_as_bench if slot.zone == "back" else _front_as_bench)(area, x)
        tokens = [token for dy in (-4, 0, -8, -12, 4, 8) for dx in (0, -1, 1, -2, 2, -3, 3)
                  if (token := signature(aligned[25 + dy:86 + dy, 16 + dx:76 + dx]))]
        if not tokens:
            return None
        best = min((int(t, 16) ^ int(unit.portrait, 16)).bit_count() for t in tokens)
        if best > 32:
            return None
        threshold = max(48, best + 24)
        slots = None
        for other, _ in self.entries.values():
            if other.slot == unit.slot or not other.portrait:
                continue
            dist = min((int(t, 16) ^ int(other.portrait, 16)).bit_count() for t in tokens)
            if dist <= threshold:
                if other.name != unit.name:
                    return None
                if slots is None:
                    slots = available(frame)
                other_slot = slots.get(other.slot)
                if (other_slot is None or not other_slot.occupied
                        or frame.card_stars(other_slot, separate_glow=True) != other.stars
                        or frame.card_equipment(other_slot) != other.gear):
                    return None
        return replace(unit, slot=key, sale=None) if source else unit

    def identify(self, frame, slot):
        if not slot.occupied or self.stage != frame.stage:
            return None
        key = position(slot)
        stars = frame.card_stars(slot, separate_glow=True)
        if not stars:
            return None
        if key in self.entries and _matches(frame, slot, *self.entries[key]):
            matches = [self.entries[key][0]]
        else:
            matches = [unit for unit, mark in self.entries.values()
                       if unit.slot != key and _matches(frame, slot, unit, mark)]
            if frame.page == ui.Page.RAIL_SHOP and slot.zone == "bench" and key in self.entries:
                # 叠层只验收备席上场。仍在原格的备席卡可能因取整误中相邻同名卡，
                # 只有其他候选都是等价备席副本时，才用浮点摘要复核原格的唯一匹配。
                original = self.entries[key][0]
                if all(u.slot.startswith("B") and replace(u, slot=key, portrait=original.portrait) == original
                       for u in matches):
                    return self._restored_bench(frame, slot, stars)
        if not matches and key in self.entries:
            if slot.zone == "bench":
                return self._restored_bench(frame, slot, stars)
            return self._restored_field(frame, slot, stars)
        if len({u.name for u in matches}) > 1 and hasattr(frame, "card_cost"):
            cost = frame.card_cost(slot)
            if cost is not None:
                matches = [u for u in matches if u.cost is None or u.cost == cost]
        if len({u.name for u in matches}) > 1 and hasattr(frame, "slot_portrait_score"):
            # 相似肖像可能让低门槛匹配顺带命中相邻格；只有最高分明显、足以区分
            # 不同角色时才采用，否则保留原来的歧义拒绝。
            by_name: dict[str, tuple[float, list]] = {}
            for unit, mark in self.entries.values():
                if unit not in matches:
                    continue
                if mark is None:
                    return None
                score = float(frame.slot_portrait_score(slot.point, mark))
                if not np.isfinite(score):
                    return None
                best, group = by_name.get(unit.name, (-1.0, []))
                group.append(unit)
                by_name[unit.name] = (max(best, score), group)
            ranked = sorted(by_name.values(), key=lambda item: item[0], reverse=True)
            if len(ranked) >= 2 and ranked[0][0] >= 0.85 and ranked[0][0] - ranked[1][0] >= 0.12:
                matches = ranked[0][1]
        if len({u.name for u in matches}) > 1:
            return None
        gear = frame.card_equipment(slot)
        unit = (self._unique_moved_match(frame, slot, matches, stars, gear)
                if len(matches) > 1 and frame.page == ui.Page.BOARD
                and (key not in self.entries or self.entries[key][0].name != matches[0].name)
                and not self.overflow
                else None)
        if unit is not None:
            pass
        elif (gear == 1 and frame.page == ui.Page.BOARD and slot.zone == "bench"
                and key not in self.entries and not self.overflow
                and (len(matches) != 1 or matches[0].slot.startswith("B") and matches[0].gear == 0)):
            unit = self._equipped_copy(frame, slot, stars, matches)
        elif not matches:
            return None
        else:
            unit = matches[0] if len(matches) == 1 else self._moved_copy(frame, slot, matches, stars, gear)
        if unit is None:
            return None
        unchanged = gear == unit.gear and stars == unit.stars
        keep_equipment = unchanged or (
            stars == unit.stars and unit.slot.startswith(("F", "R"))
            and (slot.zone == "bench" or unit.slot == key)
            and field_underread(unit.gear, unit.equipment, gear)
        )
        return replace(unit, slot=key, stars=stars, gear=gear,
                       sale=unit.sale if unit.slot == key and unchanged else None,
                       equipment=unit.equipment if keep_equipment else ())

    def halo_target(self, frame):
        if frame.halo_target_face is None:
            return ""
        candidates = []
        restored_front = []
        has_live = False
        for unit, mark in self.entries.values():
            if not unit.slot.startswith("F"):
                continue
            if mark is not None:
                has_live = True
                score, = frame.halo_portrait_scores((ui.HALO_TARGET,), mark)
                if score >= ui.HALO_PORTRAIT_MIN_SCORE:
                    candidates.append(unit.slot)
            else:
                restored_front.append(unit)
                token = signature(frame.halo_target_face)
                if token and (int(token, 16) ^ int(unit.portrait, 16)).bit_count() <= 24:
                    candidates.append(unit.slot)
        if len(candidates) == 1:
            return candidates[0]
        if not candidates and not has_live and restored_front:
            return _halo_target_restored(frame, restored_front)
        return ""

    def collapsed_view(self, frame, state, target):
        """花园收起后只核对上场位置和全盘占用，不开放棋盘动作。"""
        if (not frame.collapsed_preparation or frame.stage != self.stage or frame.shop_open
                or frame.preparation_banner or not frame.capacity or frame.duplicate_deployment()):
            return state
        slots = frame.slots()
        if not slots or not frame.field_count_matches(slots):
            return state
        occupied, empty, pieces = [], [], []
        for slot in slots:
            if slot.blocked or slot.point in frame.locked_bench_slots:
                return state
            key = position(slot)
            if not slot.occupied:
                empty.append(key)
                continue
            stars = frame.card_stars(slot, separate_glow=True)
            gear = frame.card_equipment(slot)
            occupied.append((slot.zone, slot.index + 1, stars, gear))
            if key == target:
                unit = self.identify(frame, slot)
                if unit and unit.cost is not None and frame.card_cost(slot) == unit.cost:
                    pieces.append(unit)
        return replace(state, gold=frame.gold, level=frame.level, exp=frame.experience,
                       capacity=frame.capacity, pieces=tuple(pieces), occupied=tuple(occupied),
                       empty=tuple(empty), allowed=())

    def rail_view(self, frame, state):
        """开拓商店启动页遮住前台和人数。只读下方两排，不提供任何操作。"""
        if (not self.entries or self.stage != frame.stage or frame.shop_open
                or not frame.has("星穹列车", area=ui.RAIL_LAUNCH, contains=True)):
            return state
        slots = [s for s in frame.slots() if s.zone in ("back", "bench")]
        if not slots:
            return state
        pieces, empty, occupied = [], [], []
        for slot in slots:
            if slot.blocked or slot.point in frame.locked_bench_slots:
                return replace(state, rail_issue=("rail_blocked", position(slot)))
            if not slot.occupied:
                empty.append(position(slot))
                continue
            card = _rail_card(frame, slot)
            unit = self.identify(frame, card)
            if unit is None:
                return replace(state, rail_issue=("rail_identity", position(slot)))
            # 上抬时下方装备栏可能留在原处，两个读数冲突时不得按无装备放行。
            if unit.gear is None or (card != slot and frame.card_equipment(slot) != unit.gear):
                return replace(state, rail_issue=("rail_gear", position(slot)))
            if unit.cost is None or frame.card_cost(card) != unit.cost:
                return replace(state, rail_issue=("rail_cost", position(slot)))
            pieces.append(unit)
            occupied.append((slot.zone, slot.index + 1, unit.stars, unit.gear))
        return replace(state, gold=frame.gold, level=frame.level, exp=frame.experience,
                       pieces=tuple(pieces), empty=tuple(empty), occupied=tuple(occupied),
                       move_refused=frame.duplicate_deployment(), allowed=())

    def _bench_overlay_view(self, frame, state):
        if not self.entries or self.stage != frame.stage or frame.shop_open:
            return state
        bench = frame.bench_slots()
        if not bench:
            return state
        empty, occupied = [], []
        for slot in bench:
            if slot.blocked or slot.point in frame.locked_bench_slots:
                return state
            if not slot.occupied:
                empty.append(position(slot))
                continue
            stars = frame.card_stars(slot, separate_glow=True)
            gear = frame.card_equipment(slot)
            occupied.append((slot.zone, slot.index + 1, stars, gear))
        return replace(state, gold=frame.gold, level=frame.level, exp=frame.experience,
                       empty=tuple(empty), occupied=tuple(occupied))

    def bench_overlay_view(self, frame, state):
        """遮住前台和人数的事件选择叠层共用备席与资源读取。"""
        if frame.page == ui.Page.DRAGON_BOND and not all(frame.dragon_bond_heading):
            return state
        return self._bench_overlay_view(frame, state)

    def dragon_bond_view(self, frame, state):
        """双龙吟选择层遮住前台和人数。只读可见的备席和资源，保留选项。"""
        if not all(frame.dragon_bond_heading):
            return state
        return self._bench_overlay_view(frame, state)

    def svarog_view(self, frame, state):
        """机心巧匠改装选择层遮住前台和人数。只读可见的备席和资源，保留选项。"""
        return self._bench_overlay_view(frame, state)

    def ranger_view(self, frame, state):
        """巡海游侠任命选择层遮住前台和人数。只读可见的备席和资源，保留选项。"""
        return self._bench_overlay_view(frame, state)

    def hack_view(self, frame, state):
        """我来当（？）策划骇入选择层遮住前台和人数。只读可见的备席和资源，保留选项。"""
        return self._bench_overlay_view(frame, state)

    def enrich(self, frame, state):
        slots = available(frame)
        pieces = tuple(u for s in slots.values() if (u := self.identify(frame, s)))
        empty = tuple(k for k, s in slots.items() if not s.occupied)
        actions = list(state.allowed)
        if any(u.sale for u in pieces):
            actions.append("s")
        if frame.page == ui.Page.BENCH_FULL:
            if (state.capacity and state.capacity[0] < state.capacity[1]
                    and any(pos[0] in unit.roles for pos in empty if pos[0] in "FR"
                            for unit in pieces if unit.slot.startswith("B"))):
                actions.append("mv")
        elif pieces and empty:
            actions.append("mv")
            if (any(x.startswith("B") for x in empty) and any(u.slot.startswith("B") for u in pieces)
                    and any(not u.slot.startswith("B") for u in pieces)):
                actions.append("swap")
        marks = tuple((key, signature(frame.slot_mark(slot.point))) for key, slot in slots.items()
                      if self.overflow and key.startswith("B") and slot.occupied)
        return replace(state, pieces=pieces, empty=empty, allowed=tuple(actions), bench_marks=marks,
                       move_refused=frame.duplicate_deployment())


class EquipmentCheckRoster(Roster):
    """仅读取人工确认的原盘面，不改变派发或普通回执识别。"""

    def __init__(self, source, target):
        super().__init__()
        self.source, self.target = source, target

    def identify(self, frame, slot):
        key = position(slot)
        if (frame.page != ui.Page.BOARD or frame.stage != self.stage or not slot.occupied
                or key not in self.entries):
            return super().identify(frame, slot)
        unit, _ = self.entries[key]
        if key == self.target and _matches(frame, slot, unit, None):
            # 原位直接命中时沿用通常判据，只有透视补读才要求额外的费用证据。
            return super().identify(frame, slot)
        card = _rail_card(frame, slot)
        if key == self.target:
            # 移动保留备席肖像。用原卡复核，不借用仍在场的同名副本。
            reference = replace(unit, slot=self.source)
        elif card != slot:
            reference = unit
        else:
            return super().identify(frame, slot)
        if (unit.cost is None or frame.card_cost(card) != unit.cost
                or frame.card_stars(card, separate_glow=True) != unit.stars
                or unit.gear is None or frame.card_equipment(card) != unit.gear
                or (card != slot and frame.card_equipment(slot) != unit.gear)
                or not _matches(frame, card, reference, None)):
            return None
        return unit


def send(op, before, frame, io):
    if op.code == "mv":
        src, dst = op.arg
        source = io.ensure_target(frame, src, before)
        target = io.slot(frame, dst)
        if target.occupied or dst not in before.empty or frame.duplicate_deployment():
            raise NotSent("目标已占用或上次提示尚未消失")
        io.drag(source.point, target.point)
        return
    key = f"B{op.arg}"
    slot = io.ensure_target(frame, key, before)
    unit = next(u for u in before.pieces if u.slot == key)
    if not unit.sale or unit.gear != 0:
        raise NotSent("缺少有效出售报价或角色带有装备")

    try:
        button = _confirm_sale(io, frame, slot, unit, before.stage)
    except NotSent:
        raise
    except AdvisorError as error:
        # 预检仅查看详情。即使关面板失败，也不能把未点击的出售记成回执不明。
        raise NotSent(f"出售尚未派发，{error}") from error
    except (ConnectionError, TimeoutError) as error:
        raise NotSent("出售预检时连接中断或超时，未点击出售") from error
    io.click(button)


def _confirm_sale(io, frame, slot, unit, stage):
    key = unit.slot
    expected_name = normalize_name(unit.name)
    detail = _detail(io, frame, slot)
    previous = None
    previous_empty_slots = False
    # 详情滑入时价格可能漏读，按钮中心也可能漂移。只补读，不重开详情或重发交易。
    for polls in range(1, 6):
        if polls > 1:
            detail = io.frame()
        if detail.stage not in (None, stage) or detail_page(detail) != ui.Page.DETAIL:
            reason = "panel_changed"
            break
        observed_name = normalize_name(detail.employee_name(local=True) or "")
        if not observed_name and polls == 1:
            previous = None
            io.emit("navigation", op="sale_check", status="reread", trigger="identity_unreadable",
                    stage=stage, slot=key, polls=polls)
            continue
        if observed_name != expected_name:
            reason = "identity"
            break
        button, price, reason = _sale_offer(detail, expected_name)
        if not button:
            if reason == "equipment" and polls == 1:
                previous = None
                io.emit("navigation", op="sale_check", status="reread", trigger=reason,
                        stage=stage, slot=key, polls=polls)
                continue
            break
        if price is None:
            previous = None
        elif price != unit.sale:
            reason = "price_changed"
            break
        elif button == previous:
            extra = {"trigger": "empty_slots"} if previous_empty_slots or reason == "empty_slots" else {}
            io.emit("navigation", op="sale_check", status="verified", stage=stage, slot=key, polls=polls, **extra)
            return button
        else:
            previous_empty_slots = reason == "empty_slots"
            reason = "button_moved" if previous else "awaiting_confirmation"
            previous = button
        if reason != "awaiting_confirmation" and polls < 5:
            io.emit("navigation", op="sale_check", status="reread", trigger=reason,
                    stage=stage, slot=key, polls=polls)
    io.emit("navigation", op="sale_check", status="rejected", trigger=reason,
            stage=stage, slot=key, polls=polls)
    io.roster.cache.invalidate()
    if detail.stage in (None, stage) and detail_page(detail) in (ui.Page.DETAIL, ui.Page.PARTNER_DETAIL):
        close_detail(io, stage, detail, slot=key)
    raise NotSent("出售前未能连续确认姓名、装备、报价和出售按钮")


def inspect_slot_equipment(io, frame, slot_key, expected_name):
    """在线执行模式下，只读打开目标详情面板核对真实装备件数和名称。"""
    if frame.page != ui.Page.BOARD:
        return None, None, None
    slot = available(frame).get(slot_key)
    if slot is None or not slot.occupied:
        return None, None, None
    stage = frame.stage
    detail = _detail(io, frame, slot)
    gear, equipment = None, None
    closed = None
    try:
        if detail_page(detail) == ui.Page.DETAIL and not detail.employee_deployment_locked():
            name = detail.employee_name(local=True)
            if name and normalize_name(name) == expected_name:
                icons = detail.equipped_slots()
                contrast = [float(icon.std(axis=(0, 1)).max()) for icon in icons]
                if icons:
                    if any(c >= 24 for c in contrast) and _matching_empty_slots(icons, contrast):
                        gear, equipment = 0, ()
                    else:
                        gear = sum(1 for c in contrast if c >= 28)
                        equipment = tuple(v or "未知成品" for v in detail.equipped_names())
    finally:
        closed = close_detail(io, stage, detail, slot=slot_key)
    if closed is None or closed.page != ui.Page.BOARD or closed.stage != stage:
        return None, None, closed
    return gear, equipment, closed


def inspect_slot_identity(io, frame, slot_key, expected_name):
    """在线执行模式下，只读打开目标详情面板核对姓名。始终关闭面板。"""
    if frame.page != ui.Page.BOARD:
        return False, None
    slot = available(frame).get(slot_key)
    if slot is None or not slot.occupied:
        return False, None
    stage = frame.stage
    detail = _detail(io, frame, slot)
    matched = False
    closed = None
    try:
        if detail_page(detail) == ui.Page.DETAIL and not detail.employee_deployment_locked():
            name = detail.employee_name(local=True)
            matched = bool(name) and normalize_name(name) == expected_name
    finally:
        closed = close_detail(io, stage, detail, slot=slot_key)
    if closed is None or closed.page != ui.Page.BOARD or closed.stage != stage:
        return False, closed
    return matched, closed


BENCH_OVERLAY_SPECS = {
    "DRAGON_BOND": ("dragon_bond", "双龙吟", ("F",), "丹恒·饮月"),
    "SVAROG_MODIFICATION": ("svarog", "机心巧匠改装", ("F", "R"), "克拉拉"),
    "RANGER": ("ranger", "巡海游侠任命", ("F", "R"), "不死途"),
    "HACK": ("hack", "骇入效果", ("F",), "银狼LV.999"),
    "DANCE": ("overlay", None, ("F", "R"), None),
    "DRAGON_CLEANSE": ("overlay", None, ("F", "R"), None),
    "HALO_MENTOR": ("overlay", None, ("F", "R"), None),
}
BENCH_OVERLAY_PAGES = frozenset(BENCH_OVERLAY_SPECS)


def receipt(op, before, after):
    if op.code == "mv" and after.page == "PREP_COLLAPSED":
        return _collapsed_move(op, before, after)
    if op.code == "mv" and after.page == "RAIL_SHOP":
        return "unknown" if rail_move_issue(op, before, after) else "verified"
    if op.code == "mv" and after.page in BENCH_OVERLAY_PAGES:
        return "unknown" if bench_overlay_move_issue(op, before, after) else "verified"
    if before["page"] == "BENCH_FULL" and after.page == "BOARD":
        # 溢出解除时仍按原节点、原位置和余额验收。
        after = replace(after, page="BENCH_FULL")
    if after.stage != before["stage"] or after.page != before["page"]:
        return "unknown"
    if before["page"] == "BENCH_FULL":
        key = op.arg[0] if op.code == "mv" else f"B{op.arg}"
        old = dict(before.get("bench_marks", ())).get(key)
        new = dict(after.bench_marks).get(key)
        # 奖励可能自动补入刚腾出的备席。原肖像明确消失后，仍须核对到账或部署人数与目标。
        if (old and new and (int(old, 16) ^ int(new, 16)).bit_count() > 48
                and not any(p.slot == key for p in after.pieces)):
            after = replace(after, empty=(*after.empty, key))
    if op.code == "mv":
        if after.move_refused and not before.get("move_refused"):
            if replace(after, move_refused=False).facts() == before:
                return "no_effect"
        return move_receipt(op, before, after)
    key = f"B{op.arg}"
    old = next((u for u in before["pieces"] if u["slot"] == key), None)
    if (old and old["sale"] and key in after.empty and before["gold"] is not None
            and after.gold == before["gold"] + old["sale"] and after.capacity
            and list(after.capacity) == before["capacity"]):
        return "verified"
    return "unknown"


def _collapsed_move(op, before, after):
    src, dst = op.arg
    if (before["page"] != "BOARD" or not src.startswith("B") or not dst.startswith("F")
            or dst not in before["empty"] or after.allowed or after.move_refused or len(after.pieces) != 1
            or after.gold is None or after.gold != before["gold"] or after.level is None
            or after.level != before["level"] or not after.exp or list(after.exp) != before["exp"]):
        return "unknown"
    old = next((p for p in before["pieces"] if p["slot"] == src), None)
    unit, = after.pieces
    if (not old or "F" not in old["roles"] or not unit.portrait or unit.portrait != old["portrait"]
            or unit.cost is None or unit.cost != old["cost"] or unit.gear is None):
        return "unknown"
    zones = {"front": "F", "back": "R", "bench": "B"}
    expected = {zones[z] + str(i): (stars, gear) for z, i, stars, gear in before["occupied"] or ()}
    actual = {zones[z] + str(i): (stars, gear) for z, i, stars, gear in after.occupied or ()}
    if dst in expected or expected.get(src) != (old["stars"], old["gear"]):
        return "unknown"
    expected[dst] = expected.pop(src)
    if actual != expected or set(after.empty) != (set(before["empty"]) - {dst}) | {src}:
        return "unknown"
    return move_receipt(op, before, replace(after, page="BOARD"))


def rail_move_issue(op, before, after):
    """只验收备席到后台的上场。返回未通过的条件和卡位，供回执和恢复日志共用。"""
    src, dst = op.arg
    if after.rail_issue is not None:
        return after.rail_issue
    capacity = before["capacity"]
    if (before["page"] != "BOARD" or not after.stage or after.stage != before["stage"]
            or not src.startswith("B") or not dst.startswith("R") or dst not in before["empty"]
            or not capacity or capacity[0] >= capacity[1] or after.move_refused or after.allowed):
        return "rail_context", dst
    if not after.pieces:
        return "rail_rows_unreadable", dst
    if (after.gold is None or after.gold != before["gold"]
            or after.level is None or after.level != before["level"]
            or not after.exp or list(after.exp) != before["exp"]):
        return "rail_resources", dst
    expected = {p["slot"]: p for p in before["pieces"] if p["slot"].startswith(("B", "R"))}
    occupied = {("B" if zone == "bench" else "R") + str(i): (stars, gear)
                for zone, i, stars, gear in before["occupied"] or () if zone in ("back", "bench")}
    if (src not in expected or dst in expected or "R" not in expected[src]["roles"]
            or occupied != {k: (p["stars"], p["gear"]) for k, p in expected.items()}):
        return "rail_before", src
    expected[dst] = expected.pop(src)
    empty = {k for k in before["empty"] if k.startswith(("B", "R"))}
    changed = set(after.empty) ^ ((empty - {dst}) | {src})
    changed.update({p.slot for p in after.pieces} ^ expected.keys())
    if changed or len(after.pieces) != len(expected):
        return "rail_occupancy", min(changed, default=dst)
    for unit in after.pieces:
        old = expected[unit.slot]
        if (not unit.portrait or unit.gear is None or unit.cost is None
                or (unit.name, unit.stars, unit.gear, unit.cost, unit.portrait) !=
                (old["name"], old["stars"], old["gear"], old["cost"], old["portrait"])):
            return "rail_card_changed", unit.slot
    return None


def bench_overlay_move_issue(op, before, after):
    """统一验收遮住前台和人数的事件选择叠层上的备席上场回执。"""
    src, dst = op.arg
    spec = BENCH_OVERLAY_SPECS.get(after.page)
    if spec is None:
        return "overlay_context", dst
    prefix, expected_kind, dst_prefixes, expected_name = spec
    capacity = before["capacity"]
    if (before["page"] != "BOARD" or not after.stage or after.stage != before["stage"]
            or not src.startswith("B") or not dst.startswith(dst_prefixes) or dst not in before["empty"]
            or not capacity or capacity[0] >= capacity[1] or after.move_refused
            or (expected_kind is not None and after.choice_kind != expected_kind) or not after.choices):
        return f"{prefix}_context", dst
    if after.occupied is None or not after.empty:
        return f"{prefix}_bench_unreadable", dst
    exp_ok = (after.level == 10 and before["exp"] is None and after.exp is None) or (
        bool(after.exp) and list(after.exp) == before["exp"])
    if (after.gold is None or after.gold != before["gold"]
            or after.level is None or after.level != before["level"] or not exp_ok):
        return f"{prefix}_resources", dst
    old = next((p for p in before["pieces"] if p["slot"] == src), None)
    if not old or (expected_name is not None and old["name"] != expected_name) or dst[0] not in old["roles"]:
        return f"{prefix}_unit", src
    before_bench = {(z, i, st, g) for z, i, st, g in (before["occupied"] or ()) if z == "bench"}
    expected_src = ("bench", int(src[1:]), old["stars"], old["gear"])
    if expected_src not in before_bench:
        return f"{prefix}_before", src
    expected_occ = before_bench - {expected_src}
    expected_empty = {k for k in before["empty"] if k.startswith("B")} | {src}
    if set(after.occupied) != expected_occ or set(after.empty) != expected_empty:
        return f"{prefix}_bench", src
    return None


def dragon_bond_move_issue(op, before, after):
    """只验收丹恒·饮月从备席移至前台触发双龙吟。返回未通过条件和卡位。"""
    return bench_overlay_move_issue(op, before, after)


def svarog_move_issue(op, before, after):
    """只验收克拉拉从备席上场（前台或后台）触发机心巧匠改装。返回未通过条件和卡位。"""
    return bench_overlay_move_issue(op, before, after)


def ranger_move_issue(op, before, after):
    """只验收不死途从备席上场（前台或后台）触发巡海游侠任命。返回未通过条件和卡位。"""
    return bench_overlay_move_issue(op, before, after)


def hack_move_issue(op, before, after):
    """只验收银狼LV.999从备席上场（前台）触发「我来当（？）策划」骇入效果选择层。返回未通过条件和卡位。"""
    return bench_overlay_move_issue(op, before, after)
