"""茶歇页面仅使用可见按钮并核对转场。"""

from types import SimpleNamespace

import pytest

from tasks.weekly import currency_wars_ui as ui
from tasks.weekly.currency_advisor import AdvisorError, UnstableFrame, edge_tea
from tasks.weekly.currency_advisor.executor import NotSent
from tasks.weekly.currency_advisor.protocol import Op


def label(text, x, y):
    return ui.Label(text, (x, y))


class TeaFrame:
    def __init__(self, button=None, menu=(), confirm=None, signature=(), page=ui.Page.TEA, stage=None):
        self.page, self.stage = page, stage
        self.gold, self.squad_health = 15, 80
        self.button, self.tea_menu_actions = button, menu
        self.confirm, self.signature = confirm, signature

    def tea_button(self):
        return self.button

    def tea_signature(self):
        return self.signature

    def find(self, text, **kwargs):
        return self.confirm if text == "确认" else None

    def has(self, text, **kwargs):
        return self.find(text, **kwargs) is not None


class TeaIO:
    def __init__(self, frames):
        self.frames, self.clicks = iter(frames), []

    def check(self):
        pass

    def click(self, point):
        self.clicks.append(point)

    def wait(self, predicate):
        for frame in self.frames:
            if predicate(frame):
                return frame
        raise AdvisorError("未确认转场")


def test_menu_choices_and_confirmed_transition():
    chat, shake = label("聊一聊", 386, 837), label("摇一摇", 1534, 838)
    menu = TeaFrame(shake, (shake, chat))
    dialog = TeaFrame(label("美餐时间", 1200, 409), stage="1-8")
    state = edge_tea.read(menu)
    assert (state.stage, state.page, state.choice_kind, state.choices) == (
        "choice/茶歇", "TEA", "幕后茶歇", ("聊一聊", "摇一摇"))
    io = TeaIO([dialog])
    op = Op("pick", 2)
    edge_tea.send(op, state, menu, io)
    assert io.clicks == [shake.point]
    assert edge_tea.receipt(op, state.facts(), edge_tea.read(dialog)) == "verified"


@pytest.mark.parametrize("name", ["圆硬币咖啡", "美餐时间", "使出苍龙濯世吧！！！"])
def test_option_requires_visible_confirmation_and_progress(name):
    button = label(name, 1200, 409)
    initial = TeaFrame(button)
    selected = TeaFrame(button, confirm=label("确认", 1762, 482))
    done = TeaFrame(label("开启", 960, 983))
    state = edge_tea.read(initial)
    io = TeaIO([selected, done])
    edge_tea.send(Op("pick", 1), state, initial, io)
    assert io.clicks == [button.point, selected.confirm.point]
    assert edge_tea.receipt(Op("pick", 1), state.facts(), edge_tea.read(selected)) == "unknown"
    io = TeaIO([])
    with pytest.raises(NotSent):
        edge_tea.send(Op("pick", 1), edge_tea.read(selected), selected, io)
    assert not io.clicks


def test_continue_requires_real_change_and_refuses_unknown_controls():
    button = label("开启", 960, 983)
    initial = TeaFrame(button, signature=("领取茶歇奖励",))
    done = TeaFrame(page=ui.Page.BOARD)
    state = edge_tea.read(initial)
    io = TeaIO([done])
    edge_tea.send(Op("pick", 1), state, initial, io)
    assert io.clicks == [button.point]
    assert edge_tea.receipt(Op("pick", 1), state.facts(), state) == "unknown"
    with pytest.raises(UnstableFrame):
        edge_tea.read(TeaFrame())
    io = TeaIO([])
    with pytest.raises(NotSent):
        edge_tea.send(Op("pick", 1), state, TeaFrame(label("返回", 1175, 605)), io)
    assert not io.clicks


def test_same_button_can_advance_with_visible_dialogue_change():
    button = label("点击空白处继续", 960, 980)
    first = TeaFrame(button, signature=("第一段",))
    second = TeaFrame(button, signature=("第二段",))
    assert edge_tea.receipt(Op("pick", 1), edge_tea.read(first).facts(), edge_tea.read(second)) == "verified"


