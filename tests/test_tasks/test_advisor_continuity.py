"""v4-live-07 的离线回归。仅使用模拟盘面和独立账本。"""

from dataclasses import replace
from itertools import count
import json

import numpy as np
import pytest

from tasks.weekly.currency_advisor.adapter import _same_snapshot
from tasks.weekly.currency_advisor.context import board_context
from tasks.weekly.currency_advisor.edge_items import receipt
from tasks.weekly.currency_advisor.executor import Wait
from tasks.weekly.currency_advisor.ledger import Ledger
from tasks.weekly.currency_advisor.observation import PartialObservation
from tasks.weekly.currency_advisor.protocol import Op
from tasks.weekly.currency_advisor.scan_cache import ScanCache
from tasks.weekly.currency_advisor.snapshot import Piece
from tests.test_tasks.test_advisor_runtime import Advisor, Game, board, runtime


@pytest.fixture
def db(tmp_path):
    with Ledger(tmp_path / "state", "instance") as journal:
        yield journal


def payload(advisor, index=-1):
    return json.loads(advisor.requests[index]["prompt"].splitlines()[-1])


def test_incomplete_bench_preserves_recent_loss_and_never_invents_drop():
    state = board(page="BOARD", shop=None, occupied=(("front", 1, 1, 0), ("bench", 1, 1, 0),
                                                   ("bench", 2, None, 0)), empty=("B3",))
    context = {}
    for stage, hp in (("3-5", 29), ("3-6", 1), ("3-7", 3)):
        state = replace(state, stage=stage, hp=hp)
        context.update(board_context(state, context, set()))
    assert context["summary"]["incomplete"] == ["B2"]
    assert context["summary"]["field"] == [["F1", "丙", 1, 0]]
    assert [r["delta"] for r in context["hp_history"]] == [-28, 2]
    resolved = replace(state, pieces=state.pieces + (Piece("B2", "新识别", 1, 0, "F", cost=5),))
    assert "drops" not in board_context(resolved, context, set())
    assert board_context(replace(state, stage="3-8", hp=None), context, set())["hp_delta"] is None


def test_incremental_slots_context_and_takeover(db):
    units = tuple(Piece(f"B{i}", str(i), 1, 0, "F", cost=4) for i in range(1, 9))
    game = Game(pieces=units, page="BOARD", shop=None, empty=())
    advisor = Advisor([], [], [], [])
    run = runtime(game, advisor, db)
    run.remember(memo="既有目标", investments=["投资"], halo={"target": "甲"})
    run.session.plans_left = 8
    game.state = replace(game.state, occupied=tuple(("bench", i, 1, 0) for i in range(1, 9)))
    run.step()
    run.session.plans_left = 7
    game.state = replace(game.state, pieces=units[1:])
    run.step()
    delta = payload(advisor)
    assert delta["context_patch"] == {"plans_left": 7}
    assert delta["piece_patch"] == {"B1": None} and delta["occupied"] == [["bench", 1, 1, 0]]
    assert "context" not in delta and "pieces" not in delta and "既有目标" not in advisor.requests[-1]["prompt"]
    assert len(advisor.requests[-1]["prompt"]) < len(advisor.requests[0]["prompt"])
    game.state = replace(game.state, pieces=(replace(units[0], name="新"), *units[1:]))
    run.step()
    assert payload(advisor)["piece_patch"]["B1"]["name"] == "新"
    assert payload(advisor)["occupied"] is None
    run.invalidate()
    run.step()
    assert len(payload(advisor)["pieces"]) == 8 and "delta" not in payload(advisor)


def test_refresh_target_survives_restart_without_replaying(db):
    game = Game()
    result = runtime(game, Advisor([{"rf": [1, "甲"]}]), db).step()
    assert result.status == "replan" and result.reason == "refresh_target_visible"
    advisor = Advisor([], [])
    run = runtime(game, advisor, db)
    run.step()
    replan = payload(advisor)["context"]["replan"]
    assert replan["spent"] == 0 and replan["op"] == {"rf": [1, "甲"]}
    assert not game.inputs
    game.state = replace(game.state, stage="1-3")
    run.step()
    assert "replan" not in payload(advisor).get("context", {})


