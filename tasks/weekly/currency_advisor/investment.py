"""投资选中判定。画面中的卡组、选中证据、提交后的回执分别核对。"""

import re

import numpy as np

from .. import currency_wars_ui as ui
from . import AdvisorError
from .executor import NotSent
from .perception import choice_annotations
from .ports import Selection

KINDS = ("投资环境", *ui.INVESTMENT_CHOICES)


def result_labels(frame):
    """只采集明确注明投资结果的整行文字，不在整屏中搜索卡名。"""
    labels = getattr(frame, "texts", lambda area: ())((100, 90, 1820, 980))
    return tuple(sorted({label.text for label in labels if re.fullmatch(
        r"(?:已获得|已选择|当前)投资(?:环境|策略)[：:][^：:]{1,100}", label.text)}))


def _marked(frame):
    columns = set()
    for i in range(3):
        x, _ = frame.investment_card_point(i)
        if frame.find("已选择", "已选中", area=(x - 170, 175, x + 170, 850)):
            columns.add(i)
    return columns


def _outline(before, frame):
    # 两侧各有贯穿卡片主体的新亮边才计入。单个角标、文字或中央动画不算。
    columns = set()
    paired = len(frame.investment_groups) == 2
    inner, outer = (147, 198) if paired else (180, 260)
    for i in range(3):
        x, _ = frame.investment_card_point(i)
        edges = []
        for left, right in ((x - outer, x - inner), (x + inner, x + outer)):
            area = left, 335, right, 720
            old = np.asarray(before.crop(area), dtype=np.int16)
            now = np.asarray(frame.crop(area), dtype=np.int16)
            bright = (now.mean(axis=2) >= 155) & ((now - old).mean(axis=2) >= 50)
            edges.append(2 <= np.count_nonzero(bright.mean(axis=0) >= 0.75) <= 20)
        if all(edges):
            columns.add(i)
    return columns


def has_preselection(frame):
    return bool(frame.investment_confirm(enabled_only=True) or _marked(frame))


def golden_menu(frame):
    # S2 official_config.json「黄金投资」：立即三选一、3 次刷新。只读标记，不扩展刷新权限。
    return (frame.page == ui.Page.CHOICE and frame.choice in ui.INVESTMENT_CHOICES
            and len(frame.investment_groups) == 3 and all(frame.investment_titles())
            and all(frame.find("刷新次数3", area=(x+18, y-31, x+176, y+31))
                    for x, y in ui.INVESTMENT_REFRESH))


def golden_transition(before, index, after):
    original = [choice_annotations(c, 0) for c in before.get("choices", ())]
    current = [choice_annotations(c, 0) for c in after.choices]
    return (before.get("page") == "CHOICE" and before.get("choice_kind") in ui.INVESTMENT_CHOICES
            and after.page == "CHOICE" and after.choice_kind == before["choice_kind"]
            and after.stage == before["stage"] and not after.investment_results
            and len(original) == len(set(original)) == 3 and 1 <= index <= 3
            and original[index-1] == "黄金投资" and not dict(before.get("choice_counts", ())).get("golden_menu")
            and dict(after.choice_counts).get("golden_menu") == 3
            and not dict(after.choice_counts).get("investment_preselected")
            and len(current) == len(set(current)) == 3 and all(current) and set(current).isdisjoint(original))


