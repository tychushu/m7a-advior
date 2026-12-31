"""备战背包和工具的识别、单次拖放与回执。"""

from collections import Counter
from dataclasses import replace

from ..currency_wars_equipment import BASIC, FULL_LOADOUT_ITEMS, PRIVILEGED_ITEMS, RECIPES
from . import AdvisorError, DispatchTimeout
from .executor import NotSent
from .ports import EquipAttempt
from .perception import infer_recipes, reverse_recipes
from .protocol import TOOLS

PROJECTORS = (("实习生投影仪", "s2_live_intern_projector.png", 1),
              ("员工投影仪", "s2_staff_projector.png", 3),
              ("完美投影仪", "s2_perfect_projector.png", None))
WRENCHES = (("拆装扳手", "s2_wrench.png"), ("精密拆装扳手", "s2_precision_wrench.png"))


def _tools(frame):
    """只接受唯一位置且次数可读的工具。投影仪保留实际品种。"""
    from ..currency_wars_ui import Page

    if frame.page != Page.BOARD:
        return {}
    matches = [(name, name, frame._toolbar_tool(asset)) for name, asset in WRENCHES]
    matches.append(("冶金炉", "冶金炉", frame.reforge_tool()))
    projectors = [(name, frame._toolbar_tool(asset)) for name, asset, _ in PROJECTORS]
    visible = [(name, point) for name, point in projectors if point]
    if len(visible) == 1:
        name, point = visible[0]
        matches.append(("投影仪", name, point))
    found = {}
    for key, name, point in matches:
        if not point or any(other != key and p and max(abs(a-b) for a, b in zip(point, p)) < 22
                            for other, _, p in matches):
            continue
        count = frame._toolbar_charges(point)
        if key == "精密拆装扳手" and count is None:
            # 仅确认精密型号且无数字角标时按无限次处理，回执仍要求工具保留和装备入包。
            found[key] = (name, point, -1)
        elif type(count) is int and count > 0:
            found[key] = (name, point, count)
    return found


def enrich(frame, state):
    """背包中的装备与工具栏分开识别，供决策使用同一库存。"""
    from ..currency_wars_ui import A820_RECIPES, Page

    if frame.page != Page.BOARD or state.page != "BOARD":
        return state
    items = tuple(name or "未知成品" for _, name in inventory(frame))
    tools = _tools(frame)
    recipes = reverse_recipes(infer_recipes(items, A820_RECIPES if frame.a820 else RECIPES))
    allowed = list(state.allowed)
    if any(name != "未知成品" for name in items) and any(p.gear is not None and p.gear < 3 for p in state.pieces):
        if "eq" not in allowed:
            allowed.append("eq")
        if recipes and "craft" not in allowed:
            allowed.append("craft")
    if tools and (state.pieces or ("冶金炉" in tools and items)) and "use" not in allowed:
        allowed.append("use")
    return replace(state, inventory=items + tuple(tools), tools=tuple((k, v[2]) for k, v in tools.items()),
                   tool_details=tuple((k, v[0]) for k, v in tools.items()),
                   recipes=tuple((*parts, name) for name, parts in recipes.items()),
                   bag_space=max(0, 12 - len(items)) if frame.a820 else state.bag_space,
                   allowed=tuple(allowed))


def inventory(frame):
    """从右向左读取可见装备格，空格之后不读取背景。"""
    from ..currency_wars_ui import INVENTORY_COLUMNS

    result = []
    for x in INVENTORY_COLUMNS:
        column = frame._inventory_column(x)
        if x != INVENTORY_COLUMNS[0] and hasattr(frame, "_inventory_cell"):
            column = tuple(p for p in column if frame._inventory_cell(*p))
        column = _shifted_column(frame, x, column)
        for point in column:
            name = _icon(frame, *point)
            if name is None and hasattr(frame, "crop"):
                px, py = point
                core = frame.crop((px - 22, py - 22, px + 22, py + 22))
                if core.size and core.std(axis=(0, 1)).max() < 4:
                    continue
            result.append((point, name))
        if len(column) < 6:
            break
    return tuple(result)