@pytest.mark.parametrize("stage,gold,requests", [("3-7", 34, 2), ("3-7", 0, 1), ("3-6", 17, 1)])
def test_terminal_review_once_before_any_input(db, stage, gold, requests):
    game = Game(stage=stage, gold=gold, page="BOARD", shop=None, allowed=("fight", "xp"))
    advisor = Advisor([{"fight": True}], [{"fight": True}])
    run = runtime(game, advisor, db)
    turn, plan = run.session.decide(game.state, run._lease(20))
    assert len(advisor.requests) == requests and turn == advisor.requests[-1]["turn"]
    assert plan.ops == (Op("fight", True),) and not game.inputs
    if requests == 2:
        assert "终战尚余34金" in advisor.requests[1]["prompt"]


@pytest.mark.parametrize("fault", ["same", "frozen", "charge", "missing", "stage", "unknown", "other_tool"])
def test_reforge_recovery_needs_fresh_stock_and_charges(db, fault):
    game = Game(page="BOARD", stage="3-1", shop=None, inventory=("星航履", "冶金炉"), tools=(("冶金炉", 2),),
                tool_details=(("冶金炉", "冶金炉"),), bag_space=11)
    tx = db.plan("match", "3-1", 1, {"use": ["冶金炉", "星航履"]}, game.state.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "unknown")
    change = {"charge": dict(tools=(("冶金炉", 1),)), "missing": dict(inventory=("冶金炉",)),
              "stage": dict(stage="3-2"), "unknown": dict(bag_space=None), "other_tool": dict(tool_details=())}
    game.state = replace(game.state, **change.get(fault, {}))
    frames = count()
    game.read_receipt = lambda op, before: PartialObservation(game.state,
        frame_digest="x" if fault == "frozen" else str(next(frames)))
    game.verify = receipt
    result = runtime(game, Advisor(), db).recover()
    assert result == ("no_effect" if fault == "same" else "unknown")
    assert (db.pending() is None) == (fault == "same")
    assert not game.inputs


def test_same_count_equipment_replacement_never_passes_preflight():
    p = Piece("F1", "甲", 1, 1, "F", equipment=("甲装",))
    old = board(pieces=(p,))
    assert not _same_snapshot(old, replace(old, pieces=(replace(p, equipment=("乙装",)),)))
    assert not _same_snapshot(old, replace(old, occupied=(("bench", 2, None, None),)))


@pytest.mark.parametrize("fault", ["same", "replace", "role", "stars", "unknown", "dispatch", "refresh", "rebind"])
def test_equipped_cache_requires_fresh_icon_and_is_memory_only(fault):
    from types import SimpleNamespace
    cache = ScanCache()
    slot = SimpleNamespace(point=(600, 410))
    tile = np.random.default_rng(7).integers(0, 255, (34, 152, 3), dtype=np.uint8)
    frame = SimpleNamespace(stage="3-7", page=SimpleNamespace(name="BOARD"), crop=lambda area: tile,
                            card_role=lambda _: (fault != "role", False), card_cost=lambda _: 4,
                            card_equipment=lambda _: None if fault == "unknown" else 1)
    unit = Piece("F1", "甲", 1, 1, "F", equipment=("星航履",), cost=4, portrait="abcd")
    cache.remember_equipped(frame, slot, unit)
    cache.update("3-7", "BOARD", {"F1": (unit, None)}, set())
    assert "星航履" not in str(cache.data)
    if fault == "replace":
        tile[:, 60:90] = 0
    elif fault == "dispatch":
        cache.forget_equipment(Op("eq", ("装备", "F1")))
    elif fault == "refresh":
        cache.forget_equipment(Op("rf", (1,)))
    elif fault == "rebind":
        cache.bind(cache.data, None)
    hit = cache.lookup(frame, slot, "F1", "abcd", 2 if fault == "stars" else 1)
    assert hit == (unit if fault in ("same", "refresh") else None)


def test_no_effect_is_scoped_to_the_same_item_target_and_inventory(db):
    from tasks.weekly.currency_advisor import InvalidPlan
    from tasks.weekly.currency_advisor.planner import History, validate
    from tasks.weekly.currency_advisor.protocol import Advice

    state = board(inventory=("星航履",), page="BOARD", shop=None)
    op = Op("eq", ("星航履", "F1"))
    plan = Advice(0, 0, (op,))
    tx = db.plan("match", state.stage, 1, op.wire(), state.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "no_effect", after=state.facts(), reason="eq_values_unchanged")
    history = History.read(db.history("match", state.stage))
    with pytest.raises(InvalidPlan, match="未生效"):
        validate(plan, state, history)
    validate(plan, replace(state, inventory=("星航履", "光能电池")), history)
    validate(plan, replace(state, pieces=(replace(state.pieces[0], stars=2),)), history)


