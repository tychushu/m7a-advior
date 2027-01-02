"""使用可替换的观察、顾问与派发实现，覆盖 V4 底层契约。"""

from dataclasses import replace
import json
from unittest.mock import Mock

import pytest

from tasks.weekly.currency_advisor import AdvisorError, InvalidPlan, StalePlan, UnstableFrame
from tasks.weekly.currency_advisor.backend import Binding, BoundBackend, economic_receipt, move_receipt
from tasks.weekly.currency_advisor.controller import Runtime, analyze
from tasks.weekly.currency_advisor.executor import NotSent, Wait
from tasks.weekly.currency_advisor.ledger import Ledger, inspect
from tasks.weekly.currency_advisor.planner import History, validate
from tasks.weekly.currency_advisor.protocol import Op, parse_decision
from tasks.weekly.currency_advisor.provider import LocalAdvisor
from tasks.weekly.currency_advisor.snapshot import Card, Piece, Snapshot
from tasks.weekly.currency_advisor.telemetry import Stats
from tasks.weekly.currency_advisor.transport import SocketAdvisor
from utils.pause import PauseController


NOW = Wait(0, 0, 3)


def board(**changes):
    return replace(Snapshot("1-2", 10, 65, 3, (0, 4), (1, 1), None,
                            (Card(1, "甲", 1, 1), Card(3, "乙", 3, 1)), 2,
                            pieces=(Piece("F1", "丙", 1, 0, "F"), Piece("B1", "丁", 1, 0, "F", 2)),
                            empty=("B2", "B3"), shop_version="a", xp_cost=2,
                            allowed=("s", "b", "xp", "mv", "swap", "rf", "eq", "craft", "use",
                                     "fight", "skip", "pick", "reroll")), **changes)


class Advisor:
    def __init__(self, *plans):
        self.answers = iter(plans)
        self.requests = []

    def exchange(self, message, *, deadline, check):
        check()
        if message["kind"] == "advisor_health":
            return {"ok": True, "pending": False, "ready": True}
        if message["kind"] == "cancel":
            return {"ok": True, "status": "cancelled"}
        self.requests.append(message)
        plan = next(self.answers)
        if callable(plan):
            return plan(message)
        return {"ok": True, "decision": {"t": message["turn"], "ms": 10, "rg": 0, "ops": plan}}


class Game:
    def __init__(self, **kw):
        self.state = board(**kw)
        self.inputs = []
        self.fail = {}

    def read(self):
        return self.state

    def dispatch(self, op, before, check):
        check()
        fault = self.fail.get(len(self.inputs))
        if fault == "not_sent":
            self.fail.clear()
            raise NotSent("未发送")
        self.inputs.append(op.wire())
        if fault in ("stop", "stale"):
            return
        if op.code == "b":
            c = next(c for c in before.shop if c.column == op.arg)
            self.state = replace(before, shop=tuple(x for x in before.shop if x != c),
                                 sold_out=before.sold_out + (op.arg,), gold=before.gold - c.cost,
                                 empty=before.empty[1:])
        elif op.code == "xp":
            self.state = replace(before, level=before.level + 1, gold=before.gold - 2)
        elif op.code == "rf":
            self.state = replace(before, shop=(Card(3, "目标", 2, 1),),
                                 shop_version="next", gold=before.gold - 2)
        elif op.code == "mv":
            src, dst = op.arg
            self.state = replace(before, pieces=tuple(replace(u, slot=dst) if u.slot == src else u
                                                       for u in before.pieces),
                                 empty=tuple(src if p == dst else p for p in before.empty),
                                 capacity=(before.capacity[0] + (src[0] == "B") - (dst[0] == "B"), 1))
        else:
            raise AssertionError(op)
        if fault == "crash":
            raise RuntimeError("模拟派发后崩溃")

    def verify(self, op, before, after):
        if self.fail.get(len(self.inputs)-1) == "stop":
            return "no_effect"
        return (move_receipt if op.code == "mv" else economic_receipt)(op, before, after)


@pytest.fixture
def journal(tmp_path):
    with Ledger(tmp_path / "state", "instance") as db:
        yield db


def runtime(game, advisor, db, wait=NOW, **kw):
    return Runtime(game, advisor, PauseController(), db, "match", wait=wait, **kw)


@pytest.mark.parametrize(("scene", "remaining", "delay", "budget", "accepted"), [
    (None, 165, 72, 150, True),  # prep_plan / choice_pick 长回复预算 150 秒
    (None, 165, 160, 150, False),
    (None, 49, 50, 49, False),
    ("shop_decision", 165, 46, 45, False),
])
def test_socket_decision_deadline(journal, monkeypatch, scene, remaining, delay, budget, accepted):
    clock = [0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])
    game = Game()
    events, messages = [], []

    def exchange(message, *, deadline, check):
        if message["kind"] == "advisor_health":
            return {"ok": True, "pending": False, "ready": True}
        messages.append(message)
        if message["kind"] == "cancel":
            return {"ok": True}
        assert deadline == budget
        clock[0] += delay
        return {"ok": True, "decision": dict(t=message["turn"], ms=3, rg=0, ops=[{"b": 3}])}

    advisor = SocketAdvisor("")
    monkeypatch.setattr(advisor, "exchange", exchange)
    run = runtime(game, advisor, journal, emit=Stats(events.append))
    if accepted:
        assert run.step(scene=scene, timeout=remaining).status == "verified"
        assert game.inputs == [{"b": 3}]
        assert len(messages) == 1
    else:
        with pytest.raises(AdvisorError, match="超时"):
            run.step(scene=scene, timeout=remaining)
        assert not game.inputs and not journal.pending()
        assert [m["kind"] for m in messages] == ["advise", "cancel"]
        assert messages[1]["req_id"] == messages[0]["req_id"]
    assert messages[0]["scene"] == (scene or "prep_plan")
    assert messages[0]["timeout_sec"] == budget and messages[0]["rotate_session"] is False
    assert [e["timeout_ms"] for e in map(json.loads, events) if e["event"] == "request"] == [budget * 1000]


def test_socket_choice_pick_uses_150s_deadline(journal, monkeypatch):
    clock = [0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])
    game = Game(page="GARDEN", shop=None, choices=("甲", "乙"), choice_kind="奇兽花园", allowed=("pick",))
    events, messages = [], []

    def exchange(message, *, deadline, check):
        if message["kind"] == "advisor_health":
            return {"ok": True, "pending": False, "ready": True}
        messages.append(message)
        assert deadline == 150
        clock[0] += 72
        return {"ok": True, "decision": dict(t=message["turn"], ms=0, rg=0, ops=[{"pick": 1}])}

    game.dispatch = lambda op, before, check: setattr(game, "state", replace(before, page="BOARD", choices=()))
    game.verify = lambda op, before, after: "verified" if after.page == "BOARD" else "unknown"
    advisor = SocketAdvisor("")
    monkeypatch.setattr(advisor, "exchange", exchange)
    run = runtime(game, advisor, journal, emit=Stats(events.append))
    assert run.step(timeout=165).status == "verified"
    assert messages[0]["scene"] == "choice_pick" and messages[0]["timeout_sec"] == 150
    assert [e["timeout_ms"] for e in map(json.loads, events) if e["event"] == "request"] == [150000]


def test_socket_prep_correction_shares_deadline(journal, monkeypatch):
    clock = [0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])

    def invalid(message):
        clock[0] += 48
        return {"ok": True, "decision": dict(t=message["turn"], ms=1, rg=0, ops=[{"b": 3}])}

    fake = Advisor(invalid, [{"b": 3}])
    advisor = SocketAdvisor("")
    monkeypatch.setattr(advisor, "exchange", fake.exchange)
    assert runtime(Game(), advisor, journal).step().status == "verified"
    assert [m["timeout_sec"] for m in fake.requests] == [150, 102]


def test_readonly_snapshot_requires_neither_browser_nor_journal():
    game = Game()
    advisor = LocalAdvisor(lambda q: {"t": q.turn, "ms": 3, "rg": 0, "ops": [{"b": 3}]})
    assert analyze(game.read, PauseController(), advisor=advisor).columns == (3,)
    changed = iter([game.state, replace(game.state, gold=0)])
    with pytest.raises(StalePlan):
        analyze(changed.__next__, PauseController(), advisor=advisor)
    assert not game.inputs


def test_local_strategy_shares_validation_and_cannot_edit_history(journal):
    game = Game()
    turns = []

    def choose(query):
        assert query.scene == "prep_plan" and query.snapshot == game.state
        assert not hasattr(query, "game") and not hasattr(query, "journal")
        assert query.context["results"] == ["胜"]
        query.context["results"].clear()
        turns.append(query.turn)
        if query.receipts:
            query.receipts[-1][1].clear()
            ops = []
        elif query.correction:
            assert query.correction.startswith("ms/rg")
            ops = [{"b": 3}]
        else:
            return {"t": query.turn, "ms": 1, "rg": 0, "ops": [{"b": 3}]}
        return {"t": query.turn, "ms": 3, "rg": 0, "ops": ops}

    run = runtime(game, LocalAdvisor(choose), journal)
    run.remember(result="胜")
    assert run.step().status == "verified"
    assert run.step().status == "skipped"
    assert len(turns) == 3 and turns[0] < turns[1] < turns[2]
    assert game.inputs == [{"b": 3}]
    assert run.session.receipts[-1][1] == {"b": 3}
    assert run.session.context["results"] == ["胜"]


def test_local_strategy_loses_control_before_return(journal):
    game = Game(hp=30, choices=("资源（新图鉴）",))

    def choose(query):
        assert query.scene == "choice_pick" and query.snapshot.choices == ("资源",)
        run.invalidate()
        return {"t": query.turn, "ms": 0, "rg": 0, "ops": [{"pick": 1}]}

    run = runtime(game, LocalAdvisor(choose), journal)
    with pytest.raises(StalePlan):
        run.step()
    assert not game.inputs and not journal.pending()


def test_order_and_incremental_session(journal):
    game = Game()
    advisor = Advisor([{"rf": [4, "目标"]}, {"xp": 5}, {"b": 3}], [], [])
    run = runtime(game, advisor, journal)
    result = run.step()
    assert game.inputs == [{"b": 3}, {"xp": 5}, {"xp": 5}, {"rf": [4, "目标"]}]
    assert result.status == "replan" and result.spent == 9
    assert all(r.status == "verified" for r in journal.history("match", "1-2"))
    assert run.step().status == "skipped"
    assert run.step().status == "unchanged"
    message = advisor.requests[-1]
    assert not message["rotate_session"]
    delta = json.loads(message["prompt"].split("\n")[-1])
    assert delta["delta"] and "shop" in delta and "hp" not in delta
    run.remember(summary="进度", result="胜")
    game.state = replace(game.state, stage="2-1")
    run.step()
    assert not advisor.requests[-1]["rotate_session"]
    assert "delta" not in json.loads(advisor.requests[-1]["prompt"].split("\n")[-1])
    assert "进度" in advisor.requests[-1]["prompt"]


def test_bad_plan_has_only_one_field_correction(journal):
    advisor = Advisor([{"b": 2}], [{"b": 2}])
    game = Game()
    with pytest.raises(InvalidPlan):
        runtime(game, advisor, journal).step()
    first, last = advisor.requests
    assert "shop_version" not in last["prompt"] and last["turn"] > first["turn"]
    assert not first["rotate_session"] and not last["rotate_session"]
    assert not game.inputs and not journal.pending()


@pytest.mark.parametrize("unstable_at", [2, 3])
def test_transient_read_before_dispatch_keeps_the_plan(journal, unstable_at):
    game, advisor = Game(), Advisor([{"b": 1}, {"b": 3}])
    calls = 0

    def read():
        nonlocal calls
        calls += 1
        if calls == unstable_at:
            raise UnstableFrame("短暂动画")
        return game.state

    game.read = read
    assert runtime(game, advisor, journal).step().status == "verified"
    assert len(advisor.requests) == 1 and game.inputs == [{"b": 1}, {"b": 3}]
    assert not journal.pending()


@pytest.mark.parametrize("unstable_again", [True, False])
def test_pre_dispatch_reread_is_bounded_and_must_match(journal, unstable_again):
    game, advisor = Game(), Advisor([{"b": 1}])
    retry = UnstableFrame() if unstable_again else replace(game.state, gold=9)
    game.read = Mock(side_effect=[game.state, game.state, UnstableFrame(), retry])
    with pytest.raises(UnstableFrame if unstable_again else StalePlan):
        runtime(game, advisor, journal).step()
    assert game.read.call_count == 4 and not game.inputs and not journal.pending()
    assert journal.history("match", game.state.stage)[0].status == "rejected"


