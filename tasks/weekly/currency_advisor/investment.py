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
    inner, outer = (147, 198) if paired else (175, 239)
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
    io.wait(lambda f: changed(f, before), message="提交投资后未确认转场，已保留交易锁")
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