def test_rejected_target_before_drag_never_creates_pending(db, monkeypatch):
    from tasks.weekly.currency_advisor import ViewChanged
    from tasks.weekly.currency_advisor.adapter import EdgeBackend, Interaction
    from tests.test_tasks.test_advisor_edge import Screen

    screen = Screen()
    screen.items = ["星航履"]
    monkeypatch.setattr("tasks.weekly.currency_advisor.detail.sleep", lambda _: None)
    monkeypatch.setattr("tasks.weekly.currency_advisor.adapter.sleep", lambda _: None)
    original = Interaction.ensure_target

    def changed(self, frame, key, before):
        screen.worn["甲"].append("另一件")
        return original(self, frame, key, before)

    monkeypatch.setattr(Interaction, "ensure_target", changed)
    run = runtime(EdgeBackend(screen, lambda: screen), Advisor([{"eq": ["星航履", "F1"]}]), db)
    with pytest.raises(ViewChanged):
        run.step()
    record, = db.history("match", screen.stage)
    assert (record.status, record.reason) == ("rejected", "not_sent")
    assert not db.pending() and screen.items == ["星航履"]
    assert db.load_context("match")["replan"]["goals"] == ["eq"]


def test_predispatch_unstable_frame_raises_dispatch_changed_without_input(monkeypatch):
    from tasks.weekly.currency_advisor import UnstableFrame
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.executor import DispatchChanged, NotSent
    from tasks.weekly.currency_advisor.protocol import Op
    from tests.test_tasks.test_advisor_edge import Screen

    screen = Screen()
    screen.items = ["星航履"]
    monkeypatch.setattr("tasks.weekly.currency_advisor.detail.sleep", lambda _: None)
    monkeypatch.setattr("tasks.weekly.currency_advisor.adapter.sleep", lambda _: None)

    backend = EdgeBackend(screen, lambda: screen)
    before = backend.read()
    guard = backend.bindings["eq"].send

    def unstable_decode(frame):
        raise UnstableFrame("预检帧瞬时不可读")

    monkeypatch.setattr(backend.reader, "decode", unstable_decode)
    with pytest.raises(NotSent) as caught:
        guard(Op("eq", ("星航履", "F1")), before, lambda: None)
    assert isinstance(caught.value, DispatchChanged)
    assert "eq" not in [e[0] if isinstance(e, tuple) else e for e in screen.events]


def test_no_cached_gear_on_conflict_or_total_loss():
    from tasks.weekly.currency_advisor.adapter import _settle_piece_gear

    def sample(gear):
        return board(pieces=(Piece("F1", "甲", 1, gear, "F", equipment=("星航履",)),),
                     occupied=(("front", 1, 1, gear),))

    for values in ((None, None, None), (1, 1, 2)):
        states = [sample(v) for v in values]
        assert _settle_piece_gear(states) == states
    assert _settle_piece_gear([sample(1), sample(None), sample(1)]) == [sample(1)] * 3


def test_full_bench_orbs_only_deferred_for_advisor(db):
    from types import SimpleNamespace
    from tasks.weekly.currency_advisor.edge_match import EdgeMatch
    from tasks.weekly.currency_wars_ui import Page

    driver = EdgeMatch(SimpleNamespace(deadline=100))
    driver.blocked_orbs = {}
    frame = SimpleNamespace(stage="3-7", page=Page.BOARD, reward_orbs=lambda: ((100, 200),),
                            bench_slots=lambda: (SimpleNamespace(occupied=True, blocked=False),))
    assert driver._gather(frame) is frame
    assert not driver.rewards_pending(frame)
    run = runtime(Game(), Advisor(), db)
    run.session.blocked_orb_stage = frame.stage
    assert "pending_orbs" in run.session._context(board(stage="3-7"))
    assert "pending_orbs" not in run.session._context(board(stage="3-6"))
    frame.bench_slots = lambda: (SimpleNamespace(occupied=False, blocked=False),)
    assert driver.rewards_pending(frame)


def test_equipped_rescan_checks_only_changed_slot(db, monkeypatch):
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tests.test_tasks.test_advisor_edge import Screen, CELLS

    screen = Screen()
    screen.worn["甲"] = ["星航履"]
    screen.card_role = lambda slot: (True, False)
    icons = np.random.default_rng(20).integers(0, 255, (34, 152, 3), dtype=np.uint8)
    crop = screen.crop
    screen.crop = lambda area: icons if area == (424, 566, 576, 600) else crop(area)
    monkeypatch.setattr("tasks.weekly.currency_advisor.detail.sleep", lambda _: None)
    monkeypatch.setattr("tasks.weekly.currency_advisor.adapter.sleep", lambda _: None)
    backend = EdgeBackend(screen, lambda: screen)
    runtime(backend, Advisor(), db)
    backend.prepare(lambda: None)
    assert len(screen.events) == 4
    screen.events.clear()
    backend.prepare(lambda: None)
    assert not screen.events
    icons[:, 65:82] = 0
    screen.worn["甲"] = ["反重力皮靴"]
    backend.prepare(lambda: None)
    assert len(screen.events) == 2 and screen.events[0] == CELLS["F1"]
    assert backend.roster.entries["F1"][0].equipment == ("反重力皮靴",)


