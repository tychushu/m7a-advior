"""用合成画面验证敌方词缀和晶矿掉落的证据边界。"""

from dataclasses import replace
import json
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
from PIL import Image
import pytest

from module.automation import cdp_input
from tasks.weekly import currency_wars as cw, currency_wars_ui as ui
from tasks.weekly.currency_advisor import adapter, affixes, edge_board, edge_input, session
from tasks.weekly.currency_advisor.edge_match import EdgeMatch
from tasks.weekly.currency_advisor.edge_perception import Frame
from tasks.weekly.currency_advisor.rewards import OrbRewards
from tasks.weekly.currency_advisor.session import Lease
from tasks.weekly.currency_advisor.snapshot import Piece
from tasks.weekly.currency_wars_strategy import Slot
from tests.test_tasks.test_advisor_runtime import Advisor, Game, journal, runtime  # noqa: F401
from utils.pause import PauseController


def test_explicit_enemy_terms_are_separate_from_traits_and_rank_count():
    image = Image.new("RGB", (1920, 1080))
    labels = (ui.Label("敌方词条", (825, 365)), ui.Label("坚韧、强袭", (980, 368)),
              ui.Label("羁绊：连击", (100, 140)), ui.Label("敌人词缀数量", (700, 987)))
    frame = Frame(image, labels)
    frame.__dict__.update(page=ui.Page.BOARD)
    assert frame.enemy_affixes == ("坚韧", "强袭") and frame.board_traits == ("连击",)
    for count in (1, 2, None):
        frame = Frame(image, labels)
        frame.__dict__.update(page=ui.Page.RANK, rank_affixes=count)
        assert frame.enemy_affixes == (() if count == 1 else ("坚韧", "强袭"))
    for text in ("词缀数量：2", "敌方词条：未知", "羁绊：坚韧", "洗掉一个敌人词缀", "敌方词条：强袭、强袭"):
        assert affixes.parse_affixes([text]) == ()


@pytest.mark.parametrize("count,names", [(0, ()), (2, ("坚韧", "强袭"))])
def test_known_terms_or_zero_rank_skip_vision_after_restart(journal, count, names):
    vision = Mock(side_effect=AssertionError())
    game = Game(stage="1-1", page="BOARD", shop=None, enemy_affixes=names)
    run = runtime(game, Advisor([]), journal, vision=vision)
    run.remember(effects={"rank": {"affix_count": count}})
    run.step()
    game.state = replace(game.state, enemy_affixes=())
    resumed = runtime(game, Advisor([]), journal, vision=vision)
    resumed.step()
    vision.assert_not_called()
    if names:
        assert resumed.session.context["effects"]["affixes"] == list(names)


def test_plane_scoped_vision_is_persisted_even_on_failure(journal):
    game = Game(stage="1-1", page="BOARD", shop=None)
    vision = Mock(side_effect=["敌方词条：坚韧、强袭", TimeoutError()])
    run = runtime(game, Advisor([]), journal, vision=vision)
    run.step()
    assert journal.load_context("match")["effects"]["affixes"] == ["坚韧", "强袭"]
    game.state = replace(game.state, stage="2-1")
    for _ in range(2):
        runtime(game, Advisor([]), journal, vision=vision).step()
    assert vision.call_count == 2
    assert all(call.args[0] == "missing_enemy_affix" for call in vision.call_args_list)
    assert journal.load_context("match")["effects"] == {"plane": "2", "checked_plane": "2"}


def test_verified_cleanse_only_removes_authorized_affix(journal):
    game = Game(page="DRAGON_CLEANSE", stage="1-2", shop=None, choices=("坚韧", "强袭"),
                choice_kind="苍龙濯世", allowed=("pick",))
    run = runtime(game, Advisor([{"pick": 2}]), journal)
    run.remember(effects={"rank": {"affix_count": 2}})
    game.dispatch = lambda *_: setattr(game, "state", replace(game.state, page="BOARD", choices=()))
    game.verify = lambda *_: "verified"
    assert run.step().status == "verified"
    effects = journal.load_context("match")["effects"]
    assert effects["affixes"] == ["坚韧"] and effects["cleansed"] == "强袭"
    assert effects["affix_count"] == 1
    assert "affixes" not in affixes.current_effects(effects, "2-1")


def reward_frame(collected, cost=5):
    pixels = np.zeros((1080, 1920, 3), dtype=np.uint8)
    x, y = ui.BENCH_POINTS[0]
    if collected:
        pixels[y-31:y+30, x-30:x+30] = np.random.default_rng(12).integers(0, 255, (61, 60, 3), dtype=np.uint8)
        pixels[y+50:y+58, x-40:x+38] = ui.CARD_COST_PALETTE[cost - 1]
    frame = Frame(Image.fromarray(pixels), ())
    frame.__dict__.update(page=ui.Page.BOARD, stage="1-2", capacity=(1, 1), gold=10, shop_open=False,
                          preparation_banner=False, board_advance=None)
    frame.reward_orbs = lambda: () if collected else ((1320, 280),)
    frame.bench_slots = lambda: (Slot("bench", 0, (x, y), collected),)
    frame.halo_preview = lambda: False
    return frame