def test_compact_observations_clear_removed_facts_and_restart_in_place(journal):
    game = Game(page="SHOP", inventory=("小刀",), occupied=(("front", 1, 1, 0), ("bench", 1, 1, 0)),
                refresh_cost=0, free_refreshes=1, shop_version="本地交易版本")
    advisor = Advisor([], [], [], [])
    run = runtime(game, advisor, journal)
    run.remember(memo="保留目标")
    run.step()
    game.state = replace(game.state, inventory=(), shop=(), gold=0, free_refreshes=0)
    run.step()
    run.invalidate()
    run.step()
    runtime(game, advisor, journal).step()
    first, delta, takeover, restart = [json.loads(m["prompt"].splitlines()[-1]) for m in advisor.requests]
    assert first["refresh_cost"] == 0 and first["context"] == {"memo": "保留目标"}
    assert not {"shop_version", "choices", "combat", "occupied", "bench_marks"} & first.keys()
    assert delta == dict(delta=True, allowed=list(game.state.allowed), shop=[], gold=0,
                         free_refreshes=0, inventory=None)
    assert "delta" not in takeover and takeover == restart and restart["context"]["memo"] == "保留目标"
    assert not any(m["rotate_session"] for m in advisor.requests)
    assert len(set(m["session_epoch"] for m in advisor.requests)) == 3
    assert journal.load_context("match")["summary"]["gold"] == 0


def test_delta_only_sends_latest_receipts_and_changed_quotes(journal):
    game, advisor = Game(), Advisor([{"b": 1}], [{"xp": 4}], [])
    run = runtime(game, advisor, journal)
    for _ in range(3):
        run.step()
    _, purchase, upgrade = [json.loads(m["prompt"].splitlines()[-1]) for m in advisor.requests]
    assert [card["column"] for card in purchase["shop"]] == [3]
    assert [row[1] for row in purchase["receipts"]] == [{"b": 1}]
    assert "shop" not in upgrade and [row[1] for row in upgrade["receipts"]] == [{"xp": 4}]


def test_budget_and_dependency_stop(journal):
    game = Game(gold=5)
    advisor = Advisor([{"xp": 6}, {"rf": [2]}])
    assert runtime(game, advisor, journal).step().status == "budget"
    assert game.inputs == [{"xp": 6}, {"xp": 6}]


def test_unknown_blocks_and_never_replays(journal):
    game = Game()
    game.fail[0] = "stale"
    run = runtime(game, Advisor([{"b": 1}, {"b": 3}]), journal)
    with pytest.raises(AdvisorError, match="回执不明"):
        run.step()
    with pytest.raises(AdvisorError, match="未决"):
        run.step()
    assert run.recover() == "unknown"
    assert journal.pending().status == "unknown"
    assert len(game.inputs) == 1


def test_restart_recovers_sent_order_without_resending(tmp_path):
    path = tmp_path / "state"
    game = Game()
    game.fail[0] = "crash"
    with Ledger(path, "account") as db:
        run = runtime(game, Advisor([{"b": 3}]), db)
        for result in "胜败胜败":
            run.remember(result=result)
        with pytest.raises(RuntimeError):
            run.step()
    with Ledger(path, "account") as db:
        run = runtime(game, Advisor([]), db)
        assert run.session.context["results"] == list("败胜败")
        assert run.recover() == "verified"
        assert not db.pending()
        assert History.read(db.history("match", "1-2")).bought == {"乙"}
    assert len(game.inputs) == 1 and inspect(path, "account")[0].status == "verified"


@pytest.mark.parametrize("fault,expected", [(None, "verified"), ("not_sent", "rolled_back"),
                                           ("stop", "rolled_back"), ("stale", "unknown")])
def test_swap_and_compensation(journal, fault, expected):
    game = Game()
    game.fail[1] = fault
    run = runtime(game, Advisor([{"swap": ["B1", "F1"]}]), journal)
    if expected == "unknown":
        with pytest.raises(AdvisorError, match="回执不明"):
            run.step()
        assert len(game.inputs) == 2 and journal.interrupted_swap()
    else:
        assert run.step().status == expected
        assert not journal.interrupted_swap()
        assert next(u.name for u in game.state.pieces if u.slot == "F1") == (
            "丁" if expected == "verified" else "丙")


def test_interrupted_swap_between_steps_is_not_clear(journal):
    game = Game()
    initial = game.state
    journal.begin_swap(dict(match="match", turn=1, before=initial.facts(), stage="1-2",
                            incoming="B1", outgoing="F1", spare="B2"))
    game.dispatch(Op("mv", ("F1", "B2")), initial, lambda: None)
    run = runtime(game, Advisor([]), journal)
    assert run.recover() == "unknown"
    with pytest.raises(AdvisorError, match="未决"):
        run.step()
    game.state = initial
    assert run.recover() == "no_effect" and not journal.interrupted_swap()
    assert len(game.inputs) == 1


@pytest.mark.parametrize("fault", [None, "missing", "different", "unoccupied", "gear", "other_card", "extra",
                                   "inventory", "balance", "not_recovery", "already_sent"])
def test_swap_rollback_requires_full_live_board_when_recovery_missed_incoming(journal, fault):
    incoming = Piece("B1", "海瑟音", 1, 0, "FR", 2, cost=2, portrait="ab" * 32)
    outgoing = Piece("R2", "白露", 1, 0, "R", portrait="cd" * 32)
    game = Game(page="BOARD", shop=None, pieces=(outgoing, incoming), empty=("B8",),
                occupied=(("back", 2, 1, 0), ("bench", 1, 1, 0)))
    original = game.state.facts()
    journal.begin_swap(dict(match="match", stage="1-2", turn=13, before=original,
                            incoming="B1", outgoing="R2", spare="B8"))
    tx = journal.plan("match", "1-2", 13, {"mv": ["R2", "B8"]}, original)
    journal.transition(tx, "attempted")
    moved = replace(outgoing, slot="B8")
    occupied = (("bench", 1, 1, int(fault == "gear")), ("bench", 8, 1, 0))
    if fault == "unoccupied":
        occupied = occupied[1:]
    elif fault == "extra":
        occupied += (("bench", 3, 1, 0),)
    game.state = replace(game.state, capacity=(0, 1), empty=("R2",), occupied=occupied, pieces=(incoming, moved))
    recorded = replace(game.state, pieces=() if fault == "other_card" else (moved,)).facts()
    journal.transition(tx, "verified", after=recorded, reason="" if fault == "not_recovery" else "recover")
    if fault == "missing":
        game.state = replace(game.state, pieces=(moved,))
    elif fault == "different":
        game.state = replace(game.state, pieces=(replace(incoming, portrait="12" * 32), moved))
    elif fault == "inventory":
        game.state = replace(game.state, inventory=("折叠小刀",))
    elif fault == "balance":
        game.state = replace(game.state, gold=game.state.gold + 1)
    elif fault == "already_sent":
        later = journal.plan("match", "1-2", 13, {"mv": ["B8", "R2"]}, game.state.facts())
        journal.transition(later, "attempted")
        journal.transition(later, "no_effect")
    run = runtime(game, Advisor([]), journal)
    assert run.recover() == "unknown" and not game.inputs and journal.interrupted_swap()
    if fault:
        assert run.recover(rollback_swap=True) == "unknown"
        assert not game.inputs and journal.interrupted_swap()
    else:
        assert run.recover(rollback_swap=True) == "rolled_back"
        assert run.recover(rollback_swap=True) == "clear"
        assert game.inputs == [{"mv": ["B8", "R2"]}] and not journal.interrupted_swap()
    assert journal.history("match", "1-2")[0].after == recorded


@pytest.mark.parametrize("fault", [None, "r4_changed", "missing_spare", "not_recovery", "not_board", "gold_diff"])
def test_swap_rollback_accepts_recovery_missing_stationary_back_unit(journal, fault):
    incoming = Piece("B2", "赛飞儿", 1, None, "R", cost=3, portrait="ab" * 32)
    outgoing = Piece("R3", "爻光", 1, 1, "R", cost=3, portrait="cd" * 32)
    stationary = Piece("R4", "千冶·刃", 1, 0, "FR", cost=4, portrait="ef" * 32)
    game = Game(stage="2-4", page="BOARD", shop=None, capacity=(2, 2), pieces=(outgoing, stationary, incoming), empty=("B3",),
                occupied=(("back", 3, 1, 1), ("back", 4, 1, 0), ("bench", 2, 1, None)))
    original = game.state.facts()
    journal.begin_swap(dict(match="match", stage="2-4", turn=55, before=original,
                            incoming="B2", outgoing="R3", spare="B3"))
    tx = journal.plan("match", "2-4", 55, {"mv": ["R3", "B3"]}, original)
    journal.transition(tx, "attempted")
    moved = replace(outgoing, slot="B3")
    game.state = replace(game.state, capacity=(1, 2), empty=("R3",),
                         occupied=(("back", 4, 1, 0), ("bench", 2, 1, None), ("bench", 3, 1, 1)),
                         pieces=(stationary, incoming, moved))
    if fault == "missing_spare":
        recorded_pieces = (stationary, incoming)
    else:
        recorded_pieces = (incoming, moved)
    recorded = replace(game.state, pieces=recorded_pieces).facts()
    if fault == "gold_diff":
        recorded["gold"] = recorded["gold"] + 1
    journal.transition(tx, "verified", after=recorded, reason="" if fault == "not_recovery" else "recover")
    if fault == "r4_changed":
        game.state = replace(game.state, pieces=(replace(stationary, portrait="11" * 32), incoming, moved))
    elif fault == "not_board":
        game.state = replace(game.state, page="RAIL_SHOP")
    if fault is None:
        dispatch = game.dispatch

        def move_back(op, before, check):
            dispatch(op, before, check)
            game.state = replace(game.state, capacity=(2, 2),
                                 occupied=(("back", 3, 1, 1), ("back", 4, 1, 0), ("bench", 2, 1, None)))

        game.dispatch = move_back
    run = runtime(game, Advisor([]), journal)
    if fault:
        assert run.recover(rollback_swap=True) == "unknown"
        assert not game.inputs and journal.interrupted_swap()
    else:
        assert run.recover(rollback_swap=True) == "rolled_back"
        assert run.recover(rollback_swap=True) == "clear"
        assert game.inputs == [{"mv": ["B3", "R3"]}] and not journal.interrupted_swap()


@pytest.mark.parametrize("fault", [None, "changed_board", "wrong_turn"])
def test_dragon_bond_swap_second_step_recovers_and_clears_swap(journal, fault):
    danheng = Piece("B5", "丹恒·饮月", 1, 0, "F", cost=5, portrait="ab" * 32)
    outgoing = Piece("F4", "长夜月", 1, 0, "FR", cost=1, portrait="cd" * 32)
    game = Game(stage="2-5", page="BOARD", shop=None, capacity=(2, 2), pieces=(outgoing, danheng), empty=("B4",),
                occupied=(("front", 4, 1, 0), ("bench", 5, 1, 0)))
    original = game.state.facts()
    journal.begin_swap(dict(match="match", stage="2-5", turn=60, before=original,
                            incoming="B5", outgoing="F4", spare="B4"))
    first_tx = journal.plan("match", "2-5", 60, {"mv": ["F4", "B4"]}, original)
    journal.transition(first_tx, "attempted")
    moved_out = replace(outgoing, slot="B4")
    mid = replace(game.state, capacity=(1, 2), empty=("F4",),
                  occupied=(("bench", 4, 1, 0), ("bench", 5, 1, 0)),
                  pieces=(moved_out, danheng))
    journal.transition(first_tx, "verified", after=mid.facts())
    second_tx = journal.plan("match", "2-5", 59 if fault == "wrong_turn" else 60, {"mv": ["B5", "F4"]}, mid.facts())
    journal.transition(second_tx, "attempted")
    overlay = Snapshot(
        "2-5", mid.gold, mid.hp, mid.level, mid.exp, None,
        (("bench", 4, 1, 0),), None, None,
        empty=("B5",),
        page="DRAGON_BOND",
        choices=("召唤", "治疗", "连击", "反击"),
        choice_kind="双龙吟",
        allowed=("pick",),
    )
    journal.transition(second_tx, "unknown", after=overlay.facts())
    if fault == "changed_board":
        game.state = replace(overlay, gold=overlay.gold + 1)
    else:
        game.state = overlay
    run = runtime(game, Advisor([]), journal)
    game.verify = lambda op, before, after: (
        "verified" if op.code == "mv" and after.page == "DRAGON_BOND" and after.gold == before["gold"] else "unknown"
    )
    if fault:
        assert run.recover(rollback_swap=True) == "unknown"
        assert not game.inputs and journal.interrupted_swap()
    else:
        assert run.recover(rollback_swap=True) == "verified"
        assert not game.inputs and not journal.pending() and not journal.interrupted_swap()