@pytest.mark.parametrize("states,expected", [(("visible",), False), (("hidden", "visible"), True),
                                              (("hidden",) * 7, None), (("unknown",), None)])
def test_slow_park_rechecks_visibility_without_game_input(monkeypatch, states, expected):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor import AdvisorError, edge_input

    calls = []
    answers = iter(states)

    def send(command, args):
        calls.append(command)
        if command == "Runtime.evaluate":
            return {"result": {"value": next(answers)}}
        if command == "Page.getLayoutMetrics":
            return {"cssVisualViewport": dict(clientWidth=1920, clientHeight=1080, scale=1, offsetX=0, offsetY=0)}
        assert command == "Page.bringToFront"

    monkeypatch.setattr(edge_input.time, "sleep", lambda seconds: None)
    osascript_calls = []
    monkeypatch.setattr(edge_input.subprocess, "run",
                        lambda args, **kw: osascript_calls.append((args, kw)) or SimpleNamespace(returncode=0))
    device = edge_input.CdpInput(SimpleNamespace(execute_cdp_cmd=send), Mock())
    if expected is None:
        with pytest.raises(AdvisorError):
            device.recover_hidden_tab(lambda: None)
    else:
        assert device.recover_hidden_tab(lambda: None) is expected
    assert calls.count("Page.bringToFront") == int(states[0] == "hidden")
    assert ("Page.getLayoutMetrics" in calls) is (expected is True)


