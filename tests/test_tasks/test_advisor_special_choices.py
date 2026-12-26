from types import SimpleNamespace
from dataclasses import replace

import pytest

from tasks.weekly.currency_wars_ui import Label, Page
from tasks.weekly.currency_advisor.edge_choices import read_choice, receipt, send
from tasks.weekly.currency_advisor.executor import NotSent
from tasks.weekly.currency_advisor.protocol import Op


class Frame:
    page = Page.CHOICE
    stage = "1-2"
    gold = 12
    squad_health = 80

    def __init__(self, title, *, missing=False, confirm=False):
        self.choice = title
        self.confirm = confirm
        self.labels = []
        for i, x in enumerate((450, 960, 1460)):
            self.labels.append(Label(f"伙伴{chr(65 + i)}", (x, 390)))
            if not missing or i != 1:
                self.labels.append(Label("获得奖励", (x, 440)))

    def texts(self, area):
        left, top, right, bottom = area
        return tuple(label for label in self.labels if left <= label.point[0] < right
                     and top <= label.point[1] < bottom)

    def choice_confirm(self):
        return Label("确认选择", (980, 980)) if self.confirm else None


@pytest.mark.parametrize("title", ["奇遇伙伴", "选择奇遇", "奇遇效果", "伙伴事件"])
def test_special_choice_click_then_enabled_confirm(title):
    initial = Frame(title)
    state = read_choice(initial)
    assert len(state.choices) == 3 and "获得奖励" in state.choices[1]
    selected = Frame(title, confirm=True)
    destination = SimpleNamespace(page=Page.BOARD, stage="1-2", halo_preview=lambda: False)

    class IO:
        def __init__(self):
            self.frames = iter((selected, destination))
            self.clicks = []

        def check(self):
            pass

        def click(self, point):
            self.clicks.append(point)

        def wait(self, predicate):
            frame = next(self.frames)
            assert predicate(frame)
            return frame

    io = IO()
    send(Op("pick", 2), state, initial, io)
    assert io.clicks == [(960, 390), (980, 980)]
    after = replace(state, page="BOARD", choice_kind="")
    assert receipt(Op("pick", 2), state.facts(), after) == "verified"


def test_incomplete_or_preselected_special_cards_are_not_clicked():
    from tasks.weekly.currency_advisor import UnstableFrame

    with pytest.raises(UnstableFrame):
        read_choice(Frame("奇遇伙伴", missing=True))
    frame = Frame("奇遇伙伴", confirm=True)
    with pytest.raises(NotSent):
        send(Op("pick", 1), read_choice(frame), frame, SimpleNamespace())


def test_special_event_successor_and_same_page_are_distinguished():
    state = read_choice(Frame("伙伴事件"))
    assert receipt(Op("pick", 1), state.facts(), state) == "unknown"
    assert receipt(Op("pick", 1), state.facts(), replace(state, page="RANGER", choice_kind="")) == "verified"


@pytest.mark.parametrize("page", [Page.DANCE, Page.RANGER, Page.DRAGON_BOND, Page.DRAGON_CLEANSE,
                                  Page.HALO_MENTOR, Page.GARDEN, Page.HACK, Page.SVAROG_MODIFICATION])
def test_event_cards_rechecked_before_confirmation(page):
    one, two = Label("召唤", (601, 350)), Label("治疗", (902, 350))
    confirm = Label("确认选择", (1492, 599))

    def event(count):
        def button():
            return confirm if count == (2 if page == Page.DANCE else 1) else None

        return SimpleNamespace(
            page=page, stage="1-2", gold=10, squad_health=80, employee_event_candidates=(one, two),
            dance_cards=((one, 601), (two, 902)), employee_event_card_selected=lambda x: x in (601, 902)[:count],
            employee_event_confirm=button, mentor_candidates=(one, two), mentor_confirm=button,
            dragon_affixes=(one, two), dragon_confirm=button, dragon_bond_confirm=button,
            dragon_bond_card=lambda name: {"召唤": one, "治疗": two}.get(name),
            dragon_bond_selected=lambda card: card == one and count,
            board_effect_cards=((one, "友方提升"), (two, "敌方降低")),
            enabled_button=lambda _: button(), find=lambda *a, **kw: confirm,
            svarog_offers=((one, 0), (two, 1)), svarog_card_outlined=lambda card: card == one and count,
            garden_card_outlined=lambda card: card.point == one.point and count,
        )

    before = event(0)
    state = read_choice(before)
    if page == Page.SVAROG_MODIFICATION:
        assert state.choices == ("召唤",)
    turns = [event(1)] + ([event(2)] if page == Page.DANCE else []) + [SimpleNamespace(page=Page.BOARD)]
    clicks = []
    current = None

    def wait(predicate):
        nonlocal current
        frame = current = turns.pop(0)
        assert predicate(frame)
        return frame

    op = Op("pick", 1)
    send(op, state, before, SimpleNamespace(click=clicks.append, wait=wait, frame=lambda: current))
    assert clicks == [one.point] + ([two.point] if page == Page.DANCE else []) + [confirm.point]
    assert receipt(op, state.facts(), state) == "unknown"
    assert receipt(op, state.facts(), replace(state, page="BOARD")) == "verified"
    if page not in (Page.DANCE, Page.DRAGON_BOND, Page.SVAROG_MODIFICATION, Page.GARDEN):
        with pytest.raises(NotSent):
            send(op, state, event(1), SimpleNamespace())


