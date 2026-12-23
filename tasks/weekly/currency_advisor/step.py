"""手工单步仅借用正在进行的局号，不进入整局状态机。"""

from dataclasses import replace
import re

from . import AdvisorError, InvalidPlan

PAGES = {"BOARD", "SHOP", "BENCH_FULL", "CHOICE"}
ACTIONS = {"b", "s", "mv", "eq", "xp", "rf", "pick", "reroll"}


def matches_page(expected, actual):
    if expected in ("DETAIL", "PARTNER_DETAIL"):
        return actual in ("BOARD", "BENCH_FULL")
    return expected == actual


def check_run(saved, mode, journal):
    if (not saved or saved.phase != "playing" or saved.mode != mode or mode not in ("normal", "overclock")
            or not re.fullmatch(r"[1-9][0-9]*-[1-9][0-9]*", saved.stage or "")):
        raise AdvisorError("单步需要模式一致、节点明确的 playing 整局断点")
    if journal.pending() or journal.interrupted_swap():
        raise AdvisorError("存在未决交易或未完成换人，请先对账")


def restrict(state):
    if state.page not in PAGES:
        raise AdvisorError("单步仅允许当前备战、商店、溢出或选择页")
    return replace(state, allowed=tuple(a for a in state.allowed if a in ACTIONS))


def validate(plan):
    if len(plan.ops) > 1:
        raise InvalidPlan("ops", "受控单步最多允许一个动作")
    for op in plan.ops:
        if (op.code not in ACTIONS or (op.code == "rf" and op.arg[0] != 1)
                or (op.code == "reroll" and op.arg == "all")):
            raise InvalidPlan("ops", "单步不允许复合动作、连续刷新或转入战斗")
