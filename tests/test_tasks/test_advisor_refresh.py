"""live-08 离线回归。禁用游戏输入和网络，使用独立测试账本。"""
from dataclasses import replace
import json
from types import SimpleNamespace

import pytest

from tasks.weekly.currency_advisor import AdvisorError, adapter, transport
from tasks.weekly.currency_advisor.backend import move_receipt
from tasks.weekly.currency_advisor.executor import _recovered_transfer, Wait
from tasks.weekly.currency_advisor.ledger import Ledger
from tasks.weekly.currency_advisor.snapshot import Piece
from tasks.weekly import currency_wars_ui as ui
from tests.test_tasks.test_advisor_edge import Screen, setup_combined_shop
from tests.test_tasks.test_advisor_runtime import Advisor, Game, board, runtime


@pytest.fixture
def db(tmp_path):
    with Ledger(tmp_path / "state", "test") as journal:
        yield journal


def shop_run(db, monkeypatch, *plans):
    monkeypatch.setattr("tasks.weekly.currency_advisor.detail.sleep", lambda _: None)
    monkeypatch.setattr(adapter, "sleep", lambda _: None)
    screen = Screen()
    _, toggle = setup_combined_shop(screen, monkeypatch)
    point = (1650, 615)
    screen.refresh_button = ui.Label("刷新", point)
    click = screen.click
    def refresh(p, check):
        if p == point:
            assert screen.shop_open
            screen.events.append(p)
            screen.gold -= 2
            screen.offers[0].name = "目标" if screen.gold == 4 else f"牌{screen.gold}"
        else:
            click(p, check)
    screen.click = refresh
    advisor = Advisor(*plans)
    game = adapter.EdgeBackend(screen, lambda: screen, combined=True)
    run = runtime(game, advisor, db)
    return screen, advisor, lambda: run.step(expected_view=("SHOP", screen.stage)), toggle, point


def test_target_batch_one_request_no_extra_board_scan(db, monkeypatch):
    screen, advisor, step, toggle, point = shop_run(db, monkeypatch, [{"rf": [5, "目标"]}])
    result = step()
    assert result.reason == "refresh_target_visible"
    assert screen.events.count(point) == 3 and screen.events.count(toggle) == 2
    assert len(advisor.requests) == 1 and screen.gold == 4
    assert [r.status for r in db.history("match", screen.stage)] == ["verified"] * 3


def test_fast_refresh_then_empty_returns_to_board(db, monkeypatch):
    screen, advisor, step, toggle, point = shop_run(db, monkeypatch, [{"rf": [1, "目标"]}], [], [])
    assert step().status == "replan"
    screen.events.clear()
    assert step().status == "replan" and not screen.events
    prompt = advisor.requests[1]["prompt"]
    delta = json.loads(prompt.splitlines()[-1])
    assert delta["delta"] and "pieces" not in delta and "商店快查" in prompt
    assert set(delta["allowed"]) <= {"b", "rf"}
    assert step().status == "skipped" and toggle in screen.events


def test_repeat_review_never_expands_budget_itself(db, monkeypatch):
    screen, advisor, step, toggle, point = shop_run(db, monkeypatch, [{"rf": [1]}], [{"rf": [1]}],
                                                    [{"rf": [1]}], [{"rf": [1]}])
    step()
    step()
    assert len(advisor.requests) == 3 and "尚未执行" in advisor.requests[-1]["prompt"]
    assert screen.events.count(point) == 2 and screen.events.count(toggle) == 2
    step()
    assert len(advisor.requests) == 4 and screen.events.count(point) == 3


def test_shop_price_change_forces_full_board(db, monkeypatch):
    screen, advisor, step, toggle, point = shop_run(db, monkeypatch, [{"rf": [1, "目标"]}], [])
    step()
    screen.events.clear()
    screen.shop_refresh_price = 3
    step()
    assert toggle in screen.events and point not in screen.events