@pytest.mark.parametrize("outgoing_slot", ["R3", "F4"])
@pytest.mark.parametrize("fault", [None, "changed_board", "wrong_turn", "first_unverified"])
def test_svarog_swap_second_step_recovers_and_clears_swap(journal, outgoing_slot, fault):
    clara = Piece("B5", "克拉拉", 1, 0, "FR", cost=5, portrait="ab" * 32)
    outgoing = Piece(outgoing_slot, "爻光", 1, 1, "FR", cost=3, portrait="cd" * 32)
    zone = "back" if outgoing_slot.startswith("R") else "front"
    idx = int(outgoing_slot[1:])
    game = Game(stage="3-1", page="BOARD", shop=None, gold=35, level=9, exp=(12, 84), capacity=(9, 9),
                pieces=(outgoing, clara), empty=("B8",),
                occupied=((zone, idx, 1, 1), ("bench", 5, 1, 0)))
    original = game.state.facts()
    journal.begin_swap(dict(match="match", stage="3-1", turn=79, before=original,
                            incoming="B5", outgoing=outgoing_slot, spare="B8"))
    first_tx = journal.plan("match", "3-1", 79, {"mv": [outgoing_slot, "B8"]}, original)
    journal.transition(first_tx, "attempted")
    moved_out = replace(outgoing, slot="B8")
    mid = replace(game.state, capacity=(8, 9), empty=(outgoing_slot,),
                  occupied=(("bench", 5, 1, 0), ("bench", 8, 1, 1)),
                  pieces=(moved_out, clara))
    if fault == "first_unverified":
        journal.transition(first_tx, "no_effect", after=mid.facts())
    else:
        journal.transition(first_tx, "verified", after=mid.facts())
    second_tx = journal.plan("match", "3-1", 78 if fault == "wrong_turn" else 79,
                             {"mv": ["B5", outgoing_slot]}, mid.facts())
    journal.transition(second_tx, "attempted")
    overlay = Snapshot(
        "3-1", mid.gold, mid.hp, mid.level, mid.exp, None,
        (("bench", 8, 1, 1),), None, None,
        empty=("B5",),
        page="SVAROG_MODIFICATION",
        choices=("反击模组", "导弹模组", "响指模组"),
        choice_kind="机心巧匠改装",
        allowed=("pick",),
    )
    journal.transition(second_tx, "unknown", after=overlay.facts())
    game.state = replace(overlay, gold=overlay.gold + 1) if fault == "changed_board" else overlay
    run = runtime(game, Advisor([]), journal)
    game.verify = lambda op, before, after: (
        "verified" if op.code == "mv" and after.page == "SVAROG_MODIFICATION" and after.gold == before["gold"] else "unknown"
    )
    if fault:
        assert run.recover(rollback_swap=True) == "unknown"
        assert not game.inputs and journal.interrupted_swap()
    else:
        assert run.recover(rollback_swap=True) == "verified"
        assert not game.inputs and not journal.pending() and not journal.interrupted_swap()


def test_move_receipt_gear_unreadable_with_portrait():
    portrait = "ab" * 32
    old = dict(slot="R5", name="赛飞儿", stars=2, gear=None, equipment=["未知成品"], portrait=portrait)
    for src, dst, before_gear, after_gear, expected in [
        ("B8", "R5", 1, None, "verified"),
        ("R5", "B8", None, 1, "verified"),
        ("B8", "R5", 1, 2, "unknown"),
        ("B8", "R5", 0, 1, "unknown"),
        ("B8", "R5", 1, 1, "verified"),
    ]:
        op = Op("mv", (src, dst))
        before = {"page": "BOARD", "stage": "3-5", "capacity": (8, 9) if src.startswith("B") else (9, 9),
                  "pieces": [dict(old, slot=src, gear=before_gear)]}
        after = board(page="BOARD", stage="3-5",
                      capacity=(9, 9) if dst.startswith("R") else (8, 9),
                      empty=(src, "B9"),
                      pieces=(Piece(dst, "赛飞儿", 2, after_gear, "R",
                                    equipment=("未知成品",) if after_gear is None else (), portrait=portrait),))
        assert move_receipt(op, before, after) == expected
        other = replace(after.pieces[0], portrait="12" * 32)
        assert move_receipt(op, before, replace(after, pieces=(other,))) == "unknown"


@pytest.mark.parametrize("src,dst,old_eq,after_gear,same_portrait,has_portrait,expected", [
    ("R1", "B2", ("天基轨道炮",), 1, True, True, "verified"),
    ("R1", "B2", (), 1, True, True, "unknown"),
    ("R1", "B2", ("未知成品",), 1, True, True, "unknown"),
    ("R1", "B2", ("天基轨道炮",), 2, True, True, "unknown"),
    ("B2", "R1", ("天基轨道炮",), 1, True, True, "unknown"),
    ("R1", "B2", ("天基轨道炮",), 1, False, True, "unknown"),
    ("R1", "B2", ("天基轨道炮",), 1, True, False, "unknown"),
])
def test_move_receipt_field_to_bench_underread_requires_named_equipment_and_portrait(
        src, dst, old_eq, after_gear, same_portrait, has_portrait, expected):
    portrait = "cd" * 32
    op = Op("mv", (src, dst))
    before = {
        "page": "BOARD", "stage": "3-6",
        "capacity": (9, 9) if dst.startswith("B") else (8, 9),
        "pieces": [dict(slot=src, name="翡翠", stars=1, gear=0, equipment=list(old_eq),
                        portrait=portrait if has_portrait else "")],
    }
    after = board(
        page="BOARD", stage="3-6",
        capacity=(8, 9) if dst.startswith("B") else (9, 9),
        empty=(src, "B4"),
        pieces=(Piece(dst, "翡翠", 1, after_gear, "R", equipment=old_eq,
                      portrait=(portrait if same_portrait else "ef" * 32) if has_portrait else ""),),
    )
    assert move_receipt(op, before, after) == expected


def test_mv_step_receipt_converges_with_gear_alternating(journal):
    from tasks.weekly.currency_advisor.observation import PartialObservation

    class AlternatingGame(Game):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.moved = False
            self.calls = 0

        def dispatch(self, op, before, check):
            super().dispatch(op, before, check)
            self.moved = True
            self.state = replace(self.state, capacity=(9, 9))
            self._piece = next(p for p in self.state.pieces if p.slot == "R5")

        def read_receipt(self, op, before):
            state = self.read()
            if self.moved:
                self.calls += 1
                gear = None if self.calls % 2 else 1
                unit = replace(self._piece, gear=gear)
                state = replace(state, pieces=tuple(u if u.slot != "R5" else unit for u in state.pieces))
            return PartialObservation(state, tier=1)

    piece = Piece("B8", "赛飞儿", 2, 1, "R", equipment=("未知成品",), cost=3, portrait="ab" * 32)
    game = AlternatingGame(capacity=(8, 9), pieces=(piece,), empty=("R5", "B9"),
                           occupied=(("bench", 8, 2, 1),))
    run = runtime(game, Advisor([{"mv": ["B8", "R5"]}]), journal, wait=Wait(0, 0, 8))
    result = run.step()
    assert result.status == "verified"
    assert game.calls >= 2 and not journal.pending()  # 前两帧 gear 分别为 None/1 也能收敛


@pytest.mark.parametrize("reason", ["recover", "recover:transfer"])
def test_restore_swap_clears_intent_with_cross_slot_gear_drift(journal, reason):
    portrait_r5, portrait_b3 = "ab" * 32, "cd" * 32
    r5 = Piece("R5", "赛飞儿", 2, None, "R", equipment=("未知成品",), cost=3, portrait=portrait_r5)
    b3 = Piece("B3", "星期日", 1, 0, "FR", cost=2, portrait=portrait_b3)
    initial = Game(stage="3-5", capacity=(9, 9), pieces=(r5, b3), empty=("B8", "B9"),
                   occupied=(("back", 5, 2, None), ("bench", 3, 1, 0)), gold=3).state
    journal.begin_swap(dict(match="match", stage="3-5", turn=898, before=initial.facts(),
                           incoming="B3", outgoing="R5", spare="B8"))
    moved_b8 = replace(r5, slot="B8", gear=1, equipment=())
    mid = replace(initial, capacity=(8, 9), empty=("R5", "B9"),
                  occupied=(("bench", 8, 2, 1), ("bench", 3, 1, 0)),
                  pieces=(moved_b8, b3))
    tx = journal.plan("match", "3-5", 898, {"mv": ["R5", "B8"]}, initial.facts())
    journal.transition(tx, "attempted")
    journal.transition(tx, "verified", after=mid.facts(), reason=reason)

    game = Game(stage="3-5", capacity=(8, 9), pieces=(moved_b8, b3), empty=("R5", "B9"),
                occupied=(("bench", 8, 2, 1), ("bench", 3, 1, 0)), gold=3)
    game.state = mid

    def rollback(op, before, check):
        check()
        game.inputs.append(op.wire())
        returned = replace(moved_b8, slot="R5", gear=None, equipment=("未知成品",))
        game.state = replace(before, capacity=(9, 9), empty=("B8", "B9"),
                             occupied=(("back", 5, 2, None), ("bench", 3, 1, 0)),
                             pieces=(returned, b3))

    game.dispatch = rollback
    run = runtime(game, Advisor([]), journal)
    outcome = run.recover(rollback_swap=True)
    assert outcome == "rolled_back"
    assert game.inputs == [{"mv": ["B8", "R5"]}]
    assert not journal.pending() and not journal.interrupted_swap()


def test_restore_swap_rejects_wrong_returned_portrait_after_rollback(journal):
    portrait = "ab" * 32
    r5 = Piece("R5", "赛飞儿", 2, None, "R", equipment=("未知成品",), cost=3, portrait=portrait)
    b3 = Piece("B3", "星期日", 1, 0, "FR", cost=2, portrait="cd" * 32)
    initial = Game(stage="3-5", capacity=(9, 9), pieces=(r5, b3), empty=("B8", "B9"), gold=3).state
    journal.begin_swap(dict(match="match", stage="3-5", turn=898, before=initial.facts(),
                           incoming="B3", outgoing="R5", spare="B8"))
    moved_b8 = replace(r5, slot="B8", gear=1, equipment=())
    mid = replace(initial, capacity=(8, 9), empty=("R5", "B9"), pieces=(moved_b8, b3))
    tx = journal.plan("match", "3-5", 898, {"mv": ["R5", "B8"]}, initial.facts())
    journal.transition(tx, "attempted")
    journal.transition(tx, "verified", after=mid.facts(), reason="recover:transfer")

    game = Game(stage="3-5", capacity=(8, 9), pieces=(moved_b8, b3), empty=("R5", "B9"), gold=3)
    game.state = mid

    def bad_rollback(op, before, check):
        game.inputs.append(op.wire())
        other = replace(moved_b8, slot="R5", gear=None, portrait="12" * 32)
        game.state = replace(before, capacity=(9, 9), empty=("B8", "B9"), pieces=(other, b3))

    game.dispatch = bad_rollback
    run = runtime(game, Advisor([]), journal)
    with pytest.raises(AdvisorError, match="回执不明"):
        run.recover(rollback_swap=True)
    assert journal.interrupted_swap() is not None


def test_recover_craft_unknown_dice_privilege_variant_marks_partial(journal):
    from tasks.weekly.currency_advisor import edge_items

    before = board(stage="1-3", capacity=(9, 9), inventory=("以太钻头", "幸运星", "幸运星"),
                   tools=(("冶金炉", 3),), recipes=(("幸运星", "幸运星", "随便骰子"),),
                   pieces=(Piece("F1", "花火", 2, 0),))
    game = Game()
    game.state = before
    tx = journal.plan("match", "1-3", 905, {"craft": ["幸运星", "幸运星", "F1"]}, before.facts())
    journal.transition(tx, "attempted")
    after = replace(before, inventory=("以太钻头", "随便骰子·特权"),
                    recipes=(), allowed=("xp", "s", "mv", "eq", "fight"))
    game.state = after
    game.verify = lambda op, b, a: edge_items.receipt(op, b, a)
    run = runtime(game, Advisor([]), journal, wait=Wait(0, 0, 4))
    # 账本先记 unknown，模拟超时后重开恢复
    journal.transition(tx, "unknown", after=after.facts(), reason="dispatch:craft_confirm_produce:produce_timeout")
    outcome = run.recover()
    assert outcome == "partial"
    assert journal.pending() is None
    assert game.inputs == []
    record = journal.history("match", "1-3")[-1]
    assert (record.status, record.reason) == ("partial", "recover")
    assert "随便骰子·特权" in record.after["inventory"]


