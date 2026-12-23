from types import SimpleNamespace

import pytest

from tasks.weekly.currency_wars_ui import Label, Page
from tasks.weekly.currency_advisor import AdvisorError
from tasks.weekly.currency_advisor.edge_choices import can_fight, can_skip, read_choice, receipt, send
from tasks.weekly.currency_advisor.protocol import Op


class Frame:
    page = Page.CHOICE
    choice = "投资策略"
    stage = None
    gold = 12
    squad_health = 80
    uncollected_investment_columns = frozenset()
    investment_groups = ((0,), (1, 2))
    investment_refresh_points = ((400, 840), (1100, 840))

    def investment_confirm(self, **kwargs):
        return None

    def investment_titles(self):
        return ("甲", "乙", "丙")

    def investment_card_point(self, i):
        return ((400, 420), (900, 420), (1400, 420))[i]

    def investment_refresh_count(self, point):
        return 1 if point[0] == 400 else 0


def test_paired_investment_and_free_refresh_only():
    frame = Frame()
    state = read_choice(frame)
    assert state.stage == "choice/CHOICE/投资策略"
    assert state.choices == ("甲", "乙 + 丙")
    assert state.rerolls == ("left",)
    with pytest.raises(AdvisorError):
        send(Op("reroll", "right"), state, frame, SimpleNamespace())


def test_board_fight_and_explicit_skip():
    frame = Frame()
    frame.page = Page.BOARD
    frame.stage = "1-1"
    frame.board_advance = Label("出战", (1800, 750))
    frame.halo_preview = lambda: False
    assert read_choice(frame) is None
    assert can_fight(frame)
    assert not can_skip(frame)
    frame.board_advance = Label("跳过(1/2)", (1800, 750))
    assert can_skip(frame)
    assert not can_fight(frame)
    frame.board_advance = Label("跳过提示", (1800, 750))
    assert not can_skip(frame)


def test_fight_requires_confirm_before_clicking():
    board = Frame()
    board.page = Page.BOARD
    board.stage = "1-1"
    board.board_advance = Label("出战", (1800, 750))
    board.halo_preview = lambda: False
    confirm = SimpleNamespace(page=Page.CONFIRM_FIGHT, find=lambda *a, **kw: Label("确认", (1000, 700)))
    battle = SimpleNamespace(page=Page.BATTLE)
    class IO:
        def __init__(self):
            self.frames = iter((confirm, battle))
            self.clicks = []
        def check(self):
            pass
        def click(self, p):
            self.clicks.append(p)
        def wait(self, predicate):
            frame = next(self.frames)
            assert predicate(frame)
            return frame
    io = IO()
    send(Op("fight", True), None, board, io)
    assert io.clicks == [(1800, 750), (1000, 700)]


def test_receipt_requires_observed_change():
    frame = Frame()
    before = read_choice(frame)
    assert receipt(Op("pick", 1), before.facts(), before) == "unknown"
    frame.page = Page.BATTLE
    after = read_choice(frame)
    assert receipt(Op("fight", True), before.facts(), after) == "verified"
    assert receipt(Op("pick", 1), before.facts(), after) == "unknown"


@pytest.mark.parametrize("index, expected", [(1, "unknown"), (2, "verified")])
def test_investment_result_is_bound_to_entire_group(index, expected):
    from dataclasses import replace

    before = read_choice(Frame())
    after = replace(before, page="BOARD", choice_kind="", choices=(), stage="1-1",
                    investment_results=("已选择投资策略：乙 + 丙",))
    assert receipt(Op("pick", index), before.facts(), after) == expected
    assert receipt(Op("pick", index), before.facts(), replace(after, investment_results=("已选择投资策略：乙",))) == "unknown"
    assert receipt(Op("pick", index), replace(before, investment_results=after.investment_results).facts(),
                   after) == "unknown"
