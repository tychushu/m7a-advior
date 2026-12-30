"""补给领取后被黑市遮挡。用独立账本模拟实时转场和恢复，不重选。"""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.weekly import currency_wars_ui as ui
from tasks.weekly.currency_advisor import adapter, edge_choices
from tasks.weekly.currency_advisor.executor import Wait, _observe
from tasks.weekly.currency_advisor.ledger import Ledger
from tasks.weekly.currency_advisor.observation import PartialObservation
from tasks.weekly.currency_advisor.protocol import Op
from tasks.weekly.currency_advisor.supply_receipt import expected_reward
from tests.test_tasks.test_advisor_runtime import board, Advisor, runtime


@pytest.fixture
def supply(tmp_path):
    with Ledger(tmp_path / "state", "test") as db:
        db.save_run(dict(match="match", phase="playing", stage="3-3", last_node="3-2"))
        old = board(stage="3-2", page="BOARD", level=9, shop=None, bag_space=10,
                    inventory=("量产型装甲", "未知成品"), occupied=(("front", 1, 2, 3), ("bench", 1, 2, 0)))
        tx = db.plan("match", "3-2", 1, {"fight": True}, old.facts())
        db.transition(tx, "attempted")
        db.transition(tx, "verified", after={"page": "BATTLE"})
        before = board(stage="3-3", hp=52, page="CHOICE", choice_kind="补给阶段", allowed=("pick",),
                       choices=("甲 / 盾", "乙 / 刀", "丙 / 枪", "翡翠 / 星航履", "丁 / 铠甲"),
                       choice_counts=(("selected", 0), ("required", 1)), shop=None).facts()
        op = Op("pick", 4)
        tx = db.plan("match", "3-3", 2, op.wire(), before)
        db.transition(tx, "attempted")
        market = board(page="BLACK_MARKET", stage=None, shop=None, allowed=())
        current = replace(old, stage="3-4", hp=52, bag_space=9, inventory=("量产型装甲", "星航履", "未知成品"),
                          occupied=old.occupied + (("bench", 3, 1, 0),))
        yield db, tx, before, op, market, current


@pytest.mark.parametrize("case", ["live", "restart", "already_closed", "stuck", "wrong_item", "no_unit",
                                  "frozen", "wrong_stage", "wrong_hp", "different_gold", "no_baseline"])
def test_supply_requires_two_distinct_consistent_boards(supply, case):
    db, tx, before, op, market, current = supply
    if case == "no_baseline":
        db.save_run(dict(match="match", phase="playing", stage="3-3", last_node="2-7"))
    if case == "live":
        reward = expected_reward(db, "match", tx, before, op)
    else:
        db.transition(tx, "unknown", after=market.facts())
    other = replace(current, **{
        "wrong_item": dict(inventory=("量产型装甲", "刀", "未知成品")),
        "no_unit": dict(occupied=current.occupied[:-1]),
        "wrong_stage": dict(stage="3-5"), "wrong_hp": dict(hp=51), "different_gold": dict(gold=42),
    }.get(case, {}))
    states = [market, current, other]
    if case == "already_closed":
        states[0] = current
    if case == "stuck":
        states = [market] * 3
    game = adapter.EdgeBackend(None, lambda: None)
    game.dismiss_supply_market = Mock(return_value=True)
    game.dispatch = Mock(side_effect=AssertionError("禁止重放"))
    game.read_receipt = Mock(side_effect=[PartialObservation(s, frame_digest="x" if case == "frozen" else str(i))
                                         for i, s in enumerate(states)])
    wait = Wait(0, 0, 3)
    if case == "live":
        outcome, _ = _observe(game, op, before, lambda: None, wait, supply=reward)
    else:
        outcome = runtime(game, Advisor(), db, wait=wait).recover()
        assert bool(db.pending()) == (case not in ("restart", "already_closed"))
    assert outcome == ("verified" if case in ("live", "restart", "already_closed") else "unknown")
    assert game.dismiss_supply_market.call_count == int(case not in ("already_closed", "no_baseline"))
    game.dispatch.assert_not_called()


@pytest.mark.parametrize("fault", ["ok", "occupied_point", "no_reward", "no_new_slot", "changed_page"])
def test_market_close_checks_both_frames(supply, monkeypatch, fault):
    db, tx, before, op, market, current = supply
    reward = expected_reward(db, "match", tx, before, op)
    def make(second):
        slots = [SimpleNamespace(index=0, occupied=True, blocked=False)]
        if not second or fault != "no_new_slot":
            slots.append(SimpleNamespace(index=2, occupied=True, blocked=False))
        return SimpleNamespace(page=ui.Page.BOARD if second and fault=="changed_page" else ui.Page.BLACK_MARKET,
                               stage=None, image=SimpleNamespace(size=(1920,1080)), second=second,
                               bench_slots=lambda: slots, card_stars=lambda s: 2 if s.index==0 else 1)
    frames = iter([make(False), make(True)])
    monkeypatch.setattr(adapter.detail, "_blank", lambda f, p: not (f.second and fault=="occupied_point"))
    monkeypatch.setattr(adapter.edge_items, "inventory", lambda f: [] if f.second and fault=="no_reward"
                        else list(enumerate(current.inventory)))
    device = Mock()
    game = adapter.EdgeBackend(device, frames.__next__)
    assert game.dismiss_supply_market(reward, lambda: None) == (fault == "ok")
    assert device.click.call_count == int(fault == "ok")
    device.drag.assert_not_called()