def coffee_frame(*extra, omit=()):
    from PIL import Image
    from tasks.weekly.currency_advisor.edge_perception import Frame

    labels = (label("1-8", 901, 64), label("返回备战界面", 1790, 66), label("醒香猫语", 960, 164),
              label("你要来杯咖啡吗？", 1496, 233), label("亮晶晶咖啡", 1214, 450),
              label("获得随机星徽，失去8生命值。", 1308, 521), label("黑漆漆咖啡", 1214, 614),
              label("获得轮滑鞋。", 1216, 684), label("返回", 1174, 809))
    frame = Frame(Image.new("RGB", (1920, 1080)), tuple(t for t in labels if t.text not in omit) + extra)
    frame.read_local = lambda area, **kw: {(962, 65, 1020, 102): "26", (1039, 65, 1093, 102): "19"}.get(area)
    return frame


def test_coffee_stable_across_avatar_noise_and_preserves_cost():
    from tasks.weekly.currency_advisor.adapter import EdgeReader

    first, second = coffee_frame(label("00", 1812, 356)), coffee_frame()
    assert first.tea_signature() == second.tea_signature()
    assert first.tea_button().point == (1214, 450)
    state = EdgeReader(iter((first, second, first)).__next__)()
    assert state.choices == ("亮晶晶咖啡（获得随机星徽，失去8生命值。）", "黑漆漆咖啡（获得轮滑鞋。）", "返回")
    assert (state.hp, state.gold, state.shop_version) == (26, 19, "")
    assert edge_tea.receipt(Op("pick", 2), state.facts(), edge_tea.read(second)) == "unknown"


@pytest.mark.parametrize("missing", ["亮晶晶咖啡", "黑漆漆咖啡", "获得轮滑鞋。", "返回"])
def test_incomplete_coffee_never_degrades_to_back(missing):
    with pytest.raises(UnstableFrame):
        edge_tea.read(coffee_frame(omit=(missing,)))


@pytest.mark.parametrize("index,y", [(1, 450), (2, 614)])
def test_coffee_confirm_only_own_row_and_require_progress(index, y):
    frame = coffee_frame()
    before = edge_tea.read(frame)
    selected = coffee_frame(label("确认", 1762, y + 72))
    done = TeaFrame(label("点击空白处继续", 1500, 922))
    io = TeaIO([selected, done])
    edge_tea.send(Op("pick", index), before, frame, io)
    assert io.clicks == [(1214, y), (1762, y + 72)]
    io = TeaIO([done])
    edge_tea.send(Op("pick", index), before, frame, io)
    assert io.clicks == [(1214, y)]
    io = TeaIO([])
    with pytest.raises(NotSent):
        edge_tea.send(Op("pick", index), before, selected, io)
    assert not io.clicks


@pytest.mark.parametrize("extra", [(label("确认", 1762, 522),),
                                    (label("确认", 1762, 522), label("确认", 1762, 686))])
def test_coffee_wrong_or_ambiguous_confirmation_stops(extra):
    frame = coffee_frame()
    io = TeaIO([coffee_frame(*extra)])
    with pytest.raises(AdvisorError):
        edge_tea.send(Op("pick", 2), edge_tea.read(frame), frame, io)
    assert io.clicks == [(1214, 614)]


def test_coffee_back_is_explicit_and_returns_to_menu():
    chat, heal = label("聊一聊", 386, 837), label("摇一摇", 1534, 838)
    frame = coffee_frame()
    io = TeaIO([TeaFrame(chat, (chat, heal))])
    edge_tea.send(Op("pick", 3), edge_tea.read(frame), frame, io)
    assert io.clicks == [(1174, 809)]