def test_session_send_classifies_timeout_before_lease_check(journal, monkeypatch):
    from tasks.weekly.currency_advisor import AdvisorTimeout

    clock = [100.0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])

    class FlakyAdvisor:
        def __init__(self):
            self.mode = "timeout"
            self.cancels = 0

        def exchange(self, message, *, deadline, check):
            if message["kind"] == "cancel":
                self.cancels += 1
                return {"ok": True}
            if self.mode == "timeout":
                clock[0] = 190.2
                raise AdvisorError("等待顾问超时")
            if self.mode == "bridge_timeout":
                err = AdvisorError("顾问响应超时")
                err.code = "advisor_timeout"
                raise err
            err = AdvisorError("模型变化")
            err.code = "advisor_model_changed"
            raise err

    adv = FlakyAdvisor()
    game = Game()
    session = runtime(game, adv, journal).session
    from tasks.weekly.currency_advisor.control import as_control
    from tasks.weekly.currency_advisor.session import Lease
    control = as_control(PauseController())
    lease = Lease(control, control.control_epoch, 500.0)
    msg = {"kind": "advise", "req_id": "reqT1", "session_epoch": 1, "prompt": "p",
           "timeout_sec": 90, "scene": "prep_plan", "turn": 10}

    clock[0] = 100.0
    with pytest.raises(AdvisorTimeout):
        session._send(msg, 190.0, lease, "1-1")
    assert adv.cancels == 1

    clock[0] = 100.0
    adv.mode = "bridge_timeout"
    with pytest.raises(AdvisorTimeout):
        session._send(msg, 190.0, lease, "1-1")

    clock[0] = 100.0
    adv.mode = "model_change"
    with pytest.raises(AdvisorError) as info:
        session._send(msg, 190.0, lease, "1-1")
    assert not isinstance(info.value, AdvisorTimeout)


def test_swap_waits_for_matching_population(journal):
    game = Game()
    send = game.dispatch

    def stale_population(op, before, check):
        send(op, before, check)
        game.state = replace(game.state, capacity=before.capacity)

    game.dispatch = stale_population
    run = runtime(game, Advisor([{"swap": ["B1", "F1"]}]), journal)
    with pytest.raises(AdvisorError, match="回执不明"):
        run.step()
    assert run.recover() == "unknown"
    assert game.inputs == [{"mv": ["F1", "B2"]}]


def test_capability_filter_and_custom_binding(journal):
    game = Game()
    backend = BoundBackend(game.read, {"b": Binding(game.dispatch, economic_receipt)})
    assert backend.read().allowed == ("b", "skip")
    run = runtime(backend, Advisor([{"b": 1}, {"rf": [1]}], []), journal)
    assert run.step().status == "skipped" and not game.inputs


def test_invalidated_during_request(journal):
    game = Game()

    def takeover(msg):
        run.invalidate()
        return {"ok": True, "decision": {"t": msg["turn"], "ms": 5, "rg": 2, "ops": [{"b": 1}]}}

    run = runtime(game, Advisor(takeover), journal)
    with pytest.raises(StalePlan):
        run.step()
    assert not game.inputs


@pytest.mark.parametrize("stage", ["1-2", "1-3"])
@pytest.mark.parametrize("op", [Op("eq", ("光能电池", "F1")), Op("craft", ("甲", "乙", "F1")), Op("fight", True)])
def test_preflight_changed_board_only_replans_same_stage(journal, stage, op):
    from tasks.weekly.currency_advisor import ViewChanged
    from tasks.weekly.currency_advisor.executor import Executor

    game = Game(page="BOARD", inventory=("光能电池",))
    before = game.state
    game.state = replace(before, stage=stage, inventory=("光能电池", "未知成品"))
    with pytest.raises(StalePlan) as error:
        Executor(game, journal, "match", lambda: None)._step(op, before, 1, 0, 0)
    assert isinstance(error.value, ViewChanged) == (stage == before.stage)
    assert not game.inputs and journal.pending() is None
    assert journal.history("match", before.stage)[-1].status == "rejected"


def test_basic_item_on_equipped_target_is_corrected_before_any_move(journal):
    game = Game(page="BOARD", shop=None, capacity=(1, 2), inventory=("幸运星",), empty=("F2",),
                pieces=(Piece("F1", "万敌", 1, 1, "F", equipment=("折叠小刀",)), Piece("B5", "大黑塔", 1, 0, "F")))
    advisor = Advisor([{"mv": ["B5", "F2"]}, {"eq": ["幸运星", "F1"]}], [])
    assert runtime(game, advisor, journal).step().status == "skipped"
    first, correction = advisor.requests
    assert "幸运星" in first["prompt"].splitlines()[0] and "gear=0" in first["prompt"]
    assert "F1" in correction["prompt"] and "gear=0" in correction["prompt"]
    assert all(not req["rotate_session"] for req in advisor.requests)
    assert not game.inputs and not journal.history("match", "1-2")


@pytest.mark.parametrize("delta", [False, True])
def test_prep_prompt_identifies_game_and_json_without_more_context(delta):
    from tasks.weekly.currency_advisor.protocol import request

    state = board(page="BOARD", shop=None)
    facts = {"allowed": ["fight"], "gold": 62, "delta": delta}
    req = request(state, turn=51, epoch=1, timeout=60, state=facts)
    header, data = req["prompt"].splitlines()
    assert "货币战争备战 t=51" in header and "仅回JSON：t,ms,rg,ops" in header
    assert "显式 fight" in header and ("增量" in header) == delta
    assert '{"fight":true}' in header
    assert '"rf"' not in header
    refresh = request(board(page="SHOP"), turn=51, epoch=1, timeout=60, state={**facts, "allowed": ["rf"]})
    hint = refresh["prompt"].splitlines()[0]
    assert "目标" in hint and "停" in hint
    if delta:
        assert '{"rf":[1]}' not in hint
    else:
        assert '{"rf":[5,' in hint and "ms=10,rg=27" in hint
    assert json.loads(data) == facts
    assert req["scene"] == "prep_plan" and req["rotate_session"] is False
    assert len(header.split("。", 1)[0] + "仅回JSON：") <= len("V4 prep_plan t=51返回 ")


def test_optional_material_hint_respects_extension_utf16_limit():
    from tasks.weekly.currency_advisor.protocol import request

    state = board(page="BOARD", shop=None, inventory=("幸运星",), pieces=(Piece("F1", "万敌", 1, 1),))
    facts = state.public_facts()
    facts["memo"] = "💡"

    def prompt():
        return request(state, turn=1, epoch=1, timeout=40, state=facts)["prompt"]

    short = prompt()
    assert "gear=0" in short
    facts["memo"] += "甲" * (4000 - len(short))
    message = prompt()
    assert "gear=0" not in message and len(message.encode("utf-16-le")) <= 8000
    assert json.loads(message.splitlines()[-1])["memo"] == facts["memo"]


def test_unknown_item_hint_respects_extension_utf16_limit():
    from tasks.weekly.currency_advisor.protocol import request

    state = board(page="BOARD", shop=None, inventory=("未知成品", "蓝钻"),
                  pieces=(Piece("R3", "风堇", 1, 0),), allowed=("eq", "craft", "fight"))
    facts = state.public_facts()
    facts["memo"] = "💡"

    def prompt():
        return request(state, turn=89, epoch=1, timeout=90, state=facts)["prompt"]

    short = prompt()
    assert "未知成品不可用于 eq/craft/use。" in short
    facts["memo"] += "甲" * (4000 - len(short))
    message = prompt()
    assert "未知成品不可用于 eq/craft/use。" not in message and len(message.encode("utf-16-le")) <= 8000
    assert json.loads(message.splitlines()[-1])["memo"] == facts["memo"]


def test_planner_rejects_unknown_item_with_explicit_reason():
    state = board(inventory=("未知成品", "蓝钻"), pieces=(Piece("R3", "风堇", 1, 0),),
                  allowed=("eq", "craft", "fight"))
    for ops in ([{"eq": ["未知成品", "R3"]}], [{"craft": ["未知成品", "蓝钻", "R3"]}]):
        plan = parse_decision(dict(t=89, ms=0, rg=0, ops=ops), state, 89)
        with pytest.raises(InvalidPlan, match="未知成品"):
            validate(plan, state, History())


def test_full_loadout_dice_rules_in_planner_and_protocol():
    from tasks.weekly.currency_advisor.protocol import request

    equipped = board(inventory=("随便骰子", "随便骰子·特权", "幸运星", "幸运星", "蓝钻"),
                     recipes=(("幸运星", "幸运星", "随便骰子"),),
                     pieces=(Piece("R3", "克拉拉", 1, 1),), allowed=("eq", "craft", "fight"))
    for ops in ([{"eq": ["随便骰子", "R3"]}], [{"eq": ["随便骰子·特权", "R3"]}],
                [{"craft": ["幸运星", "幸运星", "R3"]}]):
        plan = parse_decision(dict(t=90, ms=0, rg=0, ops=ops), equipped, 90)
        with pytest.raises(InvalidPlan, match="gear=0"):
            validate(plan, equipped, History())
    prompt = request(equipped, turn=90, epoch=1, timeout=90, state=equipped.public_facts())["prompt"]
    assert "随便骰子·特权" in prompt and "gear=0" in prompt

    empty = replace(equipped, pieces=(Piece("R3", "克拉拉", 1, 0),))
    double = parse_decision(dict(t=90, ms=0, rg=0, ops=[{"eq": ["随便骰子·特权", "R3"]}, {"eq": ["蓝钻", "R3"]}]),
                            empty, 90)
    with pytest.raises(InvalidPlan, match="装备已满"):
        validate(double, empty, History())


def test_basic_equipment_uses_projected_gear_and_allows_finished_items():
    state = board(inventory=("幸运星", "折叠小刀", "火力风暴潮"))

    def plan(*items):
        return parse_decision(dict(t=1, ms=0, rg=0, ops=[{"eq": [item, "F1"]} for item in items]), state, 1)

    validate(plan("幸运星", "火力风暴潮"), state, History())
    with pytest.raises(InvalidPlan, match="gear=0"):
        validate(plan("幸运星", "折叠小刀"), state, History())


def test_multisets_and_equipment_capacity():
    state = board(inventory=("A", "A", "B"), recipes=(("A", "A", "C"),))
    raw = dict(t=1, ms=0, rg=0, ops=[{"craft": ["A", "A", "F1"]}, {"eq": ["B", "F1"]}])
    plan = parse_decision(raw, state, 1)
    validate(plan, state, History())
    with pytest.raises(InvalidPlan, match="材料不足"):
        validate(plan, replace(state, inventory=("A", "B")), History())
    with pytest.raises(InvalidPlan, match="装备已满"):
        validate(plan, replace(state, pieces=(Piece("F1", "甲", 1, 2),)), History())


def test_no_image_without_whitelist_and_low_hp(journal):
    game = Game(choices=("投资（未解锁图鉴）",), hp=40)
    image, vision = Mock(), Mock()
    advisor = Advisor([])
    run = runtime(game, advisor, journal, vision=vision, redacted_image=image)
    run.step(scene="choice_pick")
    prompt = advisor.requests[0]["prompt"]
    assert "未解锁图鉴" not in prompt
    assert advisor.requests[0]["image_b64"] is None
    image.assert_not_called()
    vision.assert_not_called()


@pytest.mark.parametrize("code", ["advisor_not_ready", "advisor_busy", "advisor_stopped",
                                  "advisor_timeout", "advisor_bad_json", "advisor_not_json"])
def test_page_or_reply_failure_does_not_repeat_an_image_request_as_text(journal, code):
    def reject(message):
        assert message["image_b64"] == "private"
        error = AdvisorError("顾问失败")
        error.code = code
        raise error

    game, advisor, events = Game(), Advisor(reject), []
    run = runtime(game, advisor, journal, vision=Mock(side_effect=AdvisorError("失败")),
                  redacted_image=lambda: "private", emit=Stats(events.append))
    with pytest.raises(AdvisorError, match="顾问失败"):
        run.step(reason="unknown_popup")
    assert len(advisor.requests) == 1 and not game.inputs and not journal.pending()
    assert [e["error"] for e in map(json.loads, events) if e["event"] == "failure"] == [code]