@pytest.mark.parametrize("page", [Page.DANCE, Page.DRAGON_BOND, Page.SVAROG_MODIFICATION, Page.GARDEN])
def test_authorized_preselected_group_is_confirmed_without_reselection(page):
    from tasks.weekly.currency_advisor import edge_events

    one, two = Label("召唤", (601, 350)), Label("治疗", (902, 350))
    confirm = Label("确认选择", (1492, 599))
    selected = SimpleNamespace(
        page=page, stage="1-2", gold=10, squad_health=80,
        dance_cards=((one, 601), (two, 902)), employee_event_card_selected=lambda x: True,
        employee_event_confirm=lambda: confirm, dragon_bond_card=lambda name: {"召唤": one, "治疗": two}.get(name),
        dragon_bond_selected=lambda card: card == one, dragon_bond_confirm=lambda: confirm,
        svarog_offers=((one, 0), (two, 1)), svarog_card_outlined=lambda card: card == one,
        board_effect_cards=((one, "友方提升。"), (two, "敌方降低。")),
        garden_card_outlined=lambda card: card.point == one.point,
        enabled_button=lambda _: confirm, find=lambda *a, **kw: confirm,
    )
    state = edge_events.read(selected)
    assert state.choice_counts and state.allowed == ("pick",)
    clicks = []
    destination = SimpleNamespace(page=Page.BOARD)
    io = SimpleNamespace(click=clicks.append, frame=lambda: selected,
                         wait=lambda predicate: destination if predicate(destination) else pytest.fail("未转场"))
    edge_events.send(Op("pick", 1), state, selected, io)
    assert clicks == [confirm.point]
    if page == Page.DRAGON_BOND:
        with pytest.raises(NotSent):
            edge_events.send(Op("pick", 2), state, selected, SimpleNamespace())

    changed = SimpleNamespace(**vars(selected))
    if page == Page.SVAROG_MODIFICATION:
        changed.svarog_offers = ((one, 1), (two, 1))
    elif page == Page.DRAGON_BOND:
        changed.dragon_bond_selected = lambda card: card == two
    elif page == Page.GARDEN:
        changed.garden_card_outlined = lambda card: card.point == two.point
    else:
        changed.employee_event_card_selected = lambda x: x == 601
    clicks.clear()
    io.frame = lambda: changed
    with pytest.raises(Exception, match="选中状态或免费报价"):
        edge_events.send(Op("pick", 1), state, selected, io)
    assert not clicks


def test_dance_only_adds_missing_authorized_partner():
    from tasks.weekly.currency_advisor import edge_events

    cards = tuple((Label(name, (x, 350)), x) for name, x in (("甲角", 500), ("乙角", 900), ("丙角", 1300)))
    confirm = Label("确认选择", (1492, 599))

    def frame(selected):
        return SimpleNamespace(page=Page.DANCE, stage="1-2", gold=10, squad_health=80, dance_cards=cards,
                               employee_event_card_selected=lambda x: x in selected,
                               employee_event_confirm=lambda: confirm if len(selected) == 2 else None)

    initial, selected = frame({500}), frame({500, 1300})
    state = edge_events.read(initial)
    clicks = []
    destination = SimpleNamespace(page=Page.BOARD)
    turns = iter((selected, destination))

    def wait(predicate):
        fresh = next(turns)
        assert predicate(fresh)
        return fresh

    io = SimpleNamespace(click=clicks.append, wait=wait, frame=lambda: selected)
    edge_events.send(Op("pick", 2), state, initial, io)
    assert clicks == [cards[2][0].point, confirm.point]
    with pytest.raises(NotSent):
        edge_events.send(Op("pick", 3), state, initial, SimpleNamespace())


