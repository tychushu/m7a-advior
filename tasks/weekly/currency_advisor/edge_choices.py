"""节点选项和战斗入口。仅使用当前帧可核对的控件。"""

from dataclasses import replace
import re

from .. import currency_wars_ui as ui
from ..currency_wars_equipment import BASIC
from . import AdvisorError, UnstableFrame, edge_events, edge_tea, investment
from .executor import NotSent
from .snapshot import Snapshot

HERO_CHOICES = ("请选择主角", "选择主角")
HALO_CHOICES = ("选择主角光环", "主角光环")
SPECIAL_CHOICES = ("奇遇伙伴", "选择奇遇", "奇遇效果", "伙伴事件")


def _special_cards(frame):
    """只接受三栏标题和对应说明均可读的单选卡片。"""
    cards = []
    for left, right in ((195, 700), (700, 1225), (1225, 1740)):
        titles = tuple(label for label in frame.texts((left, 353, right, 408))
                       if re.fullmatch(r"[\u3400-\u9fffA-Za-z·]{2,16}", label.text)
                       and label.text not in ("查看详情", "确认选择", "选择"))
        if len(titles) != 1:
            return ()
        title = titles[0]
        description = "".join(label.text for label in frame.texts((left, 410, right, 775))
                              if label.text not in ("查看详情", "详情"))
        if not description:
            return ()
        cards.append((f"{title.text} / {description[:300]}", title.point))
    if len({name for name, _ in cards}) != len(cards):
        return ()
    return tuple(cards)


def _options(frame):
    """返回按画面从左到右排列的名称和点击点。配对投资作为一个选项。"""
    if frame.page == ui.Page.HALO:
        if not frame.halo_target_present():
            return ()
        labels = [frame.halo_title_label(i) for i in range(2)]
        return tuple((label.text, ui.HALO_OPTION_POINTS[i]) for i, label in enumerate(labels)) if all(labels) else ()
    title = frame.choice
    if title in HALO_CHOICES:
        labels = [frame.halo_title_label(i) for i in range(2)]
        return tuple((label.text, label.point) for label in labels) if all(labels) else _special_cards(frame)
    if title in HERO_CHOICES:
        cards = sorted(frame.recruitment_cards, key=lambda label: label.point[0])
        if cards and len({c.text for c in cards}) == len(cards):
            return tuple((c.text, c.point) for c in cards)
        return _special_cards(frame)
    if title in SPECIAL_CHOICES:
        return _special_cards(frame)
    if title == "投资环境" or title in ui.INVESTMENT_CHOICES:
        titles = frame.investment_titles()
        if not all(titles):
            return ()
        uncollected = frame.uncollected_investment_columns
        titles = [title + ("（未解锁图鉴）" if i in uncollected else "") for i, title in enumerate(titles)]
        return tuple((" + ".join(titles[i] for i in group), frame.investment_card_point(group[0]))
                     for group in frame.investment_groups)
    if title == "遭遇节点":
        levels = sorted(frame.encounter_levels, key=lambda entry: entry[1].point[0])
        if levels:
            # 续跑和提交前都要再读页面。漏掉左卡时不能把右卡重新编号成选项 1。
            if getattr(frame, "a820", False) and len(levels) != len(ui.ENCOUNTER_CENTERS):
                return ()
            return tuple((label.text, label.point) for _, label in levels)
        easy = frame.find("普通遭遇", "普通挑战", "稳妥迎战", area=(215, 250, 1720, 1005))
        return ((easy.text, easy.point),) if easy else ()
    if title == "补给阶段":
        layout = frame.supply_layout
        if not layout:
            return ()
        cards = frame.supply_cards(layout)
        if len(cards) != len(layout):
            return ()
        return tuple((label.text + (" / " + gear if gear else ""), label.point) for label, gear, _ in cards)
    if title in ui.RECRUIT_CHOICES or re.fullmatch(r"[1-5]费聘用书", title or ""):
        labels = frame.recruitment_cards
    elif title in ui.ITEM_CHOICES or title == ui.FORTUNE_REWARD:
        labels = frame.item_cards()
        if not labels:
            components = sorted((label for label in frame.texts((230, 220, 1750, 839)) if label.text in BASIC),
                                key=lambda label: label.point[0])
            if len(components) == 3 and all(b.point[0] - a.point[0] > 120 for a, b in zip(components, components[1:])):
                labels = components
    else:
        return ()
    return tuple((label.text, label.point) for label in sorted(labels, key=lambda label: label.point[0]))


