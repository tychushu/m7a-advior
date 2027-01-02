"""V4 的 S2 画面读取。所有报价和位置均来自当前画面。"""

import re
from functools import cached_property

import numpy as np

from .. import currency_wars_ui as ui
from ..currency_wars_strategy import Offer
from .affixes import parse_affixes
from .perception import normalize_name


def _is_shop_special_item(name: str) -> bool:
    return bool(name and (
        name in ui.WEAPON_BOXES
        or name.startswith(("阿哈·", "开拓·", "幻月·"))
        or any(name.endswith(box) for box in ui.WEAPON_BOXES)
    ))


def shop_quote(labels, local_price, *, stars, local_name=None):
    """核对同列姓名与报价。独立报价与整行冲突时保留未知。"""
    labels = sorted(labels, key=lambda label: label.point[0])
    price = int(local_price) if re.fullmatch(r"[1-9]\d?", local_price or "") else None
    # 整行 OCR 可能在姓名后多出独立的“+”。仅有合法局部报价时移除，仍核对姓名中的报价。
    if price is not None and len(labels) == 2 and labels[-1].text == "+":
        labels = labels[:-1]
    # R9u：数字结尾的姓名后，金币图标偶尔独立成 Y。只有本列姓名和
    # 价格分别复读成功才移除，不能把 LV.999 的数字当作报价。
    if (price is not None and len(labels) == 2 and labels[-1].text == "Y"
            and labels[0].text[-1:].isdigit()):
        if not local_name or normalize_name(labels[0].text) != normalize_name(local_name):
            return None
        labels = labels[:-1]
    text = "".join(label.text for label in labels)
    # 独立数字框优先，整框合并时只识别汉字后紧邻的报价。
    observed = None
    if len(labels) > 1 and (match := re.fullmatch(r"[?？]?(\d{1,2})", labels[-1].text)):
        observed = int(match[1])
        text = "".join(label.text for label in labels[:-1])
    elif match := re.search(r"(?<=[\u3400-\u9fff])[A-Za-z?？]?(\d{1,2})$", text):
        observed = int(match[1])
        text = text[:match.start()]
    if stars != 1 and price is None:
        return None
    if observed is not None:
        if price is not None and price != observed:
            return None
        price = observed
    if price is None:
        return None
    # 金币图标偶尔紧贴姓名被读成 h、Y 或数字；只处理紧邻汉字的单字符。
    text = re.sub(r"(?<=[\u3400-\u9fff])[0-9A-Za-z]$", "", text)
    name = normalize_name(ui._employee_name(text))
    if not re.fullmatch(ui.EMPLOYEE_NAME, name):
        # 整帧 OCR 偶尔漏读生僻字（如「爻光」→「光」），仅在报价已核实且无数字/加号冲突时接受局部复读姓名。
        if not local_name or re.search(r"[\d+]", text):
            return None
        candidate = re.sub(r"(?<=[\u3400-\u9fff])[0-9A-Za-z]$", "", local_name)
        reread = normalize_name(ui._employee_name(candidate))
        if not re.fullmatch(ui.EMPLOYEE_NAME, reread):
            return None
        fragment = re.sub(r"[^\u3400-\u9fffA-Za-z·.]", "", name)
        if fragment and fragment not in reread:
            return None
        name = reread
    if stars == 1 and _is_shop_special_item(name):
        legal = range(1, 21)
    else:
        legal = {1: range(1, 6), 2: range(3, 16, 3), 3: range(9, 46, 9)}.get(stars, ())
    if price not in legal:
        return None
    return name, price


BOARD_TRAIT_PANEL = (60, 200, 240, 820)
OFFICIAL_S2_TRAITS = frozenset({
    "仙舟舰队", "奇兽花园", "幻月游戏", "星间旅人", "开拓银轨", "千星商会", "云上五骁", "星核猎手",
    "小小巨人", "梦境交织", "少女乐队", "黄金大饭店", "追击", "持续伤害", "群攻", "连击", "击破",
    "召唤", "欢愉", "反击", "能量", "治疗", "守护", "双龙吟", "盗火行者", "巡海游侠", "黑市主理人",
    "机心巧匠", "幻乐之主", "连携追击", "四维狂潮", "星狩誓言", "救世主", "从师",
})


TRAIT_OCR_ALIASES = {"云上五晓": "云上五骁", "星间旅": "星间旅人"}