def _icon(frame, x, y):
    name = frame._equipment_icon(x, y)
    if name is not None or not hasattr(frame, "crop") or not frame.a820:
        return name
    # 暗色图标只在格位已确认后复核。多处裁切须给出一致识别。
    import numpy as np
    from ..currency_wars_ui import equipment_name

    votes = []
    for dx, dy in ((0, 0), (-2, -2), (2, 2), (0, -4), (0, 4)):
        mark = frame.crop((x + dx - 24, y + dy - 24, x + dx + 24, y + dy + 24))
        if not mark.size:
            continue
        contrast = float(mark.std(axis=(0, 1)).max())
        if not 8 <= contrast < 24:
            continue
        mean = mark.mean(axis=(0, 1), keepdims=True)
        adjusted = np.clip((mark.astype(float) - mean) * min(3, 25 / contrast) + mean, 0, 255).astype(np.uint8)
        if candidate := equipment_name(adjusted, a820=True):
            votes.append(candidate)
    return votes[0] if len(votes) >= 2 and len(set(votes)) == 1 else None


def _shifted_column(frame, x, original):
    """转场中整列轻微偏移时，用连续边框和图标共同确认。"""
    if len(original) == 6 or not hasattr(frame, "_inventory_cell"):
        return original
    candidates = []
    for start in (248, 271):
        for offset in (-8, -4, 0, 4, 8):
            ys = []
            for row in range(6):
                point = (x, start + offset + row * 77)
                if not frame._inventory_cell(*point):
                    break
                ys.append(point)
            if len(ys) <= len(original) or any(
                not any(abs(p[1] - q[1]) <= 12 for q in ys) for p in original
            ):
                continue
            added = [q for q in ys if not any(abs(q[1] - p[1]) <= 12 for p in original)]
            if added and all(_icon(frame, *p) for p in added):
                candidates.append(tuple(ys))
    if not candidates:
        return original
    longest = max(map(len, candidates))
    best = [c for c in candidates if len(c) == longest]
    # 不同起始行都能成立时保持原读数。
    if max(c[0][1] for c in best) - min(c[0][1] for c in best) > 16:
        return original
    return min(best, key=lambda c: min(abs(c[0][1] - 248), abs(c[0][1] - 271)))


def _stock(frame):
    return Counter(name or "未知成品" for _, name in inventory(frame))


def _locate_items(frame, names):
    needed = Counter(names)
    located = []
    for index, (point, name) in enumerate(inventory(frame)):
        label = name or "未知成品"
        if needed[label] > 0:
            located.append((index, point, label))
            needed[label] -= 1
    if any(needed.values()):
        raise NotSent("背包材料已变化")
    return located


def _equip_waypoints(src, dst):
    """右侧背包/工具栏到远端前后台卡的长拖动：经卡牌上方或行间空隙从正上方/正前方接近目标。

    直线会横贯右侧卡牌。释放前的滞后位置会落在邻卡上，折线让滞后位置仍在目标列的空隙。
    """
    if src[0] < 1650 or dst[0] >= 1120 or dst[1] >= 760:
        return None
    if dst[1] < 520:
        return ((1500, 240), (dst[0], 240))
    return ((1500, 545), (dst[0], 545))


def _drag_equip(io, src, dst):
    waypoints = _equip_waypoints(src, dst)
    if waypoints:
        io.drag(src, dst, waypoints=waypoints)
    else:
        io.drag(src, dst)


def _points(frame, names):
    return [point for _, point, _ in _locate_items(frame, names)]


def _drag_direction(src, dst) -> str:
    if src[0] == dst[0]:
        return "same_col_down" if dst[1] > src[1] else "same_col_up"
    return "cross_col_lr" if dst[0] > src[0] else "cross_col_rl"