@pytest.mark.parametrize("code", [None, "advisor_image_rejected", "advisor_upload_failed", "advisor_upload_consent"])
def test_image_failure_text_only_and_telemetry(journal, code):
    def reject_image(message):
        assert message["image_b64"] == "private"
        error = AdvisorError("拒收")
        error.code = code
        raise error

    game = Game()
    events = []
    advisor = Advisor(reject_image, [], [])
    run = runtime(game, advisor, journal, vision=Mock(side_effect=AdvisorError("失败")),
                  redacted_image=lambda: "private", emit=Stats(events.append))
    run.step(reason="unknown_popup")
    assert advisor.requests[1]["image_b64"] is None
    game.state = replace(game.state, gold=8)
    run.step(reason="unknown_popup")
    assert advisor.requests[2]["image_b64"] is None
    assert not any(m["rotate_session"] for m in advisor.requests)
    requests = [e for e in map(json.loads, events) if e["event"] == "request"]
    assert [e["input_chars"] for e in requests] == [len(m["prompt"]) for m in advisor.requests]
    assert all(e["stage"] == game.state.stage for e in requests)
    assert not any("private" in e or "prompt" in e for e in events)


@pytest.mark.parametrize(("changes", "trigger", "expected"), [
    ({}, "xp_snapshot_unchanged", "no_effect"),
    ({"capacity": None}, "xp_values_unchanged", "no_effect"),
    ({"pieces": (Piece("F1", "甲", 1, 0, "F"),)}, "xp_values_unchanged", "no_effect"),
    ({"gold": None}, "xp_incomplete", "unknown"),
    ({"gold": 63}, "xp_values_changed", "unknown"),
    ({"exp": (26, 52)}, "xp_values_changed", "unknown"),
    ({"capacity": (6, 7)}, "xp_values_unchanged", "unknown"),
    ({"xp_cost": 2}, "xp_values_unchanged", "unknown"),
    ({"stage": "2-5"}, "xp_context_changed", "unknown"),
    ({"page": "SHOP"}, "xp_context_changed", "unknown"),
])
def test_xp_recover_auto_closes_only_unchanged_core_facts(journal, changes, trigger, expected):
    from tasks.weekly.currency_advisor.executor import XP_NO_EFFECT_RECOVER_POLLS

    game = Game(stage="2-4", page="BOARD", shop=None, gold=67, level=7, exp=(22, 52), xp_cost=4)
    game.fail[0] = "stale"
    logs = []
    live_wait = Wait(0, 0, 6)
    result = runtime(game, Advisor([{"xp": 8}]), journal, wait=live_wait, emit=Stats(logs.append)).step()
    assert result.status == "no_effect" and result.spent == 0
    assert journal.pending() is None and game.inputs == [{"xp": 8}]
    receipt = next(e for e in map(json.loads, logs) if e["event"] == "receipt")
    assert receipt["status"] == "no_effect" and receipt["trigger"] == "xp_snapshot_unchanged"
    assert receipt["valid_rate"] == 1

    # 重新构造一条未决 xp 交易以验证 recover() 路径
    before = game.state.facts()
    tx = journal.plan("match", "2-4", 99, {"xp": 8}, before)
    journal.transition(tx, "attempted")
    journal.transition(tx, "unknown", after=None, reason="observation")
    pending = journal.pending()
    target = replace(game.state, **changes)
    reads = [0]
    original_read = game.read

    def read_with_flicker():
        reads[0] += 1
        if expected == "no_effect" and reads[0] == 2:
            raise UnstableFrame("偶发读帧不稳定")
        return target

    game.read = read_with_flicker
    logs.clear()
    status = runtime(game, Advisor(), journal, wait=live_wait, emit=Stats(logs.append)).recover()
    game.read = original_read
    assert status == expected
    rows = [e for e in map(json.loads, logs) if e["event"] in ("recover_poll", "receipt")]
    if expected == "no_effect":
        assert journal.pending() is None
        assert rows[-1]["event"] == "receipt" and rows[-1]["status"] == "no_effect"
        assert rows[-1]["trigger"] == trigger and "valid_rate" not in rows[-1]
        assert rows[-1]["polls"] == XP_NO_EFFECT_RECOVER_POLLS + 2
    else:
        assert journal.pending() == pending
        assert len(rows) == live_wait.polls + 1
        assert all(e["trigger"] == trigger and "valid_rate" not in e for e in rows)
    assert game.inputs == [{"xp": 8}]


def test_xp_live_respects_time_window_and_delayed_effect_and_partial_spent(journal, monkeypatch):
    from tasks.weekly.currency_advisor import executor

    # 1. 连续点击第 1 次成功、第 2 次未生效：不重放第 2 次，保留 spent=2（与 Game.dispatch 扣费一致）
    live_wait = Wait(0, 0, 6)
    game = Game(stage="2-4", page="BOARD", shop=None, gold=67, level=7, exp=(48, 52), xp_cost=2)
    game.fail[1] = "stale"
    result = runtime(game, Advisor([{"xp": 9}]), journal, wait=live_wait).step()
    assert result.status == "no_effect" and result.spent == 2
    assert game.inputs == [{"xp": 9}, {"xp": 9}]
    assert journal.pending() is None

    # 2. 延迟生效（前 3 轮未变，第 4 轮生效并升到目标等级）不会误判 no_effect
    game2 = Game(stage="2-4", page="BOARD", shop=None, gold=67, level=7, exp=(48, 52), xp_cost=4)
    base = game2.state
    calls = [0]
    original_dispatch = game2.dispatch

    def delayed_dispatch(op, before, check):
        calls[0] = 0
        game2.inputs.append(op.wire())

    def delayed_read():
        calls[0] += 1
        if calls[0] <= 3:
            return base
        return replace(base, gold=63, level=8, exp=(0, 72))

    game2.dispatch = delayed_dispatch
    game2.read = delayed_read
    res2 = runtime(game2, Advisor([{"xp": 8}]), journal, wait=live_wait).step()
    assert res2.status == "verified" and res2.spent == 4
    game2.dispatch = original_dispatch

    # 3. 生产 interval > 0 时必须满足 XP_NO_EFFECT_LIVE_SECONDS 才自动结案
    clock = [0.0]
    monkeypatch.setattr(executor, "monotonic", lambda: clock[0])
    monkeypatch.setattr(executor, "sleep", lambda s: clock.__setitem__(0, clock[0] + 1.0))
    game3 = Game(stage="2-4", page="BOARD", shop=None, gold=67, level=7, exp=(22, 52), xp_cost=4)
    game3.fail[0] = "stale"
    logs = []
    res3 = runtime(game3, Advisor([{"xp": 8}]), journal,
                   wait=Wait(grace=0.35, interval=0.2, polls=16), emit=Stats(logs.append)).step()
    assert res3.status == "no_effect" and journal.pending() is None
    rec = next(e for e in map(json.loads, logs) if e["event"] == "receipt")
    assert rec["status"] == "no_effect" and rec["polls"] >= 8


def test_xp_manual_confirmed_no_effect_ignores_pieces_but_checks_core(journal):
    game = Game(stage="2-4", page="BOARD", shop=None, gold=67, level=7, exp=(22, 52), xp_cost=4)
    before = game.state.facts()
    tx = journal.plan("match", "2-4", 1, {"xp": 8}, before)
    journal.transition(tx, "attempted")
    journal.transition(tx, "unknown", after=None, reason="observation")
    run = runtime(game, Advisor(), journal)
    # 核心字段变化仍被拒
    game.state = replace(game.state, gold=63)
    with pytest.raises(AdvisorError, match="gold"):
        run.recover(confirmed_no_effect=tx)
    # 无关 pieces 变化允许人工确认未生效
    game.state = replace(game.state, gold=67, pieces=())
    assert run.recover(confirmed_no_effect=tx) == "no_effect"
    assert journal.pending() is None


def test_manual_no_effect_requires_identity_and_unchanged_facts(journal):
    game = Game()
    game.fail[0] = "stale"
    run = runtime(game, Advisor([{"b": 3}]), journal)
    with pytest.raises(AdvisorError):
        run.step()
    tx = journal.pending().id
    with pytest.raises(AdvisorError, match="编号"):
        run.recover(confirmed_no_effect=tx + 1)
    original = game.state
    game.state = replace(original, gold=8)
    with pytest.raises(AdvisorError, match="盘面"):
        run.recover(confirmed_no_effect=tx)
    game.state = original
    assert run.recover(confirmed_no_effect=tx) == "no_effect"
    assert journal.pending() is None and len(game.inputs) == 1


def test_drive_refresh_uses_only_new_catalog(journal):
    game = Game()
    advisor = Advisor([{"rf": [1]}], [{"b": 3}])
    run = runtime(game, advisor, journal)
    result = run.drive(max_plans=2)
    assert result.spent == 4 and game.inputs == [{"rf": [1]}, {"b": 3}]
    data = json.loads(advisor.requests[-1]["prompt"].split("\n")[-1])
    assert data["delta"] and data["receipts"][-1][2] == "verified"
    assert data["shop"][0]["name"] == "目标"
    assert advisor.requests[-1]["turn"] > advisor.requests[0]["turn"]


def test_drive_stops_without_progress(journal):
    game = Game()
    advisor = Advisor([{"rf": [3, "甲"]}])
    run = runtime(game, advisor, journal)
    assert run.drive(max_plans=4).status == "replan"
    assert not game.inputs and len(advisor.requests) == 1


def test_refresh_stops_on_reserve_before_next_free_roll(journal):
    game = Game()
    send = game.dispatch

    def free_next(op, before, check):
        send(op, before, check)
        game.state = replace(game.state, refresh_cost=0, free_refreshes=1)

    game.dispatch = free_next
    advisor = LocalAdvisor(lambda q: {"t": q.turn, "ms": 10, "rg": 8, "ops": [{"rf": [4]}]})
    result = runtime(game, advisor, journal).step()
    assert result.status == "replan" and result.spent == 2
    assert game.inputs == [{"rf": [4]}]


def test_rejected_moves_suppressed_at_same_board(journal):
    game = Game()
    op = {"mv": ["B1", "F1"]}
    run = runtime(game, Advisor([op], [], [op]), journal)
    assert run.step().status == "skipped"
    record, = journal.history("match", "1-2")
    assert record.status == "rejected" and record.reason == "target_occupied"
    run.invalidate()
    with pytest.raises(StalePlan):
        run.step()
    assert not game.inputs


def test_moved_target_can_receive_equipment_through_bindings(journal):
    game = Game(inventory=("光能电池",))

    def equip(op, before, check):
        check()
        game.inputs.append(op.wire())
        game.state = replace(before, inventory=(), pieces=tuple(
            replace(u, gear=1) if u.slot == op.arg[-1] else u for u in before.pieces))

    def verify(op, before, state):
        target = next(p for p in state.pieces if p.slot == op.arg[-1])
        return "verified" if target.gear == 1 and not state.inventory else "unknown"

    backend = BoundBackend(game.read, {"mv": Binding(game.dispatch, move_receipt),
                                      "eq": Binding(equip, verify)})
    plan = [{"eq": ["光能电池", "F1"]}, {"swap": ["B1", "F1"]}]
    assert runtime(backend, Advisor(plan), journal).step().status == "verified"
    assert game.inputs[-1] == plan[0]


def test_full_bench_requires_merge_and_no_rebuy():
    state = board(empty=())
    plan = parse_decision(dict(t=1, ms=5, rg=0, ops=[{"b": 1}]), state, 1)
    with pytest.raises(InvalidPlan, match="备席已满"):
        validate(plan, state, History())
    merged = replace(state, pieces=(Piece("B1", "甲", 1, 0), Piece("B2", "甲", 1, 0)))
    validate(plan, merged, History(sold={"甲"}))
    with pytest.raises(InvalidPlan, match="消费"):
        validate(plan, merged, History(consumed={("a", 1)}))
    with pytest.raises(InvalidPlan, match="回买"):
        validate(plan, board(), History(sold={"甲"}))


def test_protected_sale_and_tool_limits():
    state = board(inventory=("拆装扳手",), bag_space=0)
    plan = parse_decision(dict(t=1, ms=0, rg=0, ops=[{"s": 1}]), state, 1)
    with pytest.raises(InvalidPlan, match="卖出"):
        validate(plan, state, History(bought={"丁"}))
    state = replace(state, pieces=(Piece("B1", "丁", 1, 1),))
    with pytest.raises(InvalidPlan, match="卖出"):
        validate(plan, state, History())
    plan = parse_decision(dict(t=1, ms=0, rg=0, ops=[{"use": ["拆装扳手", "B1"]}]), state, 1)
    with pytest.raises(InvalidPlan, match="空位"):
        validate(plan, state, History())


