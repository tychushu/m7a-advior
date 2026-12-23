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