def submit(index, before, frame, io, options, changed):
    groups = frame.investment_groups
    target = set(groups[index - 1])
    initial = options(frame)
    if has_preselection(frame):
        raise NotSent("投资已有预选，未覆盖或提交，请核对当前目标")
    io.click(initial[index - 1][1])
    previous = None

    def selected(f):
        nonlocal previous
        if changed(f, before):
            return True
        if (f.page != ui.Page.CHOICE or f.choice != before.choice_kind
                or f.stage != frame.stage or f.investment_groups != groups or options(f) != initial):
            previous = None
            return False
        button = f.investment_confirm(enabled_only=True)
        if not button:
            previous = None
            return False
        marks, outline = _marked(f), _outline(frame, f)
        if (marks | outline) - target:
            raise AdvisorError("投资选中位置与顾问目标不符，未点击确认，请核对后对账")
        evidence = (button.point, frozenset(marks), frozenset(outline)) if target in (marks, outline) else None
        stable = evidence is not None and evidence == previous
        previous = evidence
        return stable

    fresh = io.wait(selected, message="未连续确认目标投资卡已选中，未点击确认，请核对后对账")
    if changed(fresh, before):
        return None  # 自动跳转仍需后续画面明确标明实际选项。
    io.click(previous[0])
    io.wait(lambda f: changed(f, before) or f.page == ui.Page.BLACK_MARKET
            or (choice_annotations(before.choices[index-1], 0) == "黄金投资" and golden_menu(f)
                and tuple(name for name, _ in options(f)) != before.choices),
            message="提交投资后未确认转场，已保留交易锁")
    return Selection(before.stage, before.choice_kind, before.choices, index)


def confirmed(op, before, after):
    kind, choices = before["choice_kind"], tuple(before["choices"])
    if not 1 <= op.arg <= len(choices):
        return False
    stage = before["stage"]
    if stage and after.stage and not stage.startswith("choice/") and not after.stage.startswith("choice/"):
        if stage != after.stage:
            return False
    label = "投资环境" if kind == "投资环境" else "投资策略"
    results = {re.split("[：:]", line, maxsplit=1)[1] for line in after.investment_results
               if re.match(f"(已获得|已选择|当前){label}[：:]", line)}
    if results:
        name = choice_annotations(choices[op.arg - 1], 0)
        old = before.get("investment_results", ())
        return (results == {name} and sum(choice_annotations(s, 0) == name for s in choices) == 1
                and not any(re.match(f"(已获得|已选择|当前){label}[：:]", line)
                            and re.split("[：:]", line, maxsplit=1)[1] == name for line in old))
    return before.get("_selection") == Selection(stage, kind, choices, op.arg)


def expected_panel(records, pending):
    """仅处理第二项策略。由连续回执找回选择页缺失的关卡和血量。"""
    if not records or records[-1] != pending or pending.before.get("investment_results"):
        return None
    picks = [r for r in records if "pick" in r.action and r.before.get("choice_kind") in KINDS
             and r.status != "no_effect"]
    if (len(picks) != 3 or picks[0].before["choice_kind"] != "投资环境"
            or picks[1].before["choice_kind"] not in ui.INVESTMENT_CHOICES
            or picks[-1] != pending or any(r.status != "verified" for r in picks[:-1])):
        return None
    names = []
    for r in picks:
        options = [choice_annotations(s, 0) for s in r.before["choices"]]
        index = r.action["pick"]
        if not 1 <= index <= len(options) or options.count(options[index - 1]) != 1:
            return None
        names.append(options[index - 1])
    if not all(names) or len(set(names)) != 3:
        return None

    current = pending
    for prev in reversed(records[:-1]):
        if (current.before.get("page") != "CHOICE" or not current.stage.startswith("choice/")
                or current.before.get("choice_kind") not in ui.INVESTMENT_CHOICES
                or prev.status != "verified" or prev.after != current.before):
            return None
        if "reroll" not in prev.action:
            hp = prev.before.get("hp")
            if (prev.before.get("page") == "GARDEN" and "pick" in prev.action and type(hp) is int
                    and hp > 0 and re.fullmatch(r"\d+-\d+", prev.stage) and prev.before["stage"] == prev.stage):
                return prev.stage, hp, *names
            return None
        current = prev