@pytest.mark.parametrize("op", [{"pick": 1}, {"reroll": "all"}, {"fight": True}, {"s": 1},
                                {"craft": ["A", "A", "F1"]}, {"use": ["投影仪", "B1"]}])
def test_backend_can_supply_a_single_action_without_owning_orchestration(journal, op):
    game = Game(choices=("甲",) if "pick" in op or "reroll" in op else (), rerolls=("all",),
                inventory=("A", "A", "投影仪"), recipes=(("A", "A", "C"),))
    code = next(iter(op))

    def send(action, state, check):
        check()
        game.inputs.append(action.wire())
        game.state = replace(state, page="completed")

    def receipt(action, before, current):
        return "verified" if current.page == "completed" else "unknown"

    backend = BoundBackend(game.read, {code: Binding(send, receipt)})
    assert runtime(backend, Advisor([op]), journal).step().status == "verified"
    assert game.inputs == [op]


def test_large_roster_and_legacy_rotation_settings(journal, monkeypatch):
    from tasks.weekly.currency_advisor.entry import _session_settings

    monkeypatch.setenv("M7A_ADVISOR_SESSION_ROUNDS", "2")
    monkeypatch.setenv("M7A_ADVISOR_ROTATE_ON_PLANE", "1")
    monkeypatch.setenv("M7A_ADVISOR_MEMO", "保留备忘")
    game = Game(page="CHOICE", choices=("甲",))
    advisor = Advisor([], [], [])
    run = runtime(game, advisor, journal, **_session_settings())
    run.step()
    pieces = tuple(Piece(f"B{i}", "员工" + str(i), 2, 3, "FR", equipment=("装备一", "装备二", "装备三"),
                         cost=4, portrait="local-only") for i in range(1, 19))
    game.state = board(page="SHOP", pieces=pieces, empty=(), inventory=("散件",) * 12,
                       recipes=tuple(("甲", "乙", f"成品{i}") for i in range(40)))
    for name in "胜负胜胜":
        run.remember(result=name)
    run.step()
    prompt = advisor.requests[-1]["prompt"]
    data = json.loads(prompt.split("\n")[-1])
    assert "delta" not in data and "piece_fields" in data and len(data["pieces"]) == 18
    assert len(prompt) <= 4000 and "local-only" not in prompt and len(data["recipes"]) == 40
    game.state = replace(game.state, gold=7)
    run.step()
    last = advisor.requests[-1]
    assert not any(m["rotate_session"] for m in advisor.requests)
    assert data["context"]["results"] == list("负胜胜") and "保留备忘" in prompt
    assert json.loads(last["prompt"].splitlines()[-1]) == {
        "delta": True, "allowed": list(game.state.allowed), "gold": 7}
    monkeypatch.setenv("M7A_ADVISOR_SESSION_ROUNDS", "0")
    assert set(_session_settings()) == {"objectives", "memo"}


def test_high_cost_alerts_survive_restart_and_exclude_purchases(journal):
    game = Game(page="SHOP", occupied=(("front", 1, 1, 0), ("bench", 1, 1, 0)))
    run = runtime(game, Advisor([{"b": 3}], []), journal)
    run.step()
    game.state = replace(game.state, stage="2-1", pieces=game.state.pieces + (
        Piece("B2", "乙", 1, 0, cost=4), Piece("B3", "新角色", 1, 0, cost=5)),
        occupied=game.state.occupied + (("bench", 2, 1, 0), ("bench", 3, 1, 0)), empty=())
    run.step()
    resumed = runtime(game, Advisor([]), journal)
    assert resumed.session.context["drops"] == [["2-1", ["新角色"]]]
    assert resumed.session.context["summary"]["stage"] == "2-1"


def test_image_supplier_failure_downgrades_and_telemetry_cannot_break_receipts(journal):
    def image_request(message):
        assert "image" in message["state"]["allowed"]
        return {"ok": True, "decision": {"t": message["turn"], "image": True}}

    game = Game()
    advisor = Advisor(image_request, [{"b": 1}], [])
    image = Mock(side_effect=OSError("unavailable"))
    stats = Stats(Mock(side_effect=OSError("log")))
    run = runtime(game, advisor, journal, redacted_image=image, emit=stats)
    assert run.step().status == "verified"
    run.step()
    assert image.call_count == 1 and stats.counts["write_failure"] == 1
    assert all(m["image_b64"] is None and "image" not in m["state"]["allowed"] for m in advisor.requests[1:])
    for status in ("planned", "attempted", "verified"):
        assert stats.counts["action." + status] == 1


@pytest.mark.parametrize("change_both", [True, False])
def test_halo_all_rechecks_before_each_free_click(journal, change_both):
    from tasks.weekly.currency_advisor.edge_choices import receipt

    game = Game(page="HALO", choices=("甲", "乙"), choice_kind="主角光环", halo_target="F1",
                rerolls=("left", "right", "all"), allowed=("reroll", "pick"),
                choice_counts=(("reroll:left", 2), ("reroll:right", 2), ("reroll:all", 1)))

    def dispatch(op, before, check):
        game.inputs.append(op.arg)
        count = 2 - len(game.inputs)
        names = ("丙", "丁" if change_both or not count else "乙")
        game.state = replace(before, choices=names, rerolls=("left", "right") if count else (),
                             choice_counts=(("reroll:left", count), ("reroll:right", count)) if count else ())

    game.dispatch, game.verify = dispatch, receipt
    result = runtime(game, Advisor([{"reroll": "all"}]), journal).step()
    assert result.status == ("replan" if change_both else "verified")
    assert game.inputs == (["left"] if change_both else ["left", "right"])
    assert all(r.status == "verified" for r in journal.history("match", game.state.stage))


def test_target_occupied_during_advice_is_recorded_before_abort(journal):
    game = Game()

    def occupy(msg):
        game.state = replace(game.state, empty=("B3",), pieces=game.state.pieces + (Piece("B2", "戊", 1, 0),))
        return {"ok": True, "decision": {"t": msg["turn"], "ms": 0, "rg": 0, "ops": [{"mv": ["F1", "B2"]}]}}

    with pytest.raises(StalePlan):
        runtime(game, Advisor(occupy), journal).step()
    record, = journal.history("match", game.state.stage)
    assert (record.status, record.reason) == ("rejected", "target_occupied")
    assert not game.inputs and not journal.pending()


def test_opening_choice_and_real_planes_use_same_chat(journal, monkeypatch):
    from tasks.weekly.currency_advisor.entry import _session_settings
    from tasks.weekly.currency_advisor.session import Lease

    monkeypatch.setenv("M7A_ADVISOR_ROTATE_ON_PLANE", "1")
    advisor = Advisor(*[[] for _ in range(6)])
    run = runtime(Game(), advisor, journal, **_session_settings())
    lease = Lease.acquire(run.control, 10)
    for scene, stage in (("opening_goal", None), ("choice_pick", "choice/CHOICE/投资环境"),
                         ("prep_plan", "1-1"), ("choice_pick", "choice/CHOICE/投资策略"),
                         ("prep_plan", "2-1"), ("prep_plan", "2-1")):
        if len(advisor.requests) == 5:
            run.refresh()
        run.session.decide(board(stage=stage, allowed=()), lease, scene=scene)
    assert not any(m["rotate_session"] for m in advisor.requests)
    assert all("delta" not in json.loads(m["prompt"].splitlines()[-1]) for m in advisor.requests)
    assert len({m["session_epoch"] for m in advisor.requests}) == 1


@pytest.mark.parametrize("bad", ['[]', '{"locked_synergies":["甲"]}', '{"locked_synergies":[["甲","甲"]]}',
                                 '{"locked_synergies":[["甲","乙"],["乙","甲"]]}', '{"prefer_new_cards":1}',
                                 '{"extra":true}', '{"prefer_new_cards":true,"prefer_new_cards":false}'])
def test_invalid_opening_goals_are_rejected(bad, tmp_path):
    from tasks.weekly.currency_advisor import objectives

    file = tmp_path / "goals.json"
    file.write_text(bad)
    with pytest.raises(AdvisorError):
        objectives.load(file)


def test_objectives_accepts_up_to_24_groups_and_rejects_25(tmp_path):
    from tasks.weekly.currency_advisor import objectives

    groups_17 = [[f"羁绊{i}"] for i in range(17)]
    file = tmp_path / "goals17.json"
    file.write_text(json.dumps({"locked_synergies": groups_17}, ensure_ascii=False))
    loaded = objectives.load(file)
    assert loaded["locked_synergies"] == groups_17

    groups_24 = [[f"羁绊{i}"] for i in range(24)]
    file.write_text(json.dumps({"locked_synergies": groups_24}, ensure_ascii=False))
    assert len(objectives.load(file)["locked_synergies"]) == 24

    groups_25 = [[f"羁绊{i}"] for i in range(25)]
    file.write_text(json.dumps({"locked_synergies": groups_25}, ensure_ascii=False))
    with pytest.raises(AdvisorError):
        objectives.load(file)


def test_objectives_frozen_per_match_and_low_hp_hides_collection(journal, monkeypatch, tmp_path):
    from tasks.weekly.currency_advisor.entry import _session_settings
    from tasks.weekly.currency_advisor.session import Lease

    path = tmp_path / "goals.json"
    path.write_text('{"locked_synergies":[["甲","乙"]],"prefer_new_cards":false}')
    monkeypatch.setenv("M7A_ADVISOR_GOALS", str(path))
    advisor = Advisor([])
    run = runtime(Game(), advisor, journal, **_session_settings())
    run.session.decide(board(allowed=(), hp=None), Lease.acquire(run.control, 10), scene="opening_goal")
    params = json.loads(advisor.requests[0]["prompt"].splitlines()[-1])["context"]["objectives"]
    assert params == {"priority": "victory", "locked_synergies": [["甲", "乙"]],
                      "prefer_new_cards": False, "prefer_new_investments": True}
    path.write_text("{}")
    queries = []

    def choose(q):
        queries.append(q)
        return dict(t=q.turn, ops=[], ms=0, rg=0)

    game = Game(hp=40)
    resumed = runtime(game, LocalAdvisor(choose), journal, **_session_settings(journal.load_context("match")))
    resumed.step()
    assert queries[-1].context["objectives"] == {"priority": "victory"}
    game.state = replace(game.state, hp=41)
    resumed.step()
    assert queries[-1].context["objectives"] == params
    assert _session_settings()["objectives"]["locked_synergies"] == []


@pytest.mark.parametrize("ops", [[{"xp": 5}], [{"b": 3}, {"b": 1}], [{"rf": [2]}], [{"fight": True}],
                                 [{"swap": ["B1", "F1"]}], [{"reroll": "all"}]])
def test_controlled_step_one_transaction_only(journal, ops):
    game, advisor = Game(page="BOARD"), Advisor(ops, ops)
    run = runtime(game, advisor, journal, single_step=True)
    if ops == [{"xp": 5}]:
        assert run.step(expected_view=("BOARD", "1-2")).status == "verified"
        assert game.inputs == ops and game.state.level == 4
        assert len(journal.history("match", "1-2")) == 1
        assert json.loads(advisor.requests[0]["prompt"].splitlines()[-1])["context"]["single_step"]
    else:
        with pytest.raises(AdvisorError):
            run.step(expected_view=("BOARD", "1-2"))
        assert game.inputs == []
    with pytest.raises(AdvisorError):
        run.drive(max_plans=1)