def classify_craft_prompt_timeout(diag: dict) -> str:
    if not diag.get("popup_seen"):
        return "popup_absent"
    if not diag.get("popup_readable"):
        return "popup_unreadable"
    if not diag.get("recipe_matched"):
        return "recipe_mismatch"
    return "stage_mismatch"


def _piece(before, slot):
    return next((p for p in before.pieces if p.slot == slot), None)


def _same_tool(tool, name, before):
    return (tool is not None and tool[2] == dict(before.tools).get(name)
            and tool[0] == dict(before.tool_details).get(name))


def _full_loadout_worn(equipment) -> str | None:
    items = [x for x in (equipment or ()) if x in FULL_LOADOUT_ITEMS]
    return items[0] if len(items) == 1 else None


def send(op, before, frame, io):
    """每次拖放前复核画面。合成扣料确认后才尝试穿戴。"""
    from ..currency_wars_ui import Page

    if op.code not in ("eq", "craft", "use") or frame.page != Page.BOARD or frame.stage != before.stage:
        raise NotSent("装备操作需要已确认的备战界面")
    stock = _stock(frame)
    # 工具在工具栏，inventory 中每种仅记录一项。
    expected_stock = Counter(x for x in before.inventory if x not in dict(before.tools))
    if stock != expected_stock:
        raise NotSent("背包装备未能完整核对")
    args = tuple(op.arg)
    if op.code == "use" and args[0] == "冶金炉":
        tool = _tools(frame).get(args[0])
        if not _same_tool(tool, args[0], before) or stock[args[1]] != 1:
            raise NotSent("冶金炉或重铸物品未确认")
        destination = _points(frame, [args[1]])[0]
        if max(abs(a - b) for a, b in zip(tool[1], destination)) <= 55:
            raise NotSent("工具与重铸目标距离过近")
        io.check()
        io.drag(tool[1], destination)
        return
    slot_id = args[-1]
    piece = _piece(before, slot_id)
    if not piece or piece.gear is None:
        raise NotSent("目标角色装备状态未知")
    target = io.ensure_target(frame, slot_id, before)
    if op.code == "use":
        tool = _tools(frame).get(args[0])
        if not _same_tool(tool, args[0], before):
            raise NotSent("工具次数未确认")
        if args[0] in dict(WRENCHES):
            needed = 1 if piece.gear == 3 and _full_loadout_worn(piece.equipment) else piece.gear
            if not piece.gear or before.bag_space is None or before.bag_space < needed:
                raise NotSent("拆装所需背包空间不足")
        elif args[0] == "投影仪":
            name = tool[0]
            ceiling = next((c for n, _, c in PROJECTORS if n == name), 0)
            if not any(x.startswith("B") for x in before.empty) or piece.cost is None or (
                    ceiling is not None and piece.cost > ceiling):
                raise NotSent("投影目标或备席空间未确认")
        else:
            raise NotSent("未知工具")
        io.check()
        _drag_equip(io, tool[1], target.point)
        return
    if piece.gear >= 3:
        raise NotSent("目标装备已满")
    if op.code == "eq":
        if args[0] in BASIC and piece.gear:
            raise NotSent("基础材料需要空装备位")
        if args[0] in FULL_LOADOUT_ITEMS and piece.gear:
            raise NotSent("随便骰子需要空装备栏")
        point = _points(frame, args[:-1])[0]
        attempt = (EquipAttempt() if hasattr(frame, "equipment_refused")
                   and not frame.equipment_refused() else None)
        io.check()
        _drag_equip(io, point, target.point)
        return attempt
    parts = args[:-1]
    result = next((name for a, b, name in before.recipes if sorted((a, b)) == sorted(parts)), None)
    if not result:
        raise NotSent("合成配方未确认")
    if result in FULL_LOADOUT_ITEMS and piece.gear:
        raise NotSent("随便骰子需要空装备栏")
    located = _locate_items(frame, parts)
    # 跨列先拖左侧材料，避免吸附到右列同一行。
    located.sort(key=lambda item: item[1])
    (src_idx, src_pt, src_name), (dst_idx, dst_pt, dst_name) = located
    direction = _drag_direction(src_pt, dst_pt)
    inventory_layout = tuple(name or "未知成品" for _, name in inventory(frame))
    diag = {
        "popup_seen": False,
        "popup_readable": False,
        "recipe_matched": False,
        "observed_recipe": None,
        "pages_seen": [],
    }
    io.check()
    io.drag(src_pt, dst_pt)

    def inspect_prompt(f):
        from ..currency_wars_ui import A820_RECIPES

        page_name = f.page.name
        if page_name not in diag["pages_seen"]:
            diag["pages_seen"].append(page_name)
        raw_prompt = getattr(f, "inventory_craft_prompt", None)
        if f.page != Page.INVENTORY_CRAFT and not raw_prompt:
            return False
        diag["popup_seen"] = True
        if not raw_prompt:
            return False
        _, _, recipe = raw_prompt
        observed = Counter(x for x in recipe.ingredients if x)
        recipes = A820_RECIPES if f.a820 else RECIPES
        inferred = recipes.get(frozenset(recipe.ingredients)) if all(recipe.ingredients) else None
        name = recipe.name or inferred
        diag["observed_recipe"] = {
            "name": recipe.name,
            "ingredients": tuple(recipe.ingredients),
            "inferred": inferred,
        }
        if name is not None and observed.total() == 2:
            diag["popup_readable"] = True
        matched = (f.stage == before.stage and name == result and observed == Counter(parts))
        if matched:
            diag["recipe_matched"] = True
        return matched

    def prompt(f):
        return inspect_prompt(f)

    def on_prompt_timeout(last_frame, polls):
        from module.logger import log

        diagnosis = classify_craft_prompt_timeout(diag)
        details = {
            "source_point": src_pt,
            "dest_point": dst_pt,
            "source_item": src_name,
            "dest_item": dst_name,
            "source_index": src_idx,
            "dest_index": dst_idx,
            "direction": direction,
            "inventory_layout": inventory_layout,
            "popup_seen": diag["popup_seen"],
            "popup_readable": diag["popup_readable"],
            "observed_recipe": diag["observed_recipe"],
            "expected_recipe": result,
            "recipe_matched": diag["recipe_matched"],
            "pages_seen": tuple(diag["pages_seen"]),
            "diagnosis": diagnosis,
        }
        io.emit(
            "craft_diag", op="craft", status="timeout", stage=before.stage,
            page=last_frame.page.name, substage="craft_drag_prompt",
            trigger=diagnosis, diagnosis=diagnosis, direction=direction,
            popup_seen=diag["popup_seen"], popup_readable=diag["popup_readable"],
            recipe_matched=diag["recipe_matched"],
            src_x=src_pt[0], src_y=src_pt[1], dst_x=dst_pt[0], dst_y=dst_pt[1],
            src_index=src_idx, dst_index=dst_idx, polls=polls,
        )
        log.warning(
            f"V4 合成弹窗诊断({diagnosis}): {before.stage} {src_name}[{src_idx}]{src_pt} -> "
            f"{dst_name}[{dst_idx}]{dst_pt} ({direction}), 期望={result}, "
            f"popup_seen={diag['popup_seen']}, popup_readable={diag['popup_readable']}, "
            f"observed={diag['observed_recipe']}, pages={diag['pages_seen']}"
        )
        return diagnosis, details

    # 等待失败时保留现场并携带子阶段诊断，交由有界只读回执核对，不重发。
    prompt_frame = io.wait(prompt, substage="craft_drag_prompt", on_timeout=on_prompt_timeout)
    io.emit(
        "craft_diag", op="craft", status="verified", stage=before.stage,
        page=prompt_frame.page.name, substage="craft_drag_prompt",
        direction=direction, popup_seen=True, popup_readable=True, recipe_matched=True,
        src_x=src_pt[0], src_y=src_pt[1], dst_x=dst_pt[0], dst_y=dst_pt[1],
        src_index=src_idx, dst_index=dst_idx,
    )
    io.check()
    io.click(prompt_frame.inventory_craft_prompt[1])
    expected = stock - Counter(parts)
    expected[result] += 1

    def produced(f):
        return f.page == Page.BOARD and f.stage == before.stage and _stock(f) == expected

    def on_produce_timeout(last_frame, polls):
        details = {
            "source_point": src_pt,
            "dest_point": dst_pt,
            "direction": direction,
            "expected_recipe": result,
            "diagnosis": "produce_timeout",
        }
        io.emit(
            "craft_diag", op="craft", status="timeout", stage=before.stage,
            page=last_frame.page.name, substage="craft_confirm_produce",
            trigger="produce_timeout", diagnosis="produce_timeout", direction=direction,
            src_x=src_pt[0], src_y=src_pt[1], dst_x=dst_pt[0], dst_y=dst_pt[1],
            src_index=src_idx, dst_index=dst_idx, polls=polls,
        )
        return "produce_timeout", details

    crafted = io.wait(produced, substage="craft_confirm_produce", on_timeout=on_produce_timeout)
    # 转场期间若目标变化，不在其他角色上补穿。交由回执核对已完成的扣料。
    try:
        target = io.ensure_target(crafted, slot_id, before)
    except AdvisorError:
        io.check()
        return
    try:
        point = _points(crafted, [result])[0]
    except NotSent as error:
        raise DispatchTimeout("成品已合成，穿戴位置未确认", stage="craft_equip_drag",
                              diagnostic="product_unlocated") from error
    io.check()
    _drag_equip(io, point, target.point)