@pytest.mark.parametrize("price", [1, None])
def test_svarog_rejects_outlined_paid_or_unknown_card(price):
    from tasks.weekly.currency_advisor import edge_events

    free, other = Label("免费", (500, 285)), Label("其他", (900, 285))
    frame = SimpleNamespace(page=Page.SVAROG_MODIFICATION, stage="1-2", gold=10, squad_health=80,
                            svarog_offers=((free, 0), (other, price)),
                            svarog_card_outlined=lambda card: card == other,
                            employee_event_confirm=lambda: Label("确认选择", (1492, 599)))
    state = edge_events.read(frame)
    assert state.allowed == ()
    with pytest.raises(NotSent):
        edge_events.send(Op("pick", 1), state, frame, SimpleNamespace())


def test_svarog_read_omits_dimmed_hp_for_multiframe_stability():
    from PIL import Image
    from tasks.weekly.currency_advisor import adapter, edge_events

    one = Label("反击模组", (650, 285))
    two = Label("导弹模组", (1046, 285))
    hp_samples = iter([92, 22, 2, None, 22, 92])

    def capture():
        hp = next(hp_samples, 92)
        img = Image.new("RGB", (1920, 1080), (hp or 0, 0, 0))
        return SimpleNamespace(
            image=img,
            page=Page.SVAROG_MODIFICATION,
            stage="3-1",
            gold=35,
            squad_health=hp,
            svarog_offers=((one, 0), (two, 0)),
            svarog_card_outlined=lambda card: False,
        )

    reader = adapter.EdgeReader(capture, adapter.read_visible)
    first = reader()
    second = reader()
    assert first.page == "SVAROG_MODIFICATION"
    assert first.hp is None and second.hp is None
    assert first == second
    assert edge_events.read(capture()).hp is None


def test_garden_strips_trailing_period_and_recovers_partial_on_preselected_card():
    from tasks.weekly.currency_advisor import edge_events

    one, two = Label("努努斯", (488, 403)), Label("车厘比斯", (908, 403))
    confirm = Label("确认选择", (1492, 600))

    def frame(selected_card, *, period=True):
        suffix = "。" if period else ""
        return SimpleNamespace(
            page=Page.GARDEN, stage="3-2", gold=45, squad_health=94,
            board_effect_cards=((one, f"普攻伤害提升16%{suffix}"), (two, "治疗提升10%。")),
            garden_card_outlined=lambda card: selected_card is not None and card.point == selected_card.point,
            enabled_button=lambda _: confirm if selected_card else None,
            find=lambda *a, **kw: confirm if selected_card else None,
        )

    before_state = edge_events.read(frame(None, period=True))
    assert before_state.hp is None
    assert before_state.choices == ("努努斯 / 普攻伤害提升16%", "车厘比斯 / 治疗提升10%")
    assert before_state.choice_counts == ()

    # 模拟 tx170 历史账本中带尾句号的 before.choices
    legacy_before = before_state.facts() | {
        "choices": ["努努斯 / 普攻伤害提升16%。", "车厘比斯 / 治疗提升10%。"]
    }
    after_selected = edge_events.read(frame(one, period=False))
    assert edge_events.receipt(Op("pick", 1), legacy_before, after_selected) == "partial"
    assert edge_events.receipt(Op("pick", 1), legacy_before, edge_events.read(frame(two, period=False))) == "unknown"
    assert edge_events.receipt(Op("pick", 1), legacy_before, before_state) == "unknown"

    # 点卡后即使尾句号消失也能继续点击确认选择
    clicks = []
    dest = SimpleNamespace(page=Page.BOARD)
    mid = frame(one, period=False)
    turns = iter((mid, dest))
    current = None

    def wait(predicate):
        nonlocal current
        current = next(turns)
        assert predicate(current)
        return current

    io = SimpleNamespace(click=clicks.append, wait=wait, frame=lambda: current)
    edge_events.send(Op("pick", 1), before_state, frame(None, period=True), io)
    assert clicks == [one.point, confirm.point]