def test_fast_buy_revalidates_board_before_sending(db, monkeypatch):
    screen, advisor, step, toggle, point = shop_run(db, monkeypatch, [{"rf": [1, "目标"]}], [{"b": 2}])
    del screen.units["B1"]
    step()
    screen.events.clear()
    assert step().status == "verified"
    assert screen.events.count(toggle) == 2 and screen.events[-1] == (800, 310)
    assert db.history("match", screen.stage)[-1].before["page"] == "SHOP"


@pytest.mark.parametrize("field,value", [("model_guard", None), ("model", None), ("model", "helium")])
def test_unverified_model_never_passes_socket(monkeypatch, field, value):
    monkeypatch.setattr(transport, "exchange", lambda *a, **k: {"ok": True, field: value})
    kind = "advisor_health" if field=="model_guard" else "advise"
    with pytest.raises(AdvisorError):
        transport.SocketAdvisor("stub").exchange({"kind": kind}, deadline=10, check=lambda: None)


def transfer():
    unit = Piece("R5", "甲", 2, None, "R", equipment=("未知成品",), cost=3, portrait="ab"*32)
    bench = Piece("B3", "乙", 1, 0, "R", cost=3, portrait="cd"*32)
    initial = board(page="BOARD", stage="3-5", shop=None, capacity=(1, 1), bag_space=9,
                    pieces=(unit, bench), empty=("B8",), allowed=("mv",),
                    occupied=(("back",5,2,None),("bench",3,1,0)))
    current = replace(initial, capacity=(0,1), empty=("R5",),
                      occupied=(("bench",3,1,0),("bench",8,2,1)),
                      pieces=(bench, replace(unit, slot="B8", gear=1, equipment=())))
    swap = dict(match="match", stage="3-5", turn=8, before=initial.facts(), incoming="B3", outgoing="R5", spare="B8")
    record = SimpleNamespace(turn=8, stage="3-5", before=initial.facts(), after=replace(current, pieces=(bench,)).facts(),
                             action={"mv":["R5","B8"]})
    return initial, current, swap, record


@pytest.mark.parametrize("change", ["portrait","gold","gear","missing","other_slot","unknown","stage"])
def test_transfer_fails_closed(change):
    initial, current, swap, record = transfer()
    assert _recovered_transfer(record,swap,current)
    bench, card=current.pieces
    damaged={"portrait":dict(pieces=(bench,replace(card,portrait="00"*32))),
             "gold":dict(gold=1),"gear":dict(pieces=(bench,replace(card,gear=2))),
             "missing":dict(pieces=(card,)),"other_slot":dict(empty=("R4",)),
             "unknown":dict(bag_space=None),"stage":dict(stage="3-6")}
    assert not _recovered_transfer(record,swap,replace(current,**damaged[change]))


def test_recover_move_read_only_then_resume_rolls_back_once(db):
    initial, current, swap, record=transfer()
    db.begin_swap(swap)
    tx=db.plan("match","3-5",8,record.action,record.before)
    db.transition(tx,"attempted")
    db.transition(tx,"unknown",after=record.after)
    game=Game()
    game.state=current
    game.verify=move_receipt
    def send(op,before,check):
        game.inputs.append(op.wire())
        game.state=replace(initial,pieces=(replace(initial.pieces[0],gear=1,equipment=()),initial.pieces[1]),
                           occupied=(("back",5,2,1),("bench",3,1,0)))
    game.dispatch=send
    rt=runtime(game,Advisor(),db,wait=Wait(0,0,3))
    assert rt.recover()=="unknown" and not game.inputs and not db.pending() and db.interrupted_swap()
    assert rt.recover(rollback_swap=True)=="rolled_back"
    assert game.inputs==[{"mv":["B8","R5"]}] and not db.interrupted_swap()


@pytest.mark.parametrize("enabled,marker,accepted", [
    (False, "neon_medium_submit_only", False),
    (True, "neon_medium_submit_only", True),
    (True, "helium", False),
    (True, "neon_low", False),
    (True, None, False),
])
def test_submit_only_requires_explicit_opt_in(monkeypatch, enabled, marker, accepted):
    monkeypatch.setenv("M7A_ADVISOR_ALLOW_SUBMIT_ONLY", "1" if enabled else "0")
    monkeypatch.setattr(transport, "exchange", lambda *a, **k: {"ok": True, "model": marker})
    def ask():
        return transport.SocketAdvisor("stub").exchange({"kind": "advise"}, deadline=10, check=lambda: None)
    if accepted:
        assert ask()["model"] == marker
    else:
        with pytest.raises(AdvisorError):
            ask()