def _privileged_variant(expected, observed):
    # 仅用于辨别弹窗尚未确认、或背包实际新增的官方特权成品。绝不授权确认异名配方或自动替换穿戴。
    return observed in PRIVILEGED_ITEMS and observed == f"{expected}·特权"


def exact_craft_equipment(op, prior, current, product):
    if op.code != "craft" or not product or current is None or prior.get("gear") is None:
        return False
    old = prior.get("equipment", ())
    new = getattr(current, "equipment", ()) or ()
    return (current.name == prior["name"] and current.stars == prior["stars"]
            and len(old) == prior["gear"] and len(new) == current.gear == prior["gear"] + 1
            and "未知成品" not in new and Counter(new) == Counter(old) + Counter([product]))


def expected_equip_count(prior, item):
    if item in FULL_LOADOUT_ITEMS and prior["gear"] == 0:
        return 3
    # 详情可数出未识别名称的装备，不能把未知成品当空位。
    return max(prior["gear"], len(prior.get("equipment", ()))) + 1


def receipt(op, before, after):
    """只用实际库存、次数和卡位变化核对，合成后未穿戴可返回 partial。"""
    if (op.code == "craft" and before.get("page") == "BOARD" and after.page == "INVENTORY_CRAFT"
            and after.stage == before.get("stage") and after.gold is not None
            and after.gold == before.get("gold")):
        parts = tuple(op.arg[:-1])
        product = next((name for a, b, name in before["recipes"] if sorted((a, b)) == sorted(parts)), None)
        if product and any(Counter((a, b)) == Counter(parts) and
                           (name == product or _privileged_variant(product, name))
                           for a, b, name in after.recipes):
            return "no_effect"
    if after.stage != before.get("stage") or after.page != before.get("page"):
        return "unknown"
    old = Counter(x for x in before["inventory"] if x not in dict(before.get("tools", ())))
    new = Counter(x for x in after.inventory if x not in dict(after.tools))
    args = tuple(op.arg)
    if op.code == "use" and args[0] == "冶金炉":
        charges = dict(before.get("tools", ())).get(args[0])
        if not _same_remaining_tool(args[0], before, after):
            return "unknown"
        if charges and dict(after.tools).get(args[0], 0) == charges - 1 and old - new == Counter({args[1]: 1}) and (new - old).total() == 1:
            return "verified"
        return "unknown"
    if op.code == "craft":
        parts = args[:-1]
        product = next((name for a, b, name in before["recipes"] if sorted((a, b)) == sorted(parts)), None)
        if product and not (Counter(parts) - old):
            remaining = old - Counter(parts)
            if new == remaining + Counter({product: 1}):
                return "partial"
            variant = f"{product}·特权"
            if (variant in PRIVILEGED_ITEMS and new == remaining + Counter({variant: 1})):
                return "partial"
    slot = args[-1]
    prior = next((p for p in before["pieces"] if p["slot"] == slot), None)
    current = next((p for p in after.pieces if p.slot == slot), None)
    if (not prior or not current or current.name != prior["name"]
            or (prior.get("portrait") and current.portrait and current.portrait != prior["portrait"]
                and not (op.code == "craft" and exact_craft_equipment(op, prior, current, product)))
            or prior["gear"] is None or current.gear is None):
        return "unknown"
    if current.stars != prior["stars"]:
        same_portrait = bool(prior.get("portrait") and current.portrait and current.portrait == prior["portrait"])
        if not ((op.code == "use" and args[0] == "投影仪") or (op.code in ("eq", "craft") and same_portrait)):
            return "unknown"
    if op.code == "eq":
        expected_gear = expected_equip_count(prior, args[0])
        if expected_gear > 3:
            return "unknown"
        if len(prior.get("equipment", ())) > prior["gear"]:
            if (not prior.get("portrait") or current.portrait != prior["portrait"]
                    or prior["stars"] != current.stars or before.get("bag_space") is None
                    or after.bag_space != before["bag_space"] + 1
                    or before.get("gold") is None or after.gold != before["gold"]
                    or not before.get("capacity") or list(after.capacity or ()) != before["capacity"]
                    or (current.equipment and Counter(current.equipment) !=
                        Counter(prior["equipment"]) + Counter([args[0]]))):
                return "unknown"
        if current.gear == expected_gear and old - new == Counter({args[0]: 1}) and not (new - old):
            return "verified"
    elif op.code == "craft":
        expected_gear = 3 if product in FULL_LOADOUT_ITEMS and prior["gear"] == 0 else prior["gear"] + 1
        if (product and not (Counter(parts) - old) and current.gear == expected_gear
                and new == old - Counter(parts)):
            return "verified"
    elif op.code == "use":
        tool = args[0]
        count = dict(before.get("tools", ())).get(tool)
        remaining = dict(after.tools).get(tool, 0)
        verified = (remaining == -1 if tool == "精密拆装扳手" and count == -1
                    else count and count > 0 and remaining == count - 1)
        if verified and _same_remaining_tool(tool, before, after):
            if tool in dict(WRENCHES) and prior["gear"] and current.gear == 0 and not (old - new):
                added = new - old
                dice = _full_loadout_worn(prior.get("equipment")) if prior["gear"] == 3 else None
                if dice is not None:
                    if added == Counter({dice: 1}):
                        return "verified"
                elif added.total() == prior["gear"]:
                    return "verified"
            if tool == "投影仪" and (current.stars > prior["stars"] or any(
                    p.slot.startswith("B") and p.name == prior["name"] and p.slot in before["empty"] for p in after.pieces)):
                return "verified"
    return "unknown"


def _same_remaining_tool(tool, before, after):
    # 耗尽时工具可以消失。仍有次数时必须是同一品种。
    if tool not in dict(after.tools):
        return True
    name = dict(before.get("tool_details", ())).get(tool)
    return bool(name and dict(after.tool_details).get(tool) == name)