def test_hidden_recovery_activates_macos_window_only_after_bring_to_front_fails(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor import edge_input

    monkeypatch.setattr(edge_input.sys, "platform", "darwin")
    monkeypatch.setattr(edge_input.time, "sleep", lambda seconds: None)
    states = iter(("hidden", "hidden", "hidden", "hidden", "visible"))
    calls, runs = [], []

    def send(command, args):
        calls.append(command)
        if command == "Runtime.evaluate":
            return {"result": {"value": next(states)}}
        if command == "Page.getLayoutMetrics":
            return {"cssVisualViewport": dict(clientWidth=1920, clientHeight=1080, scale=1, offsetX=0, offsetY=0)}
        assert command == "Page.bringToFront"

    def fake_run(args, **kw):
        runs.append((args, kw))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(edge_input.subprocess, "run", fake_run)
    device = edge_input.CdpInput(SimpleNamespace(execute_cdp_cmd=send), Mock())
    assert device.recover_hidden_tab(lambda: None) is True
    assert calls.count("Page.bringToFront") == 1
    assert len(runs) == 1 and runs[0][0][0] == "osascript" and runs[0][1].get("timeout")
    assert runs[0][1].get("shell") is None
    assert "Microsoft Edge" in runs[0][0][-1]
    assert "https://sr.mihoyo.com/" in runs[0][0][-1]
    assert "miniaturized of every window" not in runs[0][0][-1]
    assert "ambiguous game window" in runs[0][0][-1]


def test_hidden_recovery_non_macos_does_not_invoke_osascript(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor import AdvisorError, edge_input

    monkeypatch.setattr(edge_input.sys, "platform", "linux")
    monkeypatch.setattr(edge_input.time, "sleep", lambda seconds: None)
    states = iter(("hidden",) * 7)
    monkeypatch.setattr(edge_input.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("non-macOS must not call osascript")))

    def send(command, args):
        if command == "Runtime.evaluate":
            return {"result": {"value": next(states)}}
        return {}

    device = edge_input.CdpInput(SimpleNamespace(execute_cdp_cmd=send), Mock())
    with pytest.raises(AdvisorError, match="Edge 游戏标签仍处于后台"):
        device.recover_hidden_tab(lambda: None)


def test_terminal_second_opinion_can_change_plan_and_clear_old_replan(db):
    advisor = Advisor([{"fight": True}], [{"rf": [1, "甲"]}], [])
    game = Game(stage="3-7", gold=34)
    run = runtime(game, advisor, db)
    assert run.step().reason == "refresh_target_visible"
    assert not game.inputs and len(advisor.requests) == 2
    assert run.step().status == "skipped"
    assert payload(advisor)["delta"]
    assert payload(advisor)["context"]["replan"]["op"] == {"rf": [1, "甲"]}
    assert db.load_context("match").get("replan") is None


def test_delta_clears_stale_context_fields(db):
    game = Game(page="BOARD", shop=None)
    advisor = Advisor([], [])
    run = runtime(game, advisor, db)
    run.remember(investments=["甲"], memo="记忆")
    run.session.blocked_orb_stage = game.state.stage
    run.step()
    run.session.blocked_orb_stage = None
    game.state = replace(game.state, gold=0)
    run.step()
    assert payload(advisor)["context_patch"] == {"pending_orbs": None}
    assert payload(advisor)["gold"] == 0


@pytest.mark.parametrize("ambiguous", [False, True])
def test_equipped_noise_checks_uniqueness_and_keeps_original_anchor(ambiguous):
    from types import SimpleNamespace
    slot = SimpleNamespace(point=(600, 410))
    icons = np.random.default_rng(99).integers(0, 255, (34, 152, 3), dtype=np.uint8)
    frame = SimpleNamespace(stage="2-7", page=SimpleNamespace(name="BOARD"), crop=lambda area: icons,
                            card_cost=lambda _: 4, card_role=lambda _: (True, False), card_equipment=lambda _: 1)
    cache = ScanCache()
    unit = Piece("F1", "甲", 1, 1, "F", equipment=("星航履",), cost=4, portrait="ab" * 32)
    cache.remember_equipped(frame, slot, unit)
    entries = {"F1": (unit, None)}
    if ambiguous:
        entries["B1"] = (replace(unit, slot="B1", gear=0, equipment=()), None)
    cache.update("2-7", "BOARD", entries, set())
    noisy = "54" * 2 + "ab" * 30
    result = cache.lookup(frame, slot, "F1", noisy, 1)
    if ambiguous:
        assert result is None
    else:
        assert result.portrait == noisy
        cache.update("2-7", "BOARD", {"F1": (result, None)}, {"F1"})
        assert cache.lookup(frame, slot, "F1", "54" * 4 + "ab" * 28, 1) is None


def test_budget_interrupt_carries_remaining_goals_and_stalls_safely(db):
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor import AdvisorError
    from tests.test_tasks.test_advisor_match import BOARD, Game as MatchGame

    run = runtime(Game(gold=5), Advisor([{"xp": 6}, {"rf": [2]}]), db)
    result = run.step()
    assert result.status == "budget"
    saved = db.load_context("match")["replan"]
    assert saved["remaining_goals"] == ["rf"] and saved["spent"] == 4 and saved["gold"] == 1
    game = MatchGame()
    game.view = BOARD
    game.prepare_board = lambda visit_shop: False
    stub = Mock()
    stub.session.context = {"goal": "保血"}
    stub.step.return_value = replace(result, state=game.read(), spent=0)
    with pytest.raises(AdvisorError, match="连续多次没有进展"):
        game.flow(db, kind="resume")._play(stub)
    assert stub.step.call_count == 6


def test_terminal_hp_delta_is_not_duplicated_on_wire(db):
    run = runtime(Game(), Advisor(), db)
    loss = {"from": "3-5", "to": "3-6", "delta": -28}
    gain = {"from": "3-6", "to": "3-7", "delta": 2}
    run.remember(hp_history=[loss, gain], hp_delta=gain)
    facts, _, _ = run.session._compose(board(stage="3-7"), "", "prep_plan")
    assert facts["context"]["hp_history"] == [loss] and facts["context"]["hp_delta"] == gain
    assert run.session.context["hp_history"] == [loss, gain]


def test_unchanged_reforge_is_not_repeated_after_recovery(db):
    from tasks.weekly.currency_advisor import InvalidPlan
    from tasks.weekly.currency_advisor.planner import History, validate
    from tasks.weekly.currency_advisor.protocol import Advice

    state = board(inventory=("星航履", "冶金炉"), page="BOARD", shop=None, tools=(("冶金炉", 4),))
    op = Op("use", ("冶金炉", "星航履"))
    tx = db.plan("match", state.stage, 1, op.wire(), state.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "no_effect", after=state.facts(), reason="recover")
    history = History.read(db.history("match", state.stage))
    plan = Advice(0, 0, (op,))
    with pytest.raises(InvalidPlan, match="重铸未生效"):
        validate(plan, state, history)
    validate(plan, replace(state, tools=(("冶金炉", 3),)), history)