@pytest.mark.parametrize("case", ["shop", "no_run", "settling", "mode", "stage", "pending", "swap", "series", "execute"])
def test_step_entry_borrows_original_match_without_advancing(tmp_path, monkeypatch, case):
    from dataclasses import asdict
    from types import SimpleNamespace
    from tasks.weekly import currency_wars as cw
    from tasks.weekly.currency_advisor import entry, executor
    from tasks.weekly.currency_advisor.match import Progress
    from tasks.weekly.currency_wars_ui import Page

    state = tmp_path / "db"
    monkeypatch.setattr(cw, "cfg", SimpleNamespace(currencywars_type="normal"))
    for key, val in dict(MODE="execute" if case == "execute" else "step", STATE=str(state), SCOPE="test",
                         MATCH="other" if case == "series" else "series", MAX_PLANS="12").items():
        monkeypatch.setenv("M7A_ADVISOR_" + key, val)
    saved = asdict(Progress("series", "series/child", "normal", "single", phase="playing", stage="1-2"))
    if case == "settling":
        saved.update(phase="settling", outcome=False)
    if case == "mode":
        saved.update(mode="overclock")
    game = Game(page="SHOP", allowed=("b",))
    with Ledger(state, "test") as db:
        if case != "no_run":
            db.save_run(saved)
        if case == "pending":
            tx = db.plan("series/child", "1-2", 1, {"b": 1}, game.state.facts())
            db.transition(tx, "attempted")
        if case == "swap":
            db.begin_swap({"match": "series/child"})
    advisor = Advisor([{"b": 3}])
    monkeypatch.setattr(entry, "SocketAdvisor", lambda path: advisor)
    monkeypatch.setattr(executor, "sleep", lambda seconds: None)
    monkeypatch.setattr(entry.adapter, "capture", lambda: SimpleNamespace(
        page=Page.SHOP, stage="2-1" if case == "stage" else "1-2"))
    monkeypatch.setattr(entry.adapter, "edge_backend", lambda **kwargs: game)
    if case == "shop":
        assert entry.run(PauseController(), Mock(), takeover=True)
        assert game.inputs == [{"b": 3}]
        assert [q["scene"] for q in advisor.requests] == ["shop_decision"]
    else:
        with pytest.raises(AdvisorError):
            entry.run(PauseController(), Mock(), takeover=True)
        assert not game.inputs and not advisor.requests
    with Ledger(state, "test") as db:
        assert db.load_run() == (None if case == "no_run" else saved)
        if case == "shop":
            assert db.history("series/child", "1-2")[0].status == "verified"
            assert not db.history("series", "1-2")


def test_low_hp_clears_shop_marks_in_delta(journal):
    game = Game(uncollected_columns=(3,))
    advisor = Advisor([], [])
    run = runtime(game, advisor, journal)
    run.step()
    game.state = replace(game.state, hp=40)
    run.step()
    first, second = [json.loads(m["prompt"].splitlines()[-1]) for m in advisor.requests]
    assert first["uncollected_columns"] == [3]
    assert second["delta"] and second["uncollected_columns"] is None


def test_swap_after_focus_replans_without_moving_when_roles_changed(journal):
    from tasks.weekly.currency_advisor.executor import Executor
    from tasks.weekly.currency_advisor.protocol import Advice, Op

    before = Game().state
    # 初始 SHOP 视角误把 B1 标成 FR，focus() 切回 BOARD 扫描后变为 F，禁止再把 B1 换到后台 R1。
    before_pieces = tuple(
        replace(p, roles="FR") if p.slot == "B1" else replace(p, slot="R1", roles="FR") if p.slot == "F1" else p
        for p in before.pieces
    )
    scanned_pieces = tuple(
        replace(p, roles="F") if p.slot == "B1" else replace(p, slot="R1", roles="FR") if p.slot == "F1" else p
        for p in before.pieces
    )
    before = replace(
        before, page="BOARD", shop=None,
        pieces=before_pieces,
        occupied=(("back", 1, 1, 0), ("bench", 1, 1, 0)),
        empty=("B2",),
    )
    scanned = replace(before, pieces=scanned_pieces)

    from tasks.weekly.currency_advisor.ports import MultiView

    class FocusedGame(Game, MultiView):
        def focus(self, op, state, check):
            return scanned

        def prepare_board(self, visit_shop=True):
            return False

    game = FocusedGame(page="BOARD", shop=None, pieces=scanned_pieces, empty=("B2",),
                       occupied=(("back", 1, 1, 0), ("bench", 1, 1, 0)))
    plan = Advice(0, 0, (Op("swap", ("B1", "R1")),))
    exec_ = Executor(game, journal, "match", lambda: None)
    result = exec_.run(plan, before, 1, physical=before)
    assert result.status == "replan"
    assert result.state == scanned
    assert not game.inputs
    history = journal.history("match", "1-2")
    assert len(history) == 1 and history[0].status == "rejected" and history[0].reason == "illegal_move"


@pytest.mark.parametrize("stage,allowed,hand_back", [("1-2", ("pick",), True), ("1-3", ("pick",), False),
                                                    ("1-2", (), False)])
def test_fight_preflight_delayed_hack(journal, stage, allowed, hand_back):
    from tasks.weekly.currency_advisor import ViewChanged
    from tasks.weekly.currency_advisor.executor import Executor

    game = Game(page="BOARD")
    before = game.state
    game.state = replace(before, stage=stage, page="HACK", choices=("芯片", "墨镜"), allowed=allowed)
    emit = Mock()
    with pytest.raises(StalePlan) as error:
        Executor(game, journal, "match", lambda: None, emit=emit)._step(Op("fight", True), before, 1, 0, 0)
    assert isinstance(error.value, ViewChanged) == hand_back
    assert not game.inputs and journal.pending() is None
    assert any("page" in call.kwargs.get("diagnosis", "") for call in emit.call_args_list)


def test_duplicate_deployment_checks_remaining_field_after_swap():
    state = board(page="BOARD", capacity=(1, 2), empty=("B2", "F2"),
                  pieces=(Piece("F1", "灵砂", 1, 0, "F"), Piece("B1", "灵砂", 2, 0, "F")))
    def move(code, dst):
        return parse_decision(dict(t=1, ms=0, rg=0, ops=[{code: ["B1", dst]}]), state, 1)
    with pytest.raises(InvalidPlan, match="同名"):
        validate(move("mv", "F2"), state, History())
    validate(move("swap", "F1"), state, History())


def test_r12_no_implicit_emblem_when_gear_count_misses_boots():
    state = board(inventory=("红钻",), pieces=(Piece("F3", "知更鸟", 1, 0, "F", equipment=("轮滑鞋",)),))
    plan = parse_decision(dict(t=1, ms=0, rg=0, ops=[{"eq": ["红钻", "F3"]}]), state, 1)
    with pytest.raises(InvalidPlan, match="可合成材料"):
        validate(plan, state, History())
    validate(plan, replace(state, pieces=(replace(state.pieces[0], equipment=()),)), History())


def test_r12_last_dispatch_change_replans_without_sale(journal):
    from tasks.weekly.currency_advisor import ViewChanged
    from tasks.weekly.currency_advisor.executor import Executor, DispatchChanged
    game = Game(page="BOARD", shop=None)
    game.dispatch = Mock(side_effect=DispatchChanged("画面变化"))
    with pytest.raises(ViewChanged):
        Executor(game, journal, "match", lambda: None)._step(Op("s", 1), game.state, 1, 0, 0)
    assert journal.pending() is None and not game.inputs
    assert journal.history("match", game.state.stage)[0].status == "rejected"


def test_r12_final_plan_budget_reaches_advisor():
    from tasks.weekly.currency_advisor.protocol import request
    state = board(stage="3-7", page="SHOP")
    req = request(state, turn=1, epoch=1, timeout=30, state={**state.public_facts(), "context": {"plans_left": 3}})
    assert "含本轮剩3份计划" in req["prompt"]


@pytest.mark.parametrize("op", [Op("s", 1), Op("swap", ("B1", "F1"))])
def test_changed_before_sale_or_first_swap_only_replans_without_input(journal, op):
    from tasks.weekly.currency_advisor import ViewChanged
    from tasks.weekly.currency_advisor.executor import Executor
    from tasks.weekly.currency_advisor.protocol import Advice

    game = Game(page="BOARD", shop=None)
    original = game.state
    game.state = replace(original, pieces=(replace(original.pieces[0], stars=2), original.pieces[1]))
    with pytest.raises(ViewChanged):
        Executor(game, journal, "match", lambda: None, wait=NOW).run(Advice(0, 0, (op,)), original, 1)
    assert not game.inputs and not journal.pending() and not journal.interrupted_swap()
    row, = journal.history("match", original.stage)
    assert (row.status, row.reason) == ("rejected", "precondition")


def test_recover_preflight_rejected_first_move_without_restoring_old_roster(journal):
    game = Game(page="BOARD", shop=None)
    game.restore = Mock(side_effect=AssertionError("未派发的第一步不应污染当前身份缓存"))
    before = game.state.facts()
    journal.begin_swap(dict(match="match", turn=1, before=before, stage=game.state.stage,
                            incoming="B1", outgoing="F1", spare="B2"))
    tx = journal.plan("match", game.state.stage, 1, {"mv": ["F1", "B2"]}, before)
    journal.transition(tx, "rejected", reason="precondition")
    assert runtime(game, Advisor(), journal).recover() == "no_effect"
    assert not game.inputs and not journal.interrupted_swap() and not journal.pending()


@pytest.mark.parametrize("code", ["xp", "rf"])
@pytest.mark.parametrize("fault", [None, "one_notice", "frozen", "wrong_amount", "wrong_state", "missing", "conflict", "no_digest"])
def test_bonus_needs_distinct_consecutive_receipts_and_stops_continuation(journal, code, fault):
    from tasks.weekly.currency_advisor.executor import Executor
    from tasks.weekly.currency_advisor.observation import PartialObservation
    from tasks.weekly.currency_advisor.protocol import Advice
    from tasks.weekly.currency_advisor.receipt_reader import reward_notice
    from tasks.weekly.currency_wars_ui import Label

    def cards(prefix):
        return tuple(Card(i, prefix + str(i), 1, 1) for i in range(1, 6))

    if code == "xp":
        game = Game(page="BOARD", shop=None, gold=35, level=6, exp=(36, 40), capacity=(6, 6), xp_cost=4)
        after = replace(game.state, gold=32, level=7, exp=(0, 52), capacity=(6, 7))
        op = Op("xp", 8)
        labels = ["节节高升"]
        if fault == "wrong_state":
            after = replace(after, capacity=(6, 6))
    else:
        game = Game(page="SHOP", shop=cards("旧"), gold=32, level=7, exp=(2, 52), free_refreshes=0)
        after = replace(game.state, gold=42, shop=cards("新"), pieces=(), shop_version="new")
        op = Op("rf", (14,))
        labels = ["不死狼", "委托已完成", "12"]
        if fault == "wrong_state":
            after = replace(after, shop=after.shop[1:])
    if fault == "conflict":
        after = replace(after, stage="3-1") if code == "xp" else replace(after, empty=("B1", "B2", "B3"))
    if fault == "wrong_amount":
        after = replace(after, gold=after.gold + 1)
    if fault == "missing":
        labels.pop()
    notice = reward_notice(Mock(labels=[Label(t, (0, 0)) for t in labels]), op)
    game.dispatch = lambda action, before, check: game.inputs.append(action.wire())
    game.read_receipt = Mock(side_effect=[PartialObservation(
        after, frame_digest={"frozen": "same", "no_digest": ""}.get(fault, str(i)), reward_bench=("B1",),
        reward_notice="" if fault == "one_notice" and i else notice) for i in range(3)])
    executor = Executor(game, journal, "match", lambda: None, wait=NOW)
    if fault:
        with pytest.raises(AdvisorError, match="回执不明"):
            executor.run(Advice(30, 0, (op,)), game.state, 1)
        assert journal.pending().status == "unknown"
    else:
        result = executor.run(Advice(30, 0, (op,)), game.state, 1)
        assert result.status == "replan" and result.spent == (4 if code == "xp" else 2)
        row, = journal.history("match", game.state.stage)
        assert row.status == "verified" and row.reason == "reward_reconciled"
        assert row.after == after.facts() and not journal.pending()
    assert game.inputs == [op.wire()]


@pytest.mark.parametrize("dst,reason", [("R1", "illegal_move"), ("F2", "部署人数"), ("F1", "target_occupied")])
def test_placement_correction_explains_occupied_capacity_and_roles(journal, dst, reason):
    from tasks.weekly.currency_advisor import PlacementRejected

    game = Game(page="BOARD", shop=None, empty=("F2", "R1"))
    plan = [{"mv": ["B1", dst]}]
    advisor = Advisor(plan, plan)
    with pytest.raises(PlacementRejected):
        runtime(game, advisor, journal).step()
    first, correction = (m["prompt"] for m in advisor.requests)
    assert "满编1/1" in first and "备席未确认空位" in first
    assert "roles=F" in correction and "B1→" + dst in correction and reason in correction
    assert not game.inputs and not journal.pending()