def test_turn980_invalid_craft_reasks_without_replaying_any_prefix(db):
    game = Game()
    def malformed(req):
        assert not game.inputs
        return {"ok": True, "format_issue": "craft_target:0", "model": "neon_medium"}
    advisor = Advisor(malformed, [{"b": 1}])
    assert runtime(game, advisor, db).step().status == "verified"
    first, retry = advisor.requests
    assert first["req_id"] != retry["req_id"] and retry["turn"] > first["turn"]
    assert retry["session_epoch"] == first["session_epoch"]
    assert retry["timeout_sec"] <= first["timeout_sec"]
    assert "ops[0]" in retry["prompt"] and "目标格位" in retry["prompt"]
    assert game.inputs == [{"b": 1}]
    assert [r.turn for r in db.history("match", game.state.stage)] == [retry["turn"]]


@pytest.mark.parametrize("issue", ["json", "s:1", "unavailable:0", "terminal:2", "duplicate:1"])
def test_protocol_retry_bounded_and_atomic(db, issue):
    game = Game()
    def malformed(req):
        return {"ok": True, "format_issue": issue, "model": "neon_medium"}
    advisor = Advisor(malformed, malformed)
    from tasks.weekly.currency_advisor import InvalidPlan
    with pytest.raises(InvalidPlan):
        runtime(game, advisor, db).step()
    assert len(advisor.requests) == 2
    assert not game.inputs and not db.history("match", game.state.stage)


@pytest.mark.parametrize("issue", ["craft_target:32", "inject:1", "raw text", 42])
def test_untrusted_diagnostics_never_enter_prompt(db, issue):
    game = Game()
    advisor = Advisor(lambda req: {"ok": True, "format_issue": issue, "model": "neon_medium"})
    with pytest.raises(AdvisorError):
        runtime(game, advisor, db).step()
    assert len(advisor.requests) == 1 and not game.inputs


@pytest.mark.parametrize("case", ["stable", "frozen", "changed", "free", "price", "missing",
                                  "bench", "stage", "reward", "before_mismatch", "wrong_run"])
def test_paid_refresh_recovery_requires_independent_unchanged_frames(db, case):
    from tasks.weekly.currency_advisor.observation import PartialObservation, ShopSlotState
    from tasks.weekly.currency_advisor.snapshot import Card
    cards = tuple(Card(i, str(i), 2, 1) for i in range(1, 6))
    game = Game(page="SHOP", gold=27, shop=cards, stage="3-4", free_refreshes=0,
                empty=tuple(f"B{i}" for i in range(2, 10)), pieces=())
    if case == "free":
        game.state = replace(game.state, refresh_cost=0, free_refreshes=1)
    db.save_run(dict(match="other" if case == "wrong_run" else "match", phase="playing", stage="3-4"))
    before = game.state.facts()
    tx = db.plan("match", "3-4", 1, {"rf": [10, "甲"]}, before)
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", after=before if case != "before_mismatch" else dict(before, gold=28))
    slots = tuple(ShopSlotState(c.column, "card", c) for c in cards)
    def read(op, old):
        i = next(ids)
        state = replace(game.state, **{"price": dict(refresh_cost=3), "stage": dict(stage="3-5"),
                        "changed": dict(gold=28)}.get(case, {}))
        return PartialObservation(state, frame_digest="x" if case=="frozen" else str(i),
                                  reward_bench=() if case=="bench" else ("B1",),
                                  reward_notice="secondhand_market" if case=="reward" else "",
                                  shop_slots=slots[:-1] if case=="missing" else slots)
    from itertools import count
    ids = count()
    game.read_receipt = read
    status = runtime(game, Advisor(), db, wait=Wait(0, 0, 5)).recover()
    assert status == ("no_effect" if case == "stable" else "unknown")
    assert bool(db.pending()) == (case != "stable")
    assert not game.inputs