@pytest.mark.parametrize("case", [
    "slow_events", "slow_events_timeout", "slow_park", "slow_approach", "late_approach",
    "late_frame", "late_park", "no_receipt", "match_timeout",
])
def test_edge_reward_sweep_uses_one_bounded_drag(monkeypatch, case):
    clock = SimpleNamespace(now=0.0)
    clock.monotonic = lambda: clock.now
    clock.sleep = lambda seconds: setattr(clock, "now", clock.now + max(0.001, seconds))
    for module in (cw, cdp_input, edge_input):
        monkeypatch.setattr(module, "time", clock)
    monkeypatch.setattr(session, "monotonic", clock.monotonic)
    monkeypatch.setattr(adapter, "monotonic", clock.monotonic)
    events = []
    moves = []
    slow_events = case.startswith("slow_events")

    def dispatch(command, event):
        assert command == "Input.dispatchMouseEvent"
        if event["type"] == "mouseMoved":
            moves.append((event["x"], event["y"], event["buttons"]))
        if slow_events and event["type"] == "mouseMoved":
            clock.sleep(5.01 if case == "slow_events" else 7)
        elif not events:
            # 实机移开指针约需 5 秒。命令返回前可能已经过了动作或整局时限。
            clock.sleep(25 if case == "late_park" else 5.541)
        elif case in ("slow_approach", "late_approach") and len(events) <= 2:
            # R6h 移开指针后约 10 秒才返回失败，模拟两次到起点前的慢移动。
            assert event["type"] == "mouseMoved" and not event["buttons"]
            clock.sleep(5.006 if case == "slow_approach" else 8)
        events.append(event["type"])

    device = edge_input.CdpInput(SimpleNamespace(execute_cdp_cmd=dispatch), Mock())
    monkeypatch.setattr(cw, "auto", SimpleNamespace(input_handler=device, press_key=Mock()))
    driver = EdgeMatch(Lease.acquire(PauseController(), 3 if case == "match_timeout" else 60))
    driver.reset("normal", None, Mock())
    viewport = Mock()
    driver._edge_input = adapter.EdgeInput(device, viewport=viewport)
    before, after = reward_frame(False), reward_frame(True)
    driver.frame = before

    def capture():
        clock.sleep(25 if case == "late_frame" else 0.5)
        return after if "mouseReleased" in events and case not in ("no_receipt", "slow_events_timeout") else before

    driver._capture = capture
    if slow_events:
        # observe 已经停靠过，随后 prepare_board 复读画面。仅移动事件持续阻塞。
        driver._input().park(driver.lease.check)
    if case in ("slow_park", "slow_approach", "slow_events"):
        assert not driver.prepare_board(False)
        assert driver.frame is after
        if slow_events:
            assert moves[:4] == [(12, 12, 0), (1275, 280, 0), (1320, 280, 1), (1408, 280, 1)]
            assert viewport.call_count == 2
            assert driver._input().slow_parked()
            clock.sleep(11)
            assert not driver._input().slow_parked()
    elif case in ("no_receipt", "slow_events_timeout"):
        with pytest.raises(cw.CurrencyWarsReceiptTimeout):
            driver.prepare_board(False)
    else:
        error = session.AdvisorError if case == "match_timeout" else cw.CurrencyWarsActionUnready
        with pytest.raises(error):
            driver.prepare_board(False)
        if case == "late_frame":
            viewport.assert_not_called()
        if case == "late_approach":
            assert events == ["mouseMoved"] * 3
        else:
            assert events == ([] if case == "late_frame" else ["mouseMoved"])
        return
    assert events.count("mousePressed") == events.count("mouseReleased") == 1
    if case != "slow_events_timeout":
        assert (1320, 280, 1) in moves


@pytest.mark.parametrize("cost", [4, 5])
def test_gather_to_confirmed_role_prompt_and_resume(journal, cost):
    before, after = reward_frame(False), reward_frame(True, cost)
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    driver.reset("normal", None, Mock())
    driver.frame = before
    driver._box_button = Mock(return_value=None)
    driver._gather = Mock(return_value=after)
    assert not driver.prepare_board(False)
    token = edge_board.signature(after.slot_mark(ui.BENCH_POINTS[0]))
    piece = Piece("B1", "千冶·刃", 1, 0, cost=cost, portrait=token)
    game = Game(page="SHOP", pieces=(piece,), occupied=(("bench", 1, 1, 0),))
    advisor = Advisor([], [])
    run = runtime(game, advisor, journal, confirm_rewards=driver.rewards.confirm)
    run.remember(summary={"high": {}, "stage": "1-2"})
    run.step()
    prompt = advisor.requests[0]["prompt"]
    assert token not in prompt
    assert json.loads(prompt.splitlines()[-1])["context"]["orb_drops"] == [["1-2", [["千冶·刃", cost]]]]
    game.state = replace(game.state, gold=11)
    run.step()
    saved = runtime(game, Advisor([]), journal).session.context
    assert len(saved["orb_drops"]) == 1 and "drops" not in saved


@pytest.mark.parametrize("fault", ["no_orb", "wrong_stage", "cheap", "wrong_face", "no_detail", "wrong_cost", "moved"])
def test_uncorroborated_card_is_never_an_orb_drop(fault):
    before, after = reward_frame(False), reward_frame(True, 3 if fault == "cheap" else 5)
    if fault == "no_orb":
        before.reward_orbs = lambda: ()
    token = edge_board.signature(after.slot_mark(ui.BENCH_POINTS[0]))
    piece = Piece("B2" if fault == "moved" else "B1", "甲", 1, 0, cost=4 if fault == "wrong_cost" else 5,
                  portrait="0" * 64 if fault == "wrong_face" else token)
    game = Game(stage="2-2" if fault == "wrong_stage" else "1-2",
                page="BOARD", pieces=() if fault == "no_detail" else (piece,))
    rewards = OrbRewards()
    rewards.observe(before, after)
    assert rewards.confirm(game.state) == []
    assert not rewards.candidates