def trait_terms(frame, area, known=()):
    """只读取明确标注的羁绊名或已知词条，保留原始顺序。"""
    labels = sorted(frame.texts(area), key=lambda label: (label.point[1], label.point[0]))
    known = set(known)
    result = []
    for label in labels:
        raw = label.text.strip()
        text = TRAIT_OCR_ALIASES.get(raw, raw)
        if text.startswith("幻月游戏·"):
            text = "幻月游戏"
        match = re.fullmatch(r"羁绊[：:]\s*([\u3400-\u9fff·]{2,12})", text)
        name = match[1] if match else text if text in known else None
        if name and name not in result:
            result.append(name)
    return tuple(result)


def _silver_equipment_boxes(strip):
    """基础装备的灰银框有透视倾斜。核实闭合边框、内孔和深色底上的图案。"""
    import cv2

    seen = []
    silver = np.uint8((strip.min(axis=2) >= 95) & (np.ptp(strip, axis=2) <= 65))
    contours, hierarchy = cv2.findContours(silver, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for i, contour in enumerate(contours):
        parent = hierarchy[0, i, 3]
        if parent >= 0 and cv2.boundingRect(contours[parent])[2] <= 60:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if not (34 <= w <= 44 and 32 <= h <= 42 and abs(w - h) <= 7 and 19 <= y + h / 2 <= 32):
            continue
        if cv2.contourArea(contour) < w * h * 0.80:
            continue
        inner = strip[y + 4:y + h - 4, x + 4:x + w - 4]
        if parent >= 0:
            if (inner.max(axis=2) < 95).mean() >= 0.20 and inner.std(axis=(0, 1)).max() >= 24:
                seen.append((x, x + w))
                yield x, x + w
            continue
        hole = hierarchy[0, i, 2]
        if (hole >= 0 and cv2.contourArea(contours[hole]) >= w * h * 0.60
                and (inner.max(axis=2) < 95).mean() >= 0.20 and inner.std(axis=(0, 1)).max() >= 24):
            seen.append((x, x + w))
            yield x, x + w
            continue
        # 浅金/香槟边框配浅色高对比度成品图标（如追逐星辰）时，内部亮色与边框在 silver 掩码中连通而无深色内孔。
        box_mask = silver[y:y + h, x:x + w] > 0
        edges_closed = (box_mask[:3, 4:-4].any(axis=0).mean() >= 0.85
                        and box_mask[-3:, 4:-4].any(axis=0).mean() >= 0.85
                        and box_mask[4:-4, :3].any(axis=1).mean() >= 0.85
                        and box_mask[4:-4, -3:].any(axis=1).mean() >= 0.85)
        if (edges_closed and inner.std(axis=(0, 1)).max() >= 35
                and np.ptp(inner, axis=2).max() >= 80
                and (np.ptp(inner, axis=2) >= 40).mean() >= 0.15):
            seen.append((x, x + w))
            yield x, x + w
    # 浅金/暖香槟边框带层数角标的成品（如反重力皮靴左下「0」）：上边 ptp 可达 85–90 且角标深色描边会把外框切成 C 形。
    warm = np.uint8((strip.min(axis=2) >= 95) & (np.ptp(strip, axis=2) <= 90))
    contours, hierarchy = cv2.findContours(warm, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return
    for i, contour in enumerate(contours):
        parent = hierarchy[0, i, 3]
        x, y, w, h = cv2.boundingRect(contour)
        if not (34 <= w <= 44 and 32 <= h <= 42 and abs(w - h) <= 7 and 19 <= y + h / 2 <= 32):
            continue
        cx = x + w / 2
        if any(abs((lo + hi) / 2 - cx) <= 8 for lo, hi in seen):
            continue
        if parent >= 0:
            # 装备框与宽卡底装饰/光效连成一体时（如双龙吟祥云底纹下的天基轨道炮），仅核验宽父轮廓内的闭合深色内孔。
            if cv2.boundingRect(contours[parent])[2] <= 60:
                continue
            if cv2.contourArea(cv2.convexHull(contour)) < w * h * 0.70:
                continue
            bx0, by0 = max(0, x - 2), max(0, y - 2)
            bx1, by1 = min(strip.shape[1], x + w + 2), min(strip.shape[0], y + h + 2)
            box_mask = warm[by0:by1, bx0:bx1] > 0
            if box_mask.shape[0] < 12 or box_mask.shape[1] < 12:
                continue
            edge_cov = (
                float(box_mask[:4, 4:-4].any(axis=0).mean()),
                float(box_mask[-4:, 4:-4].any(axis=0).mean()),
                float(box_mask[4:-4, :4].any(axis=1).mean()),
                float(box_mask[4:-4, -4:].any(axis=1).mean()),
            )
            inner = strip[y + 4:y + h - 4, x + 4:x + w - 4]
            if (min(edge_cov) >= 0.85 and inner.size
                    and (inner.max(axis=2) < 95).mean() >= 0.20
                    and inner.std(axis=(0, 1)).max() >= 35
                    and np.ptp(inner, axis=2).max() >= 80
                    and (np.ptp(inner, axis=2) >= 40).mean() >= 0.15):
                seen.append((x, x + w))
                yield x, x + w
            continue
        if cv2.contourArea(cv2.convexHull(contour)) < w * h * 0.80:
            continue
        box_mask = warm[y:y + h, x:x + w] > 0
        edge_cov = sorted((
            float(box_mask[:3, 4:-4].any(axis=0).mean()),
            float(box_mask[-3:, 4:-4].any(axis=0).mean()),
            float(box_mask[4:-4, :3].any(axis=1).mean()),
            float(box_mask[4:-4, -3:].any(axis=1).mean()),
        ))
        edges_closed = edge_cov[0] >= 0.70 and edge_cov[1] >= 0.85
        inner = strip[y + 4:y + h - 4, x + 4:x + w - 4]
        if (edges_closed and inner.std(axis=(0, 1)).max() >= 35
                and np.ptp(inner, axis=2).max() >= 80
                and (np.ptp(inner, axis=2) >= 40).mean() >= 0.15):
            seen.append((x, x + w))
            yield x, x + w


def _colored_equipment_centers(strip):
    """特殊改件的边框不一定是金色。只认可完整方框，排除文字。"""
    import cv2

    edges = np.uint8((strip.max(axis=2) >= 180) & (np.ptp(strip, axis=2) >= 45))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        bx, by, w, h = cv2.boundingRect(contour)
        if (32 <= w <= 42 and 32 <= h <= 42 and abs(w - h) <= 4
                and cv2.contourArea(contour) >= w * h * 0.80 and 19 <= by + h / 2 <= 32):
            yield bx + w / 2


def _is_privileged_equipment_box(strip, cx) -> bool:
    """特权（V）装备框带蓝青色发光边框和右下角白色 V 徽标，避开上方卡牌高亮光晕。"""
    h, w = strip.shape[:2]
    cx = int(round(cx))
    if cx - 19 < 0 or cx + 19 > w or h < 46:
        return False
    inner = strip[13:43, cx - 15:cx + 15]
    if inner.std(axis=(0, 1)).max() < 30:
        return False
    corner = strip[28:46, cx:cx + 19]
    white_v = (corner.min(axis=2) >= 210).mean()
    c_r, c_b = corner[:, :, 0].astype(np.int16), corner[:, :, 2].astype(np.int16)
    blue_corner = ((c_b >= 165) & (c_b - c_r >= 25)).mean()
    edges = np.concatenate([
        strip[42:46, cx - 17:cx + 17].reshape(-1, 3),
        strip[14:44, cx - 19:cx - 15].reshape(-1, 3),
        strip[14:44, cx + 15:cx + 19].reshape(-1, 3),
    ])
    e_r, e_b = edges[:, 0].astype(np.int16), edges[:, 2].astype(np.int16)
    blue_edge = ((e_b >= 170) & (e_b - e_r >= 25)).mean()
    return bool(white_v >= 0.12 and blue_corner >= 0.15 and blue_edge >= 0.18)


def _privileged_equipment_centers(strip, center) -> list[float]:
    return [cx for offset in (-1.0, -0.5, 0.0, 0.5, 1.0)
            if _is_privileged_equipment_box(strip, cx := center + offset * 41.5)]


def _privileged_aligned_count(strip, center) -> int:
    priv = _privileged_equipment_centers(strip, center)
    return max((n for n in range(1, 4)
                if all(any(abs(cx - (center + (i - (n - 1) / 2) * 41.5)) <= 6 for cx in priv)
                       for i in range(n))), default=0)


def _mixed_equipment_pair(strip, center, gold_center):
    """单件金边偏在一侧时，核实另一侧的基础装备/浅金成品或特权装备和金边自身的完整方框。"""
    offset = 20.75 if gold_center > center else -20.75
    others = [cx for lo, hi in _silver_equipment_boxes(strip)
              if abs((cx := (lo + hi) / 2) - center) <= 63 and abs(cx - gold_center) > 6]
    other_silver = len(others) == 1 and abs(others[0] - (center - offset)) <= 6
    other_priv = not others and _is_privileged_equipment_box(strip, center - offset)
    if not (other_silver or other_priv):
        return False
    other_center = others[0] if other_silver else center - offset
    colored = [cx for cx in _colored_equipment_centers(strip) if abs(cx - center) <= 63]
    return bool(colored) and all(abs(cx - (center + offset)) <= 6 and abs(cx - gold_center) <= 4
                                 and abs(abs(cx - other_center) - 41.5) <= 5 for cx in colored)


def _aligned_equipment_pair(band, center, gold):
    """金色图案宽度歧义时，复核两个居中图标的外沿和中缝，拒绝邻卡或整片高纹理。"""
    import cv2

    # 两件框以外若仍有第三件范围内的金边，不能只按中心纹理判两件。
    distances = np.abs(np.flatnonzero(gold.sum(axis=0) >= 2) - center)
    if np.any((distances > 47.5) & (distances <= 63)):
        return False
    gray = cv2.cvtColor(band.astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
    vertical = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0))
    edges = vertical + np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    columns = np.flatnonzero((edges > 60).sum(axis=0) >= 4)
    strong = np.flatnonzero((vertical > 60).sum(axis=0) >= band.shape[0] * 0.65)
    for group in np.split(columns, np.flatnonzero(np.diff(columns) > 6) + 1):
        if not group.size or abs(group[0] - center + 41.5) > 6 or abs(group[-1] - center - 41.5) > 6:
            continue
        if all(np.any(np.abs(strong - (center + dx)) <= 5) for dx in (-41.5, 0, 41.5)):
            return True
    return False


def _three_frame_edges(strip, center):
    """银框受光效影响断开时，核实三格外沿、两道中缝、上下边及每格内部纹理。"""
    import cv2

    gray = cv2.cvtColor(strip, cv2.COLOR_RGB2GRAY).astype(np.float32)
    vertical = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0))
    strong = np.flatnonzero((vertical[13:43] > 60).sum(axis=0) >= 19)
    if not all(np.any(abs(strong - (center + offset * 41.5)) <= 6) for offset in (-1.5, -.5, .5, 1.5)):
        return False
    horizontal = np.abs(cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    for offset in (-1, 0, 1):
        x = round(center + offset * 41.5)
        rows = (horizontal[:, x-15:x+15] > 60).sum(axis=1)
        if (rows[2:16].max() < 19 or rows[34:49].max() < 19
                or gray[14:34, x-13:x+13].std() < 20):
            return False
    return True


def _mixed_row_count(strip, center, groups):
    """前台混色框：金色只占局部时，要求整排格位有独立的框证据。"""
    silver = [(lo + hi) / 2 for lo, hi in _silver_equipment_boxes(strip)]
    local = [(lo, hi) for lo, hi in groups if lo <= center + 63 and hi >= center - 63]
    # 中间装备的金色图案会遮蔽两侧浅色边框；仍须独立验证三框外缘、中缝与纹理。
    if (any(abs(cx - center) <= 6 for cx in silver)
            and any(abs((lo + hi) / 2 - center) <= 6 and 29 <= hi-lo+1 <= 46 for lo, hi in local)
            and _three_frame_edges(strip, center)):
        return 3
    # 三件中两件相邻金框可能连成偏心的双件宽色带。仍需三格独立边缘或三个完整银框。
    if all(any(abs(cx - center - offset) <= 6 for cx in silver) for offset in (-41.5, 0, 41.5)):
        return 3
    if (any(abs(hi - lo + 1 - 83) <= 12 and abs(abs((hi + lo) / 2 - center) - 20.75) <= 6
            for lo, hi in local) and _three_frame_edges(strip, center)):
        return 3
    gold = [(lo + hi) / 2 for lo, hi in local if 29 <= hi - lo + 1 <= 46]
    for side in (-1, 1):
        if any(abs(cx - center - side * 41.5) <= 6 for cx in gold):
            if (any(abs(cx - center) <= 6 for cx in silver)
                    and any(abs(cx - center + side * 41.5) <= 6 for cx in silver)):
                return 3
            if _three_frame_edges(strip, center):
                return 3
    if (all(any(abs(cx - center - offset) <= 6 for cx in silver) for offset in (-20.75, 20.75))
            and all(center - 47.5 <= lo <= hi <= center + 47.5 for lo, hi in local)):
        return 2
    return 0


def equipment_count(frame, slot):
    """按金框宽度或卡片正下方的成组装备框读取件数。"""
    x, y = slot.point
    left = max(0, x - 110)
    band = frame.crop((left, y + 66, x + 110, y + 100)).astype(np.int16)
    red, green, blue = band.transpose(2, 0, 1)
    gold = (red > 165) & (green > 120) & (blue < 125) & (red - blue > 70)
    groups = []
    for column in np.flatnonzero(gold.sum(axis=0) >= 2):
        if groups and column - groups[-1][1] <= 16:
            groups[-1][1] = column
        else:
            groups.append([column, column])
    # 备席是平面卡槽，装备在卡片正下方。只有场上卡需要横向透视校正。
    center = x - left if slot.zone == "bench" else x + (x - 960) * 0.04 - left
    matches = [(start, end) for start, end in groups if start - 12 <= center <= end + 12]
    strip = None
    if slot.zone in ("front", "back") and groups:
        strip = frame.crop((left, y + 53, x + 110, y + 105))
        if mixed := _mixed_row_count(strip, center, groups):
            return mixed
    if matches:
        width = matches[0][1] - matches[0][0] + 1
        candidates = [n for n in range(1, 4) if abs(width - n * 41.5) <= 12]
        if len(candidates) == 1:
            # 银框/浅金框和金框并排时，金色宽度只覆盖其中一件；三件特权装含金色图案（可能拆成多段）时以特权框计数为准。
            gold_center = sum(matches[0]) / 2
            strip = frame.crop((left, y + 53, x + 110, y + 105))
            if (candidates == [1] and len(matches) == 1 and abs(abs(gold_center - center) - 20.75) <= 6
                    and _mixed_equipment_pair(strip, center, gold_center)):
                return 2
            if (priv := _privileged_aligned_count(strip, center)) > candidates[0]:
                return priv
            return candidates[0]
        if width >= 41.5 - 12 or len(matches) != 1:
            strip = frame.crop((left, y + 53, x + 110, y + 105))
            if priv := _privileged_aligned_count(strip, center):
                return priv
            if slot.zone != "bench" and _aligned_equipment_pair(band, center, gold):
                return 2
            return None

    if strip is None:
        strip = frame.crop((left, y + 53, x + 110, y + 105))
    silver = list(_silver_equipment_boxes(strip))
    boxes = [(lo + hi) / 2 for lo, hi in silver]
    boxes.extend(_colored_equipment_centers(strip))
    boxes.extend(_privileged_equipment_centers(strip, center))
    # 光能电池、幸运星或暖香槟成品的内部图案也含金色。只有过窄的色带完全落在
    # 成排居中的 1–3 个银/香槟框内，且三件装备范围内无其他框或框外金边时，才按件数确认。
    if matches:
        half_span = 63  # 三件装备总宽约 3 × 41.5 像素
        local = [(start, end) for start, end in groups if start <= center + half_span and end >= center - half_span]
        for n in (3, 2, 1):
            expected = [center + (i - (n - 1) / 2) * 41.5 for i in range(n)]
            picked = []
            for target in expected:
                hits = [(lo, hi) for lo, hi in silver if abs((lo + hi) / 2 - target) <= 6]
                if len(hits) != 1:
                    break
                picked.append(hits[0])
            if len(picked) != n or len(set(picked)) != n:
                continue
            if any(abs(cx - center) <= half_span and not any(abs(cx - target) <= 6 for target in expected)
                   for cx in boxes):
                continue
            if all(any(lo + 2 <= start <= end < hi - 2 for lo, hi in picked) for start, end in local):
                return n
        if priv := _privileged_aligned_count(strip, center):
            return priv
        if slot.zone != "bench" and _aligned_equipment_pair(band, center, gold):
            return 2
        return None
    aligned = [n for n in range(1, 4)
               if all(any(abs(cx - (center + (i - (n - 1) / 2) * 41.5)) <= 6 for cx in boxes)
                      for i in range(n))]
    count = max(aligned, default=0)
    if count < 3:
        flank_l = [g for g in groups if 29 <= g[1] - g[0] + 1 <= 46 and abs((g[0] + g[1]) / 2 - (center - 41.5)) <= 6]
        flank_r = [g for g in groups if 29 <= g[1] - g[0] + 1 <= 46 and abs((g[0] + g[1]) / 2 - (center + 41.5)) <= 6]
        if len(flank_l) == 1 and len(flank_r) == 1:
            c = int(round(center))
            mid = strip[10:46, max(0, c - 16):c + 16]
            if mid.size and mid.std(axis=(0, 1)).max() >= 30 and mid.mean() >= 80:
                return 3
    return count


class Frame(ui.Frame):
    """可由 from_ocr 创建；复用原界面定位，避免依赖阵容策略补报价。"""

    @cached_property
    def tea_coffee_menu(self):
        """None 表示非咖啡菜单，空元组表示布局残缺，不能退化为只点返回。"""
        area = (1120, 415, 1610, 740)
        titles = [l for l in self.texts(area) if re.fullmatch(r"[\u3400-\u9fff]{1,8}咖啡", l.text)]
        back = self.find("返回", area=(1115, 748, 1860, 870))
        if not back and len(titles) == 1 and titles[0].text == "圆硬币咖啡":
            return None
        if not titles and not (back and self.has("咖啡", area=(1120, 175, 1770, 410), contains=True)):
            return None
        if not back or len(titles) != 2:
            return ()
        rows = []
        for title, top, bottom in zip(sorted(titles, key=lambda t: t.point[1]), (420, 585), (479, 645)):
            y = title.point[1]
            if not top <= y < bottom:
                return ()
            effects = sorted(self.texts((1120, y + 30, 1630, y + 113)), key=lambda t: t.point[0])
            effect = "".join(t.text for t in effects)
            if not effect or not re.search(r"[\u3400-\u9fff]", effect):
                return ()
            rows.append(ui.Label(f"{title.text}（{effect}）", title.point))
        return (*rows, back)

    @cached_property
    def tea_menu_actions(self):
        coffee = self.tea_coffee_menu
        return super().tea_menu_actions if coffee is None else coffee

    def tea_button(self):
        if self.tea_coffee_menu is not None:
            return next(iter(self.tea_coffee_menu), None)
        return super().tea_button()

    def tea_signature(self):
        # 排除头像和顶部资源。按阅读顺序合并正文，忽略分框、换行和省略号抖动。
        # 数字、小数点和正负号仍参与判定，避免把不同奖励视作相同对白。
        labels = sorted(self.texts((1120, 175, 1770, 855)), key=lambda t: t.point[::-1])
        text = "".join(re.sub(r"\.{2,}|(?<!\d)\.|\.(?!\d)|[。…\s]", "", label.text)
                       for label in labels)
        # live-10 同一段对白的两种 OCR 结果。仅修正固定词组，保留数字及真正的正文变化。
        text = text.replace("醋畅淋漓", "酣畅淋漓")
        return (text,) if text else ()

    def tea_resources(self):
        def digits(area, limit):
            value = self.read_local(area, recognition_only=True)
            if value and re.fullmatch(r"[0-9]{1,3}", value) and int(value) <= limit:
                return int(value)
            return None

        return digits((1039, 65, 1093, 102), 999), digits((962, 65, 1020, 102), 150)

    def shop_slot_empty(self, column: int) -> bool:
        """售空印章会让原空槽的低纹理测试失败。只采信本列内的完整印章和空白价格栏。"""
        if super().shop_slot_empty(column):
            return True
        x = 367 + 269 * column
        stamps = self.texts((x + 45, 145, x + 196, 242))
        if not any(re.fullmatch(r"卖掉了[！!]?", re.sub(r"\s+", "", label.text)) for label in stamps):
            return False
        if self.texts((x - 10, ui.SHOP_ROW[1], x + 242, ui.SHOP_ROW[3])):
            return False
        footer = self.crop((x + 20, 287, x + 221, 321))
        return bool(footer.size and self.shop_card_image(column).mean() < 44
                    and footer.mean() < 44 and footer.std(axis=(0, 1)).max() < 13)

    def shop_stars(self, x):
        area = (x + 61, 61, x + 181, 125)
        if self.find("三星", "3星", "★★★", area=area):
            return 3
        if self.find("二星", "2星", "★★", area=area) or self.match("screen/currency_wars/s2_shop_two_star.png", area, 0.72):
            return 2
        return 1

    @cached_property
    def offers(self):
        offers = []
        for index in range(5):
            x = 367 + 269 * index
            if self.shop_slot_empty(index):
                continue
            labels = self.texts((x - 10, ui.SHOP_ROW[1], x + 242, ui.SHOP_ROW[3]))
            # 整帧 OCR 偶发完全漏检卡面文字（如 3-5 第 3 列「藿藿」labels=[]）。
            # 仅对存在可见卡面纹理的非空槽放行至局部报价+姓名复读；纯色测试帧或空白槽仍跳过。
            if not labels and self.shop_card_image(index).std(axis=(0, 1)).max() < 13:
                continue
            stars = self.shop_stars(x)
            price = self.read_local((x + 208, 282, x + 245, 333), recognition_only=True)
            quote = shop_quote(labels, price, stars=stars)
            if quote is None and price is not None:
                ordered = sorted(labels, key=lambda label: label.point[0])
                if (len(ordered) > 1 and ordered[-1].point[0] >= x + 195
                        and re.fullmatch(r"[?？]?(\d{1,2})", ordered[-1].text)):
                    confirm_a = self.read_local((x + 200, 280, x + 247, 335))
                    confirm_b = self.read_local((x + 204, 284, x + 243, 331), recognition_only=True)
                    if confirm_a == price and confirm_b == price:
                        labels = tuple(ordered[:-1])
                        quote = shop_quote(labels, price, stars=stars)
            if quote is None and (price is not None or (stars == 1 and labels)):
                local_name = self.read_local((x + 12, 288, x + 170, 324))
                if local_name:
                    quote = shop_quote(labels, price, stars=stars, local_name=local_name)
            if quote is None:
                continue
            name, cost = quote
            front = (self.crop((x + 212, 79, x + 220, 87)).min(axis=2) > 205).sum() >= 48
            back = (self.crop((x + 212, 97, x + 220, 105)).min(axis=2) > 205).sum() >= 48
            offers.append(Offer(name, cost, (x + 106, 194), index, bool(front),
                                bool(back) if front or back else None, stars))
        return tuple(offers)

    def card_stars(self, slot, *, separate_glow=True):
        return super().card_stars(slot, separate_glow=separate_glow)

    def card_role(self, slot):
        if slot.zone != "back":
            return super().card_role(slot)
        # 1080p 后台卡面沿纵轴倾斜。按肖像校正同一斜率投影右上方两枚站位标记。
        x, y = slot.point
        shift = round(44 - 44 * (x - 960) / 3000)
        projected = self._card_role((x, y - self._card_lift(slot)), shift)
        # 巡海游侠等标识仍可能绘制在常规位置。两种读数不能拼成双区。
        return projected if any(projected) else super().card_role(slot)

    def card_equipment(self, slot):
        return equipment_count(self, slot)

    def _empty_front_marker(self, point):
        if not super()._empty_front_marker(point):
            return False
        # Edge 可合成装备特效偶尔覆盖职业字。只有另能确认卡费和星级才保留该卡位。
        slot = ui.Slot("front", ui.FRONT_X.index(point[0]), point, True)
        return not (self.slot_mark(point).std(axis=(0, 1)).min() >= 24 and self.card_cost(slot)
                    and self.card_stars(slot, separate_glow=True))

    def _has_dragon_summon(self, slots) -> bool:
        """双龙吟激活时，前台 5 费仅前排的丹恒·饮月会在后台召唤同星级、不占人口的 5 费仅后排伴生卡。"""
        if not self.has("双龙吟", area=ui.DRAGON_BOND_SIDEBAR):
            return False
        front_stars = {
            self.card_stars(slot, separate_glow=True)
            for slot in slots
            if (slot.zone == "front" and slot.occupied
                and self.card_cost(slot) == 5 and self.card_role(slot) == (True, False))
        }
        front_stars.discard(None)
        if not front_stars:
            return False
        return any(
            slot.zone == "back" and slot.occupied
            and self.card_cost(slot) == 5 and self.card_role(slot) == (False, True)
            and self.card_stars(slot, separate_glow=True) in front_stars
            for slot in slots
        )

    def _matches_field(self, used: int, slots) -> bool:
        if super()._matches_field(used, slots):
            return True
        visible = sum(slot.occupied for slot in slots if slot.zone != "bench")
        return visible == used + 1 and self._has_dragon_summon(slots)

    def employee_name(self, *, local=False):
        name = super().employee_name(local=local)
        return normalize_name(name) if name else None

    def garden_card_outlined(self, card) -> bool:
        """奇兽花园选中卡片后四周出现高亮白框（上下边约 y=179..182、426..428）。"""
        col = next(((left, right) for left, right in ui.GARDEN_COLUMNS if left <= card.point[0] <= right), None)
        if col is None:
            return False
        left, right = col
        top = self.crop((left + 20, 177, right - 20, 185))
        bottom = self.crop((left + 20, 424, right - 20, 431))
        return bool(
            top.size and bottom.size
            and (top.min(axis=2) > 200).mean(axis=1).max() >= 0.70
            and (bottom.min(axis=2) > 200).mean(axis=1).max() >= 0.70
        )

    def hack_unselected_prompt(self) -> bool:
        """「我来当（？）策划」未选卡片时，确认按钮仍为亮白，但上方显示红底「请选择骇入效果」提示条。"""
        if self.has("请选择骇入效果", area=ui.BOARD_EFFECT_PROMPT):
            return True
        banner = self.crop((1320, 529, 1655, 560)).astype(np.int16)
        if not banner.size:
            return False
        red, green, blue = banner.transpose(2, 0, 1)
        return bool(((red > 150) & (red - green > 50) & (red - blue > 50)).mean() >= 0.40)

    def trait_terms(self, area, known=()):
        return trait_terms(self, area, known)

    @cached_property
    def _refresh_evidence(self):
        # 不把孤立的数字（可能是刷新价格或其他 UI）当作免费次数。
        labels = self.texts(ui.SHOP_REFRESH)
        paid = [l for l in labels if l.text == "刷新"]
        free = [l for l in labels if l.text.startswith("免费刷新")]
        if not free:
            return (paid[0] if len(paid) == 1 else None), None, False
        button = free[0]
        if paid or len(free) != 1 or any("自动刷新" in l.text for l in labels):
            return button, None, False
        text = button.text
        if text == "免费刷新":
            parts = [l.text for l in labels if l.text != text and ("次" in l.text or "还剩" in l.text)]
            if not parts:
                return button, None, True
            if len(parts) != 1:
                return button, None, False
            text += parts[0]
        match = re.fullmatch(r"免费刷新(?:还剩(\d{1,2})次|[（(]?(\d{1,2})次?[）)]?)", text)
        return button, int(match[1] or match[2]) if match else None, False

    @cached_property
    def shop_free_refreshes(self):
        return self._refresh_evidence[1]

    @cached_property
    def free_label(self):
        return self._refresh_evidence[2]

    @cached_property
    def refresh_button(self):
        return self._refresh_evidence[0]

    @cached_property
    def shop_open(self):
        return self.has("收起", area=ui.BOARD_SHOP) and bool(self.refresh_button or self.shop_auto_refreshing)

    @cached_property
    def shop_refresh_price(self):
        if self.refresh_button and self.refresh_button.text.startswith("免费刷新"):
            return 0 if self.free_label or self.shop_free_refreshes else None
        return super().shop_refresh_price

    @cached_property
    def enemy_affixes(self):
        if self.page not in (ui.Page.RANK, ui.Page.BOARD, ui.Page.SHOP):
            return ()
        area = ui.RANK_EFFECTS if self.page == ui.Page.RANK else ui.WHOLE
        labels = sorted(self.texts(area), key=lambda label: (label.point[1], label.point[0]))
        lines = []
        for label in labels:
            if re.fullmatch(r"(?:敌人|敌方)(?:词缀|词条)[：:]?", label.text):
                x, y = label.point
                # 标题与名单被 OCR 拆框，只接纳同一行、右侧紧邻的唯一文本框。
                adjacent = [item.text for item in labels if 0 < item.point[0] - x <= 240
                            and abs(item.point[1] - y) <= 10]
                if len(adjacent) == 1:
                    lines.append(label.text.rstrip("：:") + "：" + adjacent[0])
            else:
                lines.append(label.text)
        names = parse_affixes(lines)
        if self.page == ui.Page.RANK and self.rank_affixes not in (None, len(names)):
            return ()
        return names

    @cached_property
    def board_traits(self):
        """返回棋盘上明确标注的羁绊及左侧羁绊栏已识别的官方 S2 羁绊名。"""
        if self.page not in (ui.Page.BOARD, ui.Page.SHOP, ui.Page.BENCH_FULL):
            return ()
        seen = list(self.trait_terms(ui.WHOLE))
        for name in self.trait_terms(BOARD_TRAIT_PANEL, OFFICIAL_S2_TRAITS):
            if name not in seen:
                seen.append(name)
        return tuple(seen)

    def catalog_marked(self, areas):
        """仅在给定卡片区域匹配图鉴角标。"""
        return tuple(i for i, area in enumerate(areas) if self.match("screen/currency_wars/new.png", area))

    @cached_property
    def uncollected_shop_columns(self):
        # 只采纳原始商品列内匹配的图鉴标记，列号从 1 开始。
        areas = tuple((x, 55, x + 242, 280) for x in range(367, 367 + 269 * 5, 269))
        return tuple(i + 1 for i in self.catalog_marked(areas))

    @cached_property
    def uncollected_investment_columns(self):
        if self.paired_investment:
            areas = tuple((x + 117, 278, x + 176, 343) for x in ui.PAIRED_INVESTMENT_CENTERS)
        else:
            areas = tuple((x + 125, 178, x + 265, 294) for x in ui.INVESTMENT_CENTERS)
        return frozenset(self.catalog_marked(areas))