def test_r10_dialogue_ignores_ellipsis_header_and_fragment_noise_but_requires_new_body():
    from PIL import Image
    from tasks.weekly.currency_advisor.adapter import EdgeReader
    from tasks.weekly.currency_advisor.edge_perception import Frame

    def dialogue(header, punctuation, *body):
        f = Frame(Image.new("RGB", (1920, 1080)), (
            label("1-8", 862, 64), label(header, 994, 80), label("返回备战界面", 1790, 66),
            label(f"这，要不{punctuation}先告诉我这杯咖啡的成分吧？", 1467, 456),
            label("也跟着亮起来了。", 1388, 600), *body, label("点击空白处继续", 1492, 922)))
        f.read_local = lambda *a, **kw: None
        return f

    line = label("就是生命值也跟着暗了一点。", 1524, 706)
    first = dialogue("1819", "..", line)
    noisy = dialogue("19", "...", label("。", 1418, 515), line)
    state = EdgeReader(iter((first, noisy, first)).__next__)()
    op = Op("pick", 1)
    assert state.shop_version
    assert edge_tea.receipt(op, state.facts(), edge_tea.read(noisy)) == "unknown"
    earlier = edge_tea.read(dialogue("1819", "…"))
    assert edge_tea.receipt(op, earlier.facts(), state) == "verified"
    assert edge_tea.receipt(op, dict(earlier.facts(), shop_version="f" * 64), state) == "unknown"
    from tasks.weekly.currency_advisor.observation import receipt_projection
    assert receipt_projection(op, {}, earlier) != receipt_projection(op, {}, state)
    assert dialogue("19", ".", label("获得1.5金币", 1300, 706)).tea_signature() != (
        dialogue("19", ".", label("获得15金币", 1300, 706)).tea_signature())


def test_live10_tea_ocr_variant_neither_blocks_preflight_nor_verifies_progress():
    from PIL import Image
    from tasks.weekly.currency_advisor.adapter import EdgeReader, _same_snapshot
    from tasks.weekly.currency_advisor.edge_perception import Frame

    def frame(word):
        f = Frame(Image.new("RGB", (1920, 1080)), (
            label("1-8", 862, 64), label("返回备战界面", 1790, 66),
            label(f"真是一场{word}畅淋漓的冒险...要是能更轻松些", 1450, 455),
            label("就好了。", 1350, 530), label("点击空白处继续", 1492, 922)))
        f.read_local = lambda *args, **kwargs: None
        return f

    first, typo, next_line = frame("酣"), frame("醋"), frame("新")
    state = EdgeReader(iter((first, typo, first)).__next__)()
    assert _same_snapshot(state, edge_tea.read(typo))
    assert edge_tea.receipt(Op("pick", 1), state.facts(), edge_tea.read(typo)) == "unknown"
    io = TeaIO([typo, next_line])
    edge_tea.send(Op("pick", 1), state, typo, io)
    assert io.clicks == [(1492, 922)] and not list(io.frames)
    assert edge_tea.receipt(Op("pick", 1), dict(state.facts(), shop_version="tea2:old"), state) == "unknown"


def test_live10_changed_dialogue_rechecks_without_dispatch(tmp_path):
    from dataclasses import replace
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor import ViewChanged
    from tasks.weekly.currency_advisor.adapter import EdgeReader
    from tasks.weekly.currency_advisor.executor import Executor, Wait
    from tasks.weekly.currency_advisor.ledger import Ledger

    button = label("点击空白处继续", 960, 980)
    old, new = [edge_tea.read(TeaFrame(button, signature=(text,), stage="1-8")) for text in ("第一句", "第二句")]
    assert not edge_tea.dialogue_only_changed(old, replace(new, gold=1))
    assert not edge_tea.dialogue_only_changed(old, replace(new, choices=("领取",)))
    assert not edge_tea.dialogue_only_changed(old, replace(new, stage="2-1"))
    assert not edge_tea.dialogue_only_changed(old, replace(new, choice_counts=(("menu", 1),)))
    frames = iter([old, new, new, new, new, new])
    reader = EdgeReader(lambda: SimpleNamespace(image=SimpleNamespace(tobytes=lambda: b"test")),
                        lambda f: next(frames))
    assert reader() == new
    game = Mock()
    game.read.return_value = new
    with Ledger(tmp_path / "state", "test") as db:
        executor = Executor(game, db, "match", lambda: None, wait=Wait(0, 0, 3))
        with pytest.raises(ViewChanged):
            executor._step(Op("pick", 1), old, 1, 0, 0)
        assert not db.pending() and db.history("match", "1-8")[0].status == "rejected"
        game.dispatch.assert_not_called()