@pytest.mark.parametrize(("gold", "selected", "expected"), [
    (45, None, "no_effect"),
    (44, None, "unknown"),
    (45, "two", "unknown"),
])
def test_garden_recover_closes_no_effect_when_reconnect_drops_selection(tmp_path, gold, selected, expected):
    from tasks.weekly.currency_advisor import edge_events
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.executor import Wait
    from tasks.weekly.currency_advisor.ledger import Ledger
    from utils.pause import PauseController

    one, two = Label("努努斯", (488, 403)), Label("车厘比斯", (908, 403))
    confirm = Label("确认选择", (1492, 600))
    chosen = two if selected == "two" else None
    before = edge_events.read(SimpleNamespace(
        page=Page.GARDEN, stage="3-2", gold=45, squad_health=94,
        board_effect_cards=((one, "普攻伤害提升16%。"), (two, "治疗提升10%。")),
        garden_card_outlined=lambda card: False,
        enabled_button=lambda _: None,
    )).facts() | {"choices": ["努努斯 / 普攻伤害提升16%。", "车厘比斯 / 治疗提升10%。"]}
    after = edge_events.read(SimpleNamespace(
        page=Page.GARDEN, stage="3-2", gold=gold, squad_health=94,
        board_effect_cards=((one, "普攻伤害提升16%"), (two, "治疗提升10%。")),
        garden_card_outlined=lambda card: chosen is not None and card.point == chosen.point,
        enabled_button=lambda _: confirm if chosen else None,
    ))
    with Ledger(tmp_path / "db", "test") as db:
        tx = db.plan("match", "3-2", 84, {"pick": 1}, before)
        db.transition(tx, "attempted")
        db.transition(tx, "unknown", after=None, reason="dispatch")
        backend = EdgeBackend(SimpleNamespace(), lambda: after)
        backend.reader = lambda: after
        backend.observe = lambda: after
        rt = Runtime(backend, SimpleNamespace(), PauseController(), db, "match", wait=Wait(0, 0, 5))
        assert rt.recover(rollback_swap=True) == expected
        assert (db.pending() is None) == (expected == "no_effect")


def test_hack_unselected_red_prompt_blocks_confirm_until_card_selected():
    from PIL import Image, ImageDraw
    from tasks.weekly.currency_advisor import edge_events
    from tasks.weekly.currency_advisor.edge_perception import Frame as EdgeFrame

    def make_hack_frame(*, selected: bool):
        img = Image.new("RGB", (1920, 1080), (15, 20, 35))
        draw = ImageDraw.Draw(img)
        draw.rectangle((1420, 588, 1571, 610), fill="white")
        if not selected:
            draw.rectangle((1320, 529, 1655, 560), fill=(201, 97, 82))
        words = (
            Label("备战阶段", (324, 72)), Label("1-6", (320, 110)),
            Label("我来当（？）策划", (1047, 78)), Label("请选择一个骇入效果", (1047, 135)),
            Label("破解芯片LV.1", (653, 392)), Label("弱化后续随机节点。", (760, 354)),
            Label("炫酷墨镜LV.1", (1164, 392)), Label("提高隐藏分档位。", (1270, 354)),
            Label("确认选择", (1492, 600)), Label("88", (1454, 78)), Label("24", (1652, 920)),
        )
        if not selected:
            words += (Label("请选择孩入效果", (1492, 546)),)
        return EdgeFrame(img, words)

    unselected = make_hack_frame(selected=False)
    selected = make_hack_frame(selected=True)
    assert unselected.page == selected.page == Page.HACK
    assert unselected.hack_unselected_prompt() is True
    assert edge_events._confirm(unselected) is None
    assert edge_events.read(unselected).hp is None
    assert selected.hack_unselected_prompt() is False
    assert edge_events._confirm(selected) is not None

    state = edge_events.read(unselected)
    clicks = []
    after = SimpleNamespace(page=Page.BOARD)
    turns = iter((selected, after))

    def wait(predicate):
        fresh = next(turns)
        assert predicate(fresh)
        return fresh

    io = SimpleNamespace(click=clicks.append, wait=wait, frame=lambda: selected)
    edge_events.send(Op("pick", 1), state, unselected, io)
    assert clicks == [(653, 392), (1492, 600)]