def test_strategy_context_tracks_field_and_recent_hp_even_after_small_recovery(journal, tmp_path):
    from tasks.weekly.currency_advisor.context import board_context
    from tasks.weekly.currency_advisor.knowledge import retrieve
    from tasks.weekly.currency_advisor.perception import KnowledgeBase

    events = tmp_path / "a.md"
    events.write_text("- **愈挫愈烈**（品质2）：强化反击王。\n- **OOTD•金**（品质2）：全队不同装备。\n"
                      "- **丁**（前）[甲/乙]｜技能：不应转发全文。\n", encoding="utf-8")
    choices = tmp_path / "b.md"
    choices.write_text("## 其他\n可选。\n", encoding="utf-8")
    kb = KnowledgeBase.load(events, choices)
    state = board(page="BOARD", shop=None, occupied=(("front", 1, 1, 0), ("bench", 1, 1, 0)))
    context = {}
    for stage, hp in (("1-7", 80), ("1-8", 56), ("1-9", 58), ("2-1", 24), ("2-2", 1), ("2-5", 3)):
        state = replace(state, stage=stage, hp=hp)
        context.update(board_context(state, context, set()))
    assert [h["delta"] for h in context["hp_history"]] == [2, -34, -23, 2]
    assert context["summary"]["field"] == [["F1", "丙", 1, 0]]
    assert "hp_history" not in board_context(state, context, set())
    game = Game(page="CHOICE", shop=None, pieces=(), allowed=("pick",), choices=("愈挫愈烈", "0OTD·金"),
                choice_kind="请选择投资策略", hp=None)
    advisor = Advisor([])
    run = runtime(game, advisor, journal, kb=kb)
    run.remember(**context)
    run.step()
    header, data = advisor.requests[0]["prompt"].splitlines()
    facts = json.loads(data)
    assert "核对各项触发条件" in header
    assert facts["knowledge"] == {"愈挫愈烈": "强化反击王。", "OOTD·金": "全队不同装备。"}
    assert facts["context"]["summary"]["field"] == context["summary"]["field"]
    assert retrieve(kb, replace(state, inventory=("愈挫愈烈",)))[0] == {"丁": "羁绊：甲/乙"}


def test_prep_budget_and_survival_context_reach_advisor_and_safe_stats(journal):
    game = Game(page="BOARD", stage="2-5", hp=3, gold=44, shop=None,
                occupied=(("front", 1, 1, 0), ("bench", 1, 1, 0)))
    logs = []
    advisor = Advisor([])
    run = runtime(game, advisor, journal, emit=Stats(logs.append))
    run.session.plans_left = 5
    run.step()
    prompt = advisor.requests[0]["prompt"]
    assert "含本轮剩5份计划" in prompt and "本轮生命3，余额44" in prompt and "满编不代表战力足够" in prompt
    event, = [row for row in map(json.loads, logs) if row["event"] == "valid"]
    assert (event["ms"], event["rg"], event["op_count"], event["op"]) == (10, 0, 0, "none")
    assert all("丙" not in line and "丁" not in line for line in logs)


@pytest.mark.parametrize("fault", ["live", "restart", "no_log", "wrong_turn", "one_notice", "changed_card",
                                   "same_frame", "wrong_environment", "bench_changed", "wrong_amount", "missing_name"])
def test_secondhand_refresh_reward_requires_independent_evidence(journal, fault):
    from tasks.weekly.currency_advisor.executor import Executor
    from tasks.weekly.currency_advisor.observation import PartialObservation
    from tasks.weekly.currency_advisor.protocol import Advice
    from tasks.weekly.currency_advisor.receipt_reader import reward_notice
    from tasks.weekly.currency_wars_ui import Label

    def cards(prefix):
        return tuple(Card(i, prefix + str(i), 1, 1) for i in range(1, 6))

    game = Game(page="SHOP", stage="3-4", shop=cards("旧"), gold=25, level=9, exp=(4, 84), free_refreshes=0)
    after = replace(game.state, gold=53, shop=cards("新"), shop_version="new")
    op = Op("rf", (8, "翡翠"))
    journal.save_run(dict(phase="playing", stage="3-4", series="series", match="match"))
    choice = {"choice_kind": "投资环境", "choices": ["其他" if fault == "wrong_environment" else "二手市场"]}
    first = journal.plan("match", "choice", 1, {"pick": 1}, choice)
    journal.transition(first, "attempted")
    journal.transition(first, "verified", after={"page": "BOARD"})
    live = fault in ("live", "missing_name", "wrong_amount")
    labels = ["备战阶段", "3-4", "刷新", "30", "53", "Lv.9", "4/84", "收起"]
    if fault != "missing_name":
        labels.append("二手市场")
    notice = reward_notice(Mock(labels=[Label(t, (0, 0)) for t in labels]), op)
    if not live:
        tx = journal.plan("match", "3-4", 2, op.wire(), game.state.facts())
        journal.transition(tx, "attempted")
        journal.transition(tx, "unknown", after=after.facts())
        log_dir = journal.path.parent.parent / "logs" / "series"
        log_dir.mkdir(parents=True)
        def event(status):
            return json.dumps(dict(event="action", op="rf", turn=3 if fault == "wrong_turn" else 2,
                                   tx=tx, status=status, stage="3-4", page="SHOP"), separators=(",", ":"))
        lines = [event("attempted"), '{"event":"input","op":"rf","status":"sent"}',
                 "2026-12-30 08:58:17,188 OCR识别结果: " + repr(labels)]
        if fault != "one_notice":
            lines.append("2026-12-30 08:58:18,356 OCR识别结果: " + repr(labels + ["图例"]))
        lines.append(event("unknown"))
        if fault != "no_log":
            (log_dir / f"attempt_tx{tx}_recovery.log").write_text("\n".join(lines), encoding="utf-8")
    if fault == "changed_card":
        after = replace(after, shop=cards("另一店"))
    if fault == "wrong_amount":
        after = replace(after, gold=52)
    game.read_receipt = Mock(side_effect=[PartialObservation(
        after, frame_digest="frozen" if fault == "same_frame" else str(i),
        reward_bench=("B2",) if fault == "bench_changed" else ("B1",),
        reward_notice=notice if live else "") for i in range(3)])
    if live:
        executor = Executor(game, journal, "match", lambda: None, wait=NOW)
        if fault == "live":
            result = executor.run(Advice(16, 0, (op,)), game.state, 2)
            assert result.reason == "reward_reconciled" and result.spent == 2
        else:
            with pytest.raises(AdvisorError, match="回执不明"):
                executor.run(Advice(16, 0, (op,)), game.state, 2)
        assert game.inputs == [op.wire()]
    else:
        status = runtime(game, Advisor(), journal).recover()
        assert status == ("verified" if fault == "restart" else "unknown")
        assert not game.inputs
    assert bool(journal.pending()) == (fault not in ("live", "restart"))


@pytest.mark.parametrize("case", ["online", "return_one", "return_zero", "resume", "crash",
                                  "wrong_gear", "wrong_item", "wrong_portrait", "changed_gold", "other_slot"])
def test_swap_named_gear_underread_through_compensation(journal, case):
    old = Piece("F4", "花火", 2, 0, "F", equipment=("折叠小刀",), cost=2, portrait="ab"*32)
    new = Piece("B1", "椒丘", 1, 0, "FR", cost=3, portrait="cd"*32)
    game = Game(stage="3-7", page="BOARD", shop=None, pieces=(old, new), empty=("B2",),
                occupied=(("front", 4, 2, 0), ("bench", 1, 1, 0)))
    original = game.state
    moved = replace(old, slot="B2", gear=1)
    mid = replace(original, pieces=(new, moved), capacity=(0, 1), empty=("F4",),
                  occupied=(("bench", 1, 1, 0), ("bench", 2, 2, 1)))

    def dispatch(op, before, check):
        check()
        if op.arg == ("B1", "F4") and case != "online":
            raise NotSent("模拟第二步未派发")
        game.inputs.append(op.wire())
        if op.arg == ("F4", "B2"):
            game.state = mid
        elif op.arg == ("B1", "F4"):
            game.state = replace(mid, capacity=(1, 1), empty=("B1",), pieces=(replace(new, slot="F4"), moved),
                                 occupied=(("front", 4, 1, 0), ("bench", 2, 2, 1)))
        else:
            assert op.arg == ("B2", "F4")
            back = replace(old, gear={"return_one": 1, "wrong_gear": 2}.get(case, 0))
            if case == "wrong_item":
                back = replace(back, equipment=("量产型装甲",))
            if case == "wrong_portrait":
                back = replace(back, portrait="ef"*32)
            game.state = replace(original, pieces=(back, new), gold=9 if case == "changed_gold" else original.gold,
                                 occupied=(("front", 4, 2, back.gear), ("bench", 1, 1, int(case == "other_slot"))))
            if case == "crash":
                raise RuntimeError("补偿中断")

    game.dispatch = dispatch
    run = runtime(game, Advisor([{"swap": ["B1", "F4"]}]), journal)
    if case in ("resume", "crash"):
        journal.begin_swap(dict(match="match", stage="3-7", turn=7, before=original.facts(),
                                incoming="B1", outgoing="F4", spare="B2"))
        tx = journal.plan("match", "3-7", 7, {"mv": ["F4", "B2"]}, original.facts())
        journal.transition(tx, "attempted")
        journal.transition(tx, "verified", after=mid.facts())
        game.state = mid
        if case == "crash":
            with pytest.raises(RuntimeError, match="补偿中断"):
                run.recover(rollback_swap=True)
            assert run.recover(rollback_swap=True) == "no_effect"
        else:
            assert run.recover(rollback_swap=True) == "rolled_back"
        assert game.inputs == [{"mv": ["B2", "F4"]}]
    elif case in ("online", "return_zero", "return_one"):
        assert run.step().status == ("verified" if case == "online" else "rolled_back")
        assert game.inputs == [{"mv": ["F4", "B2"]}, {"mv": ["B1" if case == "online" else "B2", "F4"]}]
    else:
        with pytest.raises(AdvisorError, match="回执不明"):
            run.step()
        assert journal.pending() and journal.interrupted_swap()
        return
    assert not journal.pending() and not journal.interrupted_swap()


@pytest.mark.parametrize("x,count", [(1844, 5), (1460, 5), (1460, 4), (1320, 5)])
def test_restore_swap_toolbar_reorders_without_changing_stock(journal, x, count):
    from PIL import Image
    from tasks.weekly.currency_advisor import edge_items
    from tasks.weekly.currency_advisor.edge_perception import Frame
    from tasks.weekly.currency_wars_ui import Label, Page

    def toolbar(cx, charges):
        image = Image.new("RGB", (1920, 1080), (41, 43, 83))
        with Image.open("assets/images/screen/currency_wars/s2_wrench.png") as icon:
            image.paste(icon.convert("RGB"), (cx - icon.width // 2, 163 - icon.height // 2))
        frame = Frame(image, (Label(str(charges), (cx + 25, 185)),))
        frame.__dict__["page"] = Page.BOARD
        return edge_items._tools(frame)

    def stock(tools):
        return dict(inventory=tuple(tools), tools=tuple((k, v[2]) for k, v in tools.items()),
                    tool_details=tuple((k, v[0]) for k, v in tools.items()))

    original = board(page="BOARD", shop=None, empty=("B2",),
                     occupied=(("front", 1, 1, 0), ("bench", 1, 1, 0), ("bench", 8, None, 0)),
                     **stock(toolbar(1844, 5)))
    assert original.tools == (("拆装扳手", 5),)
    journal.begin_swap(dict(match="match", stage="1-2", turn=7, incoming="B1", outgoing="F1",
                            spare="B2", before=original.facts()))
    tx = journal.plan("match", "1-2", 7, {"mv": ["F1", "B2"]}, original.facts())
    journal.transition(tx, "attempted")
    mid = replace(original, capacity=(0, 1), empty=("F1",),
                  occupied=(("bench", 1, 1, 0), ("bench", 2, 1, 0), ("bench", 8, None, 0)),
                  pieces=(original.pieces[1], replace(original.pieces[0], slot="B2")))
    journal.transition(tx, "verified", after=mid.facts())
    game = Game()
    visible = toolbar(x, count)
    if x != 1320:
        assert visible["拆装扳手"][1] == (x, 163)
    game.state = replace(mid, **stock(visible))
    events = []
    run = runtime(game, Advisor([]), journal, emit=lambda name, **fields: events.append((name, fields)))
    result = run.recover(rollback_swap=True)
    if x == 1320 or count != 5:
        assert result == "unknown" and journal.interrupted_swap() and not game.inputs
        assert any(name == "swap_recovery" and fields["trigger"] == "receipt"
                   and "tools" in fields["diagnosis"] for name, fields in events)
    else:
        assert result == "rolled_back" and not journal.interrupted_swap()
        assert game.inputs == [{"mv": ["B2", "F1"]}]