def info_panel(frame):
    """备战叠层的环境和两项策略标题。描述行、候选卡和普通备战页均不能作证。"""
    from .snapshot import Snapshot

    if (frame.page != ui.Page.CHOICE or frame.choice != "投资环境"
            or not frame.find("备战阶段", area=(350, 15, 600, 80))
            or not frame.find("购买经验", area=ui.BOARD_XP)
            or not frame.find("出战", area=ui.BOARD_FIGHT)
            or not frame.find("商店", area=ui.BOARD_SHOP)):
        return None

    def row(y):
        return tuple(label.text for label in frame.texts((805, y - 15, 1160, y + 15)))

    if row(198) != ("投资环境",) or row(378) != ("投资策略",) or row(706):
        return None
    titles = [row(y) for y in (246, 426, 566)]
    if any(len(title) != 1 for title in titles):
        return None
    return Snapshot(frame.stage, frame.gold, frame.squad_health, frame.level, frame.experience,
                    None, None, None, None, page="INVESTMENT_INFO", allowed=(),
                    investment_results=tuple(title[0] for title in titles))


def precision_reward_baseline(journal, pending):
    """S2 精密拆装·彩：knowledge/official_config.json 14141–14142，两个奖励须同时新增。
    仅用于同局上一战到本节点投资的连续记录，不从羁绊、点击或单个物品推断结果。
    """
    if (not pending or pending.status != "unknown" or pending.reason != "dispatch"
            or pending.before.get("choice_kind") not in ui.INVESTMENT_CHOICES
            or pending.before.get("page") != "CHOICE" or pending.before.get("investment_results")
            or not hasattr(journal, "load_run") or journal.interrupted_swap()):
        return None
    index = pending.action.get("pick")
    choices = [choice_annotations(c, 0) for c in pending.before.get("choices", ())]
    if (type(index) is not int or not 1 <= index <= len(choices) or len(set(choices)) != 3
            or len(choices) != 3 or choices[index-1] != "精密拆装·彩"):
        return None
    run = journal.load_run() or {}
    if (run.get("match") != pending.match or run.get("phase") != "playing"
            or not re.fullmatch(r"[1-3]-[1-9]", run.get("stage") or "")):
        return None
    history = journal.history(pending.match, pending.stage, all_stages=True)
    if not history or history[-1] != pending:
        return None
    current = pending
    for prev in reversed(history[:-1]):
        if prev.status != "verified":
            return None
        if "reroll" in prev.action:
            if (prev.after != current.before or prev.stage != pending.stage
                    or prev.before.get("choice_kind") != pending.before["choice_kind"]):
                return None
            current = prev
            continue
        old = prev.before
        if (prev.action != {"fight": True} or old.get("page") != "BOARD"
                or prev.stage != run.get("last_node") or prev.stage != old.get("stage")
                or (prev.after or {}).get("page") != "BATTLE" or not old.get("occupied")
                or not old.get("capacity") or not old.get("level")
                or not isinstance(old.get("bag_space"), int) or old["bag_space"] < 1
                or not isinstance(old.get("inventory"), list) or not isinstance(old.get("tools"), list)
                or "随便骰子·特权" in old["inventory"] or "精密拆装扳手" in old["inventory"]
                or "精密拆装扳手" in dict(old.get("tools", ()))):
            return None
        plane, node = map(int, run["stage"].split("-"))
        if prev.stage == f"{plane}-{node-1}":
            return run["stage"], old
        return None
    return None


def precision_reward_matches(baseline, state):
    stage, old = baseline
    if (state.page != "BOARD" or state.stage != stage or state.investment_results
            or state.choices or state.combat or state.gold is None or not state.hp
            or state.level != old["level"] or list(state.capacity or ()) != old["capacity"]
            or state.bag_space != old["bag_space"] - 1 or not state.occupied):
        return False
    # 逐格核对占用与星级。其他装备、未知项的数量和顺序都必须保留。
    if [list(row[:3]) for row in state.occupied] != [row[:3] for row in old["occupied"]]:
        return False
    wrench = "精密拆装扳手"
    tools = dict(state.tools)
    prior = dict(old["tools"])
    if (dict(state.tool_details).get(wrench) != wrench or tools.get(wrench) != -1
            or any(tools.get(k) != v for k, v in prior.items())):
        return False
    stock = [name for name in state.inventory if name not in tools]
    return stock == [name for name in old["inventory"] if name not in prior] + ["随便骰子·特权"]
