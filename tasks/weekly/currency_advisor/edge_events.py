"""独立事件页面。只枚举具名且免费的选项，提交前复核选择状态。"""

from itertools import combinations

from .. import currency_wars_ui as ui
from ..currency_wars_ui import Page
from . import AdvisorError, UnstableFrame
from .executor import NotSent
from .snapshot import Snapshot


PAGES = frozenset({Page.RANGER, Page.DANCE, Page.SVAROG_MODIFICATION, Page.DRAGON_CLEANSE,
                   Page.DRAGON_BOND, Page.GARDEN, Page.HACK, Page.HALO_MENTOR})
SUCCESSORS = PAGES | {Page.BOARD, Page.SHOP, Page.CHOICE, Page.HALO, Page.TEA, Page.REVEAL,
                      Page.PREP_COLLAPSED, Page.TREASURY, Page.BENCH_FULL, Page.BATTLE, Page.NODE_RESULT, Page.MATCH_RESULT}
NAMES = {p.name for p in PAGES}
MARKED = {Page.DANCE, Page.DRAGON_BOND, Page.SVAROG_MODIFICATION, Page.GARDEN}


def _canonical_choices(choices):
    return tuple(c.rstrip("。.") for c in choices)


def _cards(f):
    page = f.page
    if page == Page.DANCE:
        labels = [card for card, _ in f.dance_cards]
    elif page == Page.RANGER:
        labels = f.employee_event_candidates
    elif page == Page.HALO_MENTOR:
        labels = f.mentor_candidates
    elif page == Page.SVAROG_MODIFICATION:
        labels = [card for card, price in f.svarog_offers if price == 0]
    elif page == Page.DRAGON_CLEANSE:
        labels = f.dragon_affixes
    elif page == Page.DRAGON_BOND:
        labels = [card for name in ui.DRAGON_BOND_NAMES if (card := f.dragon_bond_card(name))]
    else:
        labels = [ui.Label(f"{card.text} / {effect.rstrip('。.')}", card.point)
                  for card, effect in f.board_effect_cards if effect]
    return tuple(sorted((card for card in labels if card.text not in ("候选角色", "敌人词缀", "强化模组")),
                        key=lambda card: card.point[0]))


def _options(f):
    cards = _cards(f)
    if len(set(c.text for c in cards)) != len(cards):
        return ()
    return tuple(combinations(cards, 2 if f.page == Page.DANCE else 1))


def _names(options):
    return tuple(" + ".join(c.text for c in group) for group in options)


def read(frame):
    names = _names(_options(frame))
    if not 1 <= len(names) <= 16:
        raise UnstableFrame("未确认事件的具名免费选项")
    counts = ()
    allowed = ("pick",)
    if frame.page in MARKED:
        selected = _selected(frame)
        cards = _cards(frame)
        if not selected <= {card.text for card in cards}:
            allowed = ()
        else:
            counts = tuple((f"selected_card:{i}", 1) for i, card in enumerate(cards, 1)
                           if card.text in selected)
    # 机心巧匠、巡海游侠、奇兽花园与我来当策划暗化模态会压暗右上角 BOARD_HP，局部 OCR 会在真值与误读/None 间抖动。
    hp = None if frame.page in (Page.SVAROG_MODIFICATION, Page.RANGER, Page.GARDEN, Page.HACK) else frame.squad_health
    return Snapshot(frame.stage or f"choice/{frame.page.name}", frame.gold, hp,
                    None, None, None, None, None, None, page=frame.page.name, choices=names,
                    choice_kind=frame.page.value, allowed=allowed, choice_counts=counts)


def _confirm(f):
    if f.page == Page.HALO_MENTOR:
        return f.mentor_confirm()
    if f.page == Page.DRAGON_CLEANSE:
        return f.dragon_confirm()
    if f.page == Page.DRAGON_BOND:
        return f.dragon_bond_confirm()
    if f.page == Page.HACK:
        prompt = getattr(f, "hack_unselected_prompt", None)
        if prompt and prompt():
            return None
        return f.enabled_button(f.find("确认选择", "确认更换", area=ui.BOARD_EFFECT_CONFIRM))
    if f.page == Page.GARDEN:
        return f.enabled_button(f.find("确认选择", area=ui.BOARD_EFFECT_CONFIRM))
    return f.employee_event_confirm()


