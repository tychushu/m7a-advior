"""幕后茶歇页面的选项、继续和可见回执。"""

from hashlib import sha256

from .. import currency_wars_ui as ui
from . import AdvisorError, UnstableFrame
from .executor import NotSent
from .snapshot import Snapshot

_DIALOGUE_VERSION = "tea3:"


def _controls(frame):
    if frame.page != ui.Page.TEA:
        return "", ()
    button = frame.tea_button()
    if not button:
        return "", ()
    if getattr(frame, "tea_coffee_menu", None):
        return "coffee", frame.tea_coffee_menu
    menu = frame.tea_menu_actions
    if button in menu:
        return "menu", tuple(sorted(menu, key=lambda label: label.point[0]))
    if button.text in ("圆硬币咖啡", "美餐时间") or button.text.startswith("使出苍龙"):
        return "confirm", (button,)
    return "continue", (button,)


def read(frame):
    """只授权当前画面明确识别到的按钮。"""
    if frame.page != ui.Page.TEA:
        return None
    mode, controls = _controls(frame)
    if not controls:
        raise UnstableFrame("未确认茶歇菜单或继续按钮")
    signature = ""
    if mode == "continue":
        text = frame.tea_signature()
        if text:
            signature = _DIALOGUE_VERSION + sha256(repr(text).encode()).hexdigest()
    gold, hp = frame.tea_resources() if mode == "coffee" else (frame.gold, frame.squad_health)
    return Snapshot(frame.stage or "choice/茶歇", gold, hp,
                    None, None, None, None, None, None,
                    choices=tuple(button.text for button in controls), page="TEA",
                    allowed=("pick",), choice_kind="幕后茶歇", choice_counts=((mode, 1),),
                    shop_version=signature)


_NEXT = {"BOARD", "SHOP", "CHOICE", "HALO", "REVEAL", "BATTLE", "CONFIRM_FIGHT",
         "NODE_RESULT", "MATCH_RESULT", "HOME", "WEEKLY", "TREASURY", "DANCE", "RANGER",
         "DRAGON_CLEANSE", "DRAGON_BOND", "GARDEN", "HACK", "BENCH_FULL"}


def dialogue_only_changed(before, current):
    """只用于未派发的继续按钮；交易回执仍按原始新旧版本核实。"""
    from dataclasses import replace
    return (before.page == "TEA" and before.choice_kind == "幕后茶歇"
            and before.choice_counts == (("continue", 1),) and before.choices == ("点击空白处继续",)
            and before.shop_version.startswith(_DIALOGUE_VERSION)
            and current.shop_version.startswith(_DIALOGUE_VERSION)
            and replace(current, shop_version=before.shop_version) == before)


def receipt(op, before, after):
    """只接受明确页面转场或茶歇内容变化。"""
    if op.code != "pick" or before.get("page") != "TEA":
        return "unknown"
    if after.page in _NEXT:
        return "verified"
    if after.page != "TEA" or after.choice_kind != "幕后茶歇":
        return "unknown"
    old_mode = next(iter(dict(before.get("choice_counts", ()))), "")
    new_mode = next(iter(dict(after.choice_counts)), "")
    if not new_mode or not after.choices:
        return "unknown"
    if old_mode == "coffee":
        if new_mode == "coffee" or after.choices == ("返回",):
            return "unknown"
        if op.arg == 3:
            return "verified" if new_mode == "menu" else "unknown"
        return "verified" if new_mode in ("continue", "menu") else "unknown"
    if old_mode != new_mode:
        return "verified"
    if old_mode != "menu" and list(after.choices) != before.get("choices"):
        return "verified"
    # 恢复旧版本交易时，摘要算法变化本身不能证明已经翻页。
    previous = before.get("shop_version") or ""
    if (old_mode == "continue" and previous.startswith(_DIALOGUE_VERSION)
            and after.shop_version.startswith(_DIALOGUE_VERSION) and previous != after.shop_version):
        return "verified"
    return "unknown"


def send(op, before, frame, io):
    if op.code != "pick" or type(op.arg) is not int:
        raise AdvisorError("茶歇只支持选择当前按钮")
    current = read(frame)
    if current != before or not 1 <= op.arg <= len(before.choices):
        raise NotSent("茶歇按钮已变化")
    mode, controls = _controls(frame)
    coffee = mode == "coffee"
    coffee_confirm_area = (1630, 450, 1858, 745)
    if coffee and frame.has("确认", area=coffee_confirm_area):
        raise NotSent("咖啡菜单已有待确认选项")
    y = controls[op.arg - 1].point[1]
    confirm_area = (1630, y + 30, 1858, y + 113)
    if mode == "confirm" and frame.find("确认", area=confirm_area):
        raise NotSent("茶歇已有待确认选项，请先核对现场")
    io.check()
    io.click(controls[op.arg - 1].point)

    def progressed(f):
        if f.page.name in _NEXT:
            return True
        if f.page != ui.Page.TEA:
            return False
        try:
            state = read(f)
        except UnstableFrame:
            return False
        return receipt(op, before.facts(), state) == "verified"

    if mode != "confirm" and not (coffee and op.arg in (1, 2)):
        io.wait(progressed)
        return

    def selected(f):
        if coffee and f.page == ui.Page.TEA:
            if f.has("确认", area=coffee_confirm_area):
                button = f.find("确认", area=coffee_confirm_area)
                if (not button or button != f.find("确认", area=confirm_area) or f.stage != frame.stage
                        or tuple(t.text for t in (f.tea_coffee_menu or ())) != before.choices):
                    raise AdvisorError("咖啡确认行或选项变化，未提交")
                return True
            return progressed(f)
        if f.page == ui.Page.TEA and f.find("确认", area=confirm_area):
            return True
        if progressed(f):
            return True
        return False

    fresh = io.wait(selected)
    button = fresh.find("确认", area=confirm_area) if fresh.page == ui.Page.TEA else None
    if not button and progressed(fresh):
        return
    if not button:
        raise AdvisorError("未确认茶歇提交按钮")
    io.check()
    io.click(button.point)
    io.wait(progressed)