def _refresh(frame):
    """只返回明确免费的刷新方向、次数和按钮。"""
    result = {}
    if frame.page == ui.Page.HALO:
        quote = frame.halo_refresh_status()
        if quote and quote[0] == 0 and quote[1] and all(frame.halo_title(i) for i in range(2)):
            for i, direction in enumerate(("left", "right")):
                button = frame.find("刷新", area=ui.HALO_REFRESH_AREAS[i])
                if button:
                    result[direction] = (quote[1], button.point)
            if len(result) == 2 and quote[1] >= 2:
                # 整轮由执行器分解为两次独立核价、记账的单侧动作。
                result["all"] = (quote[1] // 2, None)
    elif frame.page == ui.Page.CHOICE:
        if frame.choice == "投资环境" or frame.choice in ui.INVESTMENT_CHOICES:
            groups = frame.investment_groups
            points = frame.investment_refresh_points
            if all(frame.investment_titles()):
                # 三列布局的中间按钮没有对应协议方向。
                for index, direction in ((0, "left"), (len(groups) - 1, "right")):
                    if index < len(points) and frame.investment_refresh_count(points[index]) == 1:
                        result[direction] = (1, points[index])
        elif frame.choice == "遭遇节点" and frame.encounter_refresh_count:
            button = frame.find("刷新", "免费刷新", area=ui.ENCOUNTER_REFRESH)
            if button:
                result["all"] = (frame.encounter_refresh_count, button.point)
        elif frame.choice == "补给阶段" and frame.supply_selection() == (0, 1):
            button = frame.enabled_button(frame.find("免费刷新", area=(620, 865, 1430, 1030)))
            if button:
                result["all"] = (1, button.point)
    return result


def _empty_halo_target(frame):
    """重连丢弃未确认拖拽后，HALO 目标位为空且底部明确提示「尚未选择主角角色和光环」。"""
    return (frame.page == ui.Page.HALO and not frame.halo_target_present()
            and frame.has("尚未选择主角角色和光环", area=(740, 864, 1170, 918))
            and bool(frame.find("返回备战界面", area=ui.TEA_RETURN))
            and all(frame.halo_title_label(i) for i in range(2))
            and not frame.enabled_button(frame.find("确认", area=ui.HALO_CONFIRM)))


def read_choice(frame):
    if frame.page in edge_events.PAGES:
        return edge_events.read(frame)
    if frame.page == ui.Page.TEA:
        return edge_tea.read(frame)
    if frame.page in (ui.Page.BOARD, ui.Page.SHOP):
        return None
    if frame.page in (ui.Page.CHOICE, ui.Page.HALO):
        options = _options(frame)
        if not options and not can_skip(frame):
            if _empty_halo_target(frame):
                return Snapshot(frame.stage or "choice/HALO/主角光环", frame.halo_gold,
                                frame.squad_health, None, None, None, None, None, None,
                                choices=(), rerolls=(), page="HALO", allowed=(),
                                choice_kind="主角光环", choice_counts=(("halo_target_empty", 1),))
            if frame.choice == "补给阶段":
                layout = frame.supply_layout
                diag = (f"supply_cards_{len(frame.supply_cards(layout))}_of_{len(layout)}"
                        if layout else "supply_layout_unknown")
            else:
                diag = f"choice_options_{frame.page.name.lower()}"
            raise UnstableFrame("未能确认当前节点的全部选项", diagnosis=diag)
        refresh = _refresh(frame)
        kind = "主角光环" if frame.page == ui.Page.HALO else frame.choice
        counts = [(f"reroll:{key}", value[0]) for key, value in refresh.items()]
        if kind in ui.INVESTMENT_CHOICES and investment.golden_menu(frame):
            counts.append(("golden_menu", 3))
        if kind in investment.KINDS and frame.investment_confirm(enabled_only=True):
            counts.append(("investment_preselected", 1))
        if kind == "补给阶段":
            selection = frame.supply_selection()
            if selection is None:
                raise UnstableFrame("未能确认补给选中数量", diagnosis="supply_selection_unknown")
            counts.append(("selected", selection[0]))
            counts.append(("required", selection[1]))
        allowed = ["pick"] if options else []
        if refresh:
            allowed.append("reroll")
        if can_skip(frame):
            allowed.append("skip")
        return Snapshot(frame.stage or f"choice/{frame.page.name}/{kind}",
                        frame.halo_gold if frame.page == ui.Page.HALO else frame.gold,
                        frame.squad_health, None, None, None, None, None, None,
                        choices=tuple(name for name, _ in options), rerolls=tuple(refresh),
                        page=frame.page.name, allowed=tuple(allowed), choice_kind=kind,
                        choice_counts=tuple(counts))
    if frame.page == ui.Page.CONFIRM_FIGHT:
        button = frame.find("确认", area=(780, 605, 1280, 830))
        return Snapshot(frame.stage or "choice/出战确认", None, None, None, None, None, None, None, None,
                        page="CONFIRM_FIGHT", choice_kind="出战确认", choices=("确认出战",) if button else (),
                        allowed=("pick",) if button else ())
    if frame.page in (ui.Page.BATTLE, ui.Page.HALO_REPLACE, ui.Page.REVEAL,
                      ui.Page.NODE_RESULT, ui.Page.MATCH_RESULT,
                      ui.Page.TREASURY, ui.Page.BENCH_FULL, ui.Page.PREP_COLLAPSED, ui.Page.RAIL_SHOP,
                      ui.Page.BLACK_MARKET):
        return Snapshot(frame.stage, None, None, None, None, None, None, None, None,
                        page=frame.page.name, allowed=(), choice_kind=frame.page.name,
                        combat=frame.page == ui.Page.BATTLE)
    return None


def hero_button(frame):
    if frame.halo_preview():
        return frame.find("返回主角选择", area=ui.TEA_RETURN)
    button = frame.board_advance
    return button if button and button.text == "选择主角" else None


def hero_candidates(frame, state):
    slots = {s.index: s for s in frame.slots() if s.zone == "front" and s.occupied and not s.blocked}
    options = tuple(f"{p.slot} {p.name}" for p in state.pieces if p.slot.startswith("F")
                    and int(p.slot[1:]) - 1 in slots
                    and not frame.assigned_halo(slots[int(p.slot[1:]) - 1].point))
    return replace(state, choices=options, choice_kind="主角人选", allowed=("pick",) if options else ())


def _pick_hero(index, before, frame, io):
    key = before.choices[index - 1].split(" ", 1)[0]
    slot = io.ensure_target(frame, key, before)
    portrait = frame.slot_mark(slot.point)
    io.click(hero_button(frame).point)
    halo = io.wait(lambda f: f.page in (ui.Page.HALO, ui.Page.HALO_REPLACE))
    if halo.page == ui.Page.HALO_REPLACE:
        return
    scores = halo.halo_portrait_scores(ui.HALO_FRONT, portrait)
    if (slot.index >= len(scores) or scores[slot.index] < ui.HALO_PORTRAIT_MIN_SCORE
            or scores[slot.index] - max(s for i, s in enumerate(scores) if i != slot.index) < ui.HALO_PORTRAIT_MIN_GAP):
        raise AdvisorError("未能核对主角人选的前台位置")
    if io.roster.halo_target(halo) != key:
        io.drag(ui.HALO_FRONT[slot.index], ui.HALO_TARGET)
        io.wait(lambda f: f.page == ui.Page.HALO_REPLACE
                or f.page == ui.Page.HALO and io.roster.halo_target(f) == key)


def can_fight(frame):
    if frame.page != ui.Page.BOARD or not frame.stage:
        return False
    button = frame.board_advance
    return bool(button and button.text == "出战" and not frame.halo_preview())


def can_skip(frame):
    if frame.page == ui.Page.HALO:
        return bool(frame.halo_skip())
    if frame.page == ui.Page.CHOICE and frame.choice == "遭遇节点":
        return bool(frame.find("离开", "跳过", area=(215, 250, 1720, 1005)))
    if frame.page != ui.Page.BOARD or not frame.stage:
        return False
    button = frame.board_advance
    return bool(button and (button.text == "跳过" or re.fullmatch(r"跳过\([1-9]\d*/[1-9]\d*\)", button.text)))


def _new_components(kind, old, new):
    return (kind in ui.ITEM_CHOICES and len(old) == len(new) == 3 and tuple(old) != tuple(new)
            and all(item in BASIC for item in (*old, *new)))


def _changed(frame, before):
    if frame.page == ui.Page.BOARD and frame.halo_preview():
        return False
    if frame.page == ui.Page.HALO_REPLACE:
        return before.page == "HALO" or before.choice_kind in HALO_CHOICES
    if frame.page.name != before.page:
        return frame.page in (ui.Page.BOARD, ui.Page.SHOP, ui.Page.CHOICE, ui.Page.HALO,
                              ui.Page.REVEAL, ui.Page.BATTLE, ui.Page.NODE_RESULT, ui.Page.MATCH_RESULT,
                              ui.Page.HACK, ui.Page.GARDEN, ui.Page.RANGER, ui.Page.DANCE,
                              ui.Page.SVAROG_MODIFICATION, ui.Page.DRAGON_CLEANSE, ui.Page.DRAGON_BOND,
                              ui.Page.TREASURY, ui.Page.BENCH_FULL, ui.Page.TEA, ui.Page.PREP_COLLAPSED,
                              ui.Page.RAIL_SHOP, ui.Page.HALO_MENTOR)
    if frame.page == ui.Page.CHOICE:
        if frame.choice == before.choice_kind and frame.choice in ui.ITEM_CHOICES:
            return _new_components(frame.choice, before.choices, [name for name, _ in _options(frame)])
        return frame.choice != before.choice_kind or bool(
            frame.stage and before.stage and not before.stage.startswith("choice/") and frame.stage != before.stage)
    if frame.page == ui.Page.BOARD:
        return bool(frame.stage and before.stage and frame.stage != before.stage)
    return False


def send(op, before, frame, io):
    """一次派发。需要确认的选项只在本次选中后提交。"""
    if frame.page in edge_events.PAGES:
        return edge_events.send(op, before, frame, io)
    if frame.page == ui.Page.TEA:
        return edge_tea.send(op, before, frame, io)

    def click(point):
        io.check()
        io.click(point)

    if frame.page == ui.Page.CONFIRM_FIGHT:
        button = frame.find("确认", area=(780, 605, 1280, 830))
        if not button or op.code != "pick" or op.arg != 1:
            raise NotSent("未确认当前出战按钮")
        click(button.point)
        io.wait(lambda f: f.page in (ui.Page.BATTLE, ui.Page.NODE_RESULT, ui.Page.MATCH_RESULT))
        return
    if op.code == "fight":
        if not can_fight(frame):
            raise AdvisorError("当前无法确认出战按钮")
        click(frame.board_advance.point)
        if transition := getattr(io, "battle_transition", None):
            transition(before.stage)
            return
        fresh = io.wait(lambda f: f.page == ui.Page.CONFIRM_FIGHT or f.page in (
            ui.Page.BATTLE, ui.Page.NODE_RESULT, ui.Page.MATCH_RESULT))
        if fresh.page == ui.Page.CONFIRM_FIGHT:
            button = fresh.find("确认", area=(780, 605, 1280, 830))
            if not button:
                raise AdvisorError("未确认出战提示按钮")
            click(button.point)
            io.wait(lambda f: f.page in (ui.Page.BATTLE, ui.Page.NODE_RESULT, ui.Page.MATCH_RESULT))
        return
    if op.code == "skip":
        if not can_skip(frame):
            raise AdvisorError("当前没有明确的跳过按钮")
        if frame.page == ui.Page.HALO:
            button = frame.halo_skip()
        elif frame.page == ui.Page.CHOICE:
            button = frame.find("离开", "跳过", area=(215, 250, 1720, 1005))
        else:
            button = frame.board_advance
        if not button:
            raise AdvisorError("当前没有明确的跳过按钮")
        click(button.point)
        io.wait(lambda f: _changed(f, before))
        return
    if op.code == "reroll":
        if dict(before.choice_counts).get("investment_preselected"):
            raise NotSent("投资已有预选，未重选")
        refresh = _refresh(frame)
        if op.arg not in refresh or not refresh[op.arg][1]:
            raise AdvisorError("当前无法确认免费刷新")
        count, point = refresh[op.arg]
        click(point)

        def refreshed(f):
            if f.page.name != before.page or _changed(f, before):
                return False
            current = _refresh(f).get(op.arg)
            if current and current[0] == count - 1:
                options = _options(f)
                return bool(options and tuple(name for name, _ in options) != before.choices)
            # 最后一次免费刷新按钮可能消失。
            return bool(count == 1 and not current and _options(f)
                        and tuple(name for name, _ in _options(f)) != before.choices
                        and (f.page != ui.Page.HALO or (f.halo_refresh_status() or (0,))[0] > 0
                             or f.halo_refresh_status() == (0, 0)))

        io.wait(refreshed)
        return
    if op.code != "pick":
        raise AdvisorError("未知节点动作")
    if before.choice_kind == "主角人选":
        return _pick_hero(op.arg, before, frame, io)
    if frame.page == ui.Page.HALO and (not before.halo_target or io.roster.halo_target(frame) != before.halo_target):
        raise AdvisorError("主角身份未确认")
    options = _options(frame)
    if not 1 <= op.arg <= len(options) or tuple(name for name, _ in options) != before.choices:
        raise AdvisorError("选项已变化")
    if frame.page == ui.Page.CHOICE and frame.choice == "补给阶段":
        point = options[op.arg - 1][1]
        count = frame.supply_selection()
        if not count or count[0] >= count[1] or frame.supply_card_selected(point[0]):
            raise NotSent("补给选中状态不明确")
        click(point)
        fresh = io.wait(lambda f: _changed(f, before) or (
            f.page == ui.Page.CHOICE and f.choice == "补给阶段"
            and f.supply_selection() == (count[0] + 1, count[1])
            and f.supply_card_selected(point[0])))
        if _changed(fresh, before) or count[0] + 1 < count[1]:
            return
        button = fresh.find("确认", area=ui.SUPPLY_CONFIRM) or ui.Label("确认", (1692, 984))
        if not fresh.enabled_button(button):
            raise AdvisorError("补给确认尚未点亮")
        click(button.point)
        # 黑市只表示确认页已离开，不能当作选项已生效的回执。
        io.wait(lambda f: _changed(f, before) or f.page == ui.Page.BLACK_MARKET)
        return
    point = options[op.arg - 1][1]
    if frame.page == ui.Page.CHOICE and frame.choice in ("投资环境", *ui.INVESTMENT_CHOICES):
        return investment.submit(op.arg, before, frame, io, _options, _changed)
    if (frame.page == ui.Page.CHOICE and frame.choice in (*SPECIAL_CHOICES, *HERO_CHOICES, *HALO_CHOICES)
            and frame.choice_confirm()):
        raise NotSent("已有预选，无法确认当前目标")
    click(point)

    def selected(f):
        if _changed(f, before):
            return True
        if f.page.name != before.page or tuple(name for name, _ in _options(f)) != before.choices:
            return False
        if f.page == ui.Page.HALO:
            return io.roster.halo_target(f) == before.halo_target and f.halo_effect_selected(op.arg - 1)
        return bool(f.choice_confirm())

    fresh = io.wait(selected)
    if _changed(fresh, before):
        return
    # 道具和招募一般直接领取。只有出现点亮确认才继续。
    if fresh.page == ui.Page.HALO:
        button = fresh.find("确认", area=ui.HALO_CONFIRM)
    else:
        button = fresh.choice_confirm()
    if not button:
        raise AdvisorError("未确认当前选项的提交按钮")
    click(button.point)
    # 遭遇确认后若黑市主理人叠层弹出，只表示确认页已离开，随后在回执中单次点空白关闭并按底层页面对账。
    io.wait(lambda f: _changed(f, before)
            or (before.choice_kind == "遭遇节点" and f.page == ui.Page.BLACK_MARKET)
            or (f.page == ui.Page.CHOICE and f.choice == before.choice_kind
                and tuple(name for name, _ in _options(f)) != before.choices))


def receipt(op, before, after):
    """核对后续页面和动作证据。恢复时不沿用派发期间的临时证据。"""
    if before.get("page") in edge_events.NAMES:
        return edge_events.receipt(op, before, after)
    if before.get("page") == "TEA":
        return edge_tea.receipt(op, before, after)
    if (op.code == "pick" and after.page == "HALO_REPLACE"
            and (before.get("page") == "HALO" or before.get("choice_kind") in ("主角人选", *HALO_CHOICES))):
        return "no_effect"
    if op.code == "fight" or (op.code == "pick" and before.get("page") == "CONFIRM_FIGHT"):
        return "verified" if after.page in ("BATTLE", "NODE_RESULT", "MATCH_RESULT") else "unknown"
    if op.code == "pick" and before.get("choice_kind") == "主角人选":
        key = before["choices"][op.arg - 1].split(" ", 1)[0]
        return "verified" if after.page == "HALO" and after.halo_target == key else "unknown"
    if op.code in ("pick", "skip"):
        if op.code == "pick" and before.get("choice_kind") in investment.KINDS:
            if investment.golden_transition(before, op.arg, after):
                return "verified"
            if not investment.confirmed(op, before, after):
                return "unknown"
        successors = {
            "CHOICE": {"BOARD", "SHOP", "CHOICE", "HALO", "REVEAL", "BATTLE", "NODE_RESULT", "MATCH_RESULT",
                       "HACK", "GARDEN", "RANGER", "DANCE", "SVAROG_MODIFICATION", "DRAGON_CLEANSE",
                       "DRAGON_BOND", "TREASURY", "BENCH_FULL", "TEA", "PREP_COLLAPSED", "HALO_MENTOR", "RAIL_SHOP"},
            "HALO": {"BOARD", "HALO_MENTOR", "CHOICE", "REVEAL", "BATTLE", "NODE_RESULT"},
            "BOARD": {"BOARD", "CHOICE", "HALO", "REVEAL", "BATTLE", "NODE_RESULT", "MATCH_RESULT"},
        }
        old_page = before.get("page")
        if after.choice_kind == "主角人选" and old_page == "HALO":
            return "unknown"
        if after.page in successors.get(old_page, set()):
            if after.page != old_page:
                return "verified"
            if after.choice_kind and after.choice_kind != before.get("choice_kind"):
                return "verified"
            if (after.stage and before.get("stage") and not before["stage"].startswith("choice/")
                    and after.stage != before["stage"]):
                return "verified"
        if op.code == "pick" and _new_components(after.choice_kind, before["choices"], after.choices):
            return "verified"
        if op.code == "pick" and after.choice_kind == "补给阶段":
            old, new = dict(before.get("choice_counts", ())), dict(after.choice_counts)
            if (old.get("required") == new.get("required") and "selected" in old
                    and new.get("selected") == old["selected"] + 1
                    and list(after.choices) == before.get("choices")):
                return "verified"
        return "unknown"
    if op.code == "reroll" and after.page == before.get("page"):
        old, new = dict(before.get("choice_counts", ())), dict(after.choice_counts)
        key = "reroll:" + str(op.arg)
        count = old.get(key)
        choices = before["choices"]
        if (after.stage != before["stage"] or after.choice_kind != before["choice_kind"]
                or not choices or len(choices) != len(after.choices)):
            return "unknown"
        index = {"left": 0, "right": -1}.get(op.arg)
        if index is not None and choices[index] == after.choices[index]:
            return "unknown"
        if (count and new.get(key, 0) == count - 1 and list(after.choices) != choices
                and after.gold == before.get("gold")):
            return "verified"
    return "unknown"