def _selected(f):
    if f.page == Page.DANCE:
        return {card.text for card, x in f.dance_cards if f.employee_event_card_selected(x)}
    if f.page == Page.DRAGON_BOND:
        return {card.text for card in _cards(f) if f.dragon_bond_selected(card)}
    if f.page == Page.SVAROG_MODIFICATION:
        return {card.text if price == 0 else "收费或未知" for card, price in f.svarog_offers
                if f.svarog_card_outlined(card)}
    if f.page == Page.GARDEN:
        outlined = getattr(f, "garden_card_outlined", None)
        return {card.text for card in _cards(f) if outlined and outlined(card)}
    return None


def send(op, before, frame, io):
    options = _options(frame)
    if (op.code != "pick" or not 1 <= op.arg <= len(options)
            or _canonical_choices(_names(options)) != _canonical_choices(before.choices)):
        raise NotSent("选项已变化，保留事件现场")
    group = options[op.arg - 1]
    target = {card.text for card in group}
    marked = frame.page in MARKED
    chosen = _selected(frame) if marked else set()
    if (marked and (not chosen <= target or _confirm(frame) and chosen != target)
            or not marked and _confirm(frame)):
        raise NotSent("已有预选无法与本次授权核对，保留事件现场")

    def advanced(f):
        return f.page != frame.page and f.page in SUCCESSORS

    def selected(f):
        if (f.page != frame.page or f.stage != frame.stage
                or _canonical_choices(_names(_options(f))) != _canonical_choices(before.choices)):
            return False
        visible = _selected(f)
        if visible is not None and visible != chosen:
            return False
        return bool(_confirm(f)) if len(chosen) == len(group) else visible == chosen

    fresh = frame
    for index, card in enumerate(group):
        if card.text in chosen:
            continue
        chosen.add(card.text)
        io.click(_options(fresh)[op.arg - 1][index].point)
        fresh = io.wait(lambda f: advanced(f) or selected(f))
        if advanced(fresh):
            if len(chosen) < len(group):
                raise AdvisorError("共舞组合尚未选完，页面已变化")
            return
    if marked:
        # 确认前重新读取选中标记和报价，避免确认变动或付费卡片。
        fresh = io.frame()
        if (fresh.page != frame.page or fresh.stage != frame.stage
                or _canonical_choices(_names(_options(fresh))) != _canonical_choices(before.choices)
                or _selected(fresh) != target or not _confirm(fresh)):
            raise AdvisorError("事件选中状态或免费报价已变化，未确认")
    io.click(_confirm(fresh).point)
    io.wait(advanced)


def receipt(op, before, after):
    if (op.code == "pick" and after.page == before["page"] and after.page in {p.name for p in MARKED}
            and before["stage"] == after.stage
            and _canonical_choices(after.choices) == _canonical_choices(before["choices"])
            and "pick" in after.allowed and 1 <= op.arg <= len(after.choices)):
        # 中断发生在选卡和确认之间。只核实本次新增且属于授权组合的标记。
        names = list(dict.fromkeys(n for option in after.choices for n in option.split(" + ")))
        target = set(after.choices[op.arg - 1].split(" + "))
        indices = {f"selected_card:{i}" for i, name in enumerate(names, 1) if name in target}
        old = set(dict(before.get("choice_counts", ())))
        current = set(dict(after.choice_counts))
        # 全组选中时确认可能已经发出，重启后不能凭旧弹层重新提交。
        if old < current < indices or (after.page == "GARDEN" and not old and current == indices):
            return "partial"
    if (after.page == "BENCH_FULL" and before.get("stage") and not before["stage"].startswith("choice/")
            and after.stage != before["stage"]):
        return "unknown"
    if op.code == "pick" and after.page != before["page"] and after.page in {p.name for p in SUCCESSORS}:
        return "verified"
    return "unknown"
