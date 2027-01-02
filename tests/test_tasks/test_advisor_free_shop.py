"""live-12 加油站、终局回访及回执，全程使用隔离账本和模拟界面。"""
from dataclasses import replace
from itertools import count
from types import SimpleNamespace

from PIL import Image
import pytest

from tasks.weekly import currency_wars_ui as ui
from tasks.weekly.currency_advisor import AdvisorError, InvalidPlan, adapter, economy
from tasks.weekly.currency_advisor.edge_perception import Frame
from tasks.weekly.currency_advisor.executor import Executor, Wait, recover
from tasks.weekly.currency_advisor.planner import History, validate
from tasks.weekly.currency_advisor.protocol import Advice, Op, request
from tasks.weekly.currency_advisor.snapshot import Card, Piece
from tests.test_tasks.test_advisor_edge import Screen
from tests.test_tasks.test_advisor_runtime import Advisor, Game, board, journal, runtime

NOW = Wait(0, 0, 4)
ROLL = Op("rf", (1, "翡翠"))


@pytest.mark.parametrize("labels,price,n,bare", [
    (["免费刷新"], 0, None, True), (["免费刷新", "21"], 0, None, True),
    (["免费刷新", "还剩3次"], 0, 3, False), (["免费刷新", "2次"], 0, 2, False),
    (["免费刷新（2次）"], 0, 2, False), (["免费刷新还剩0次"], None, 0, False),
    (["免费刷新", "刷新"], None, None, False), (["免费刷新", "自动刷新"], None, None, False),
    (["免费刷新", "还剩2次", "3次"], None, None, False),
    (["免费刷新还剩2次", "免费刷新还剩3次"], None, None, False),
])
def test_button_evidence(labels, price, n, bare):
    frame = Frame(Image.new("RGB", (1920, 1080)),
                  tuple(ui.Label(s, (1610, 475 + i*20)) for i, s in enumerate(labels)))
    assert (frame.shop_refresh_price, frame.shop_free_refreshes, frame.free_label) == (price, n, bare)


def make_shop(fault=""):
    screen = Screen()
    screen.stage, screen.page, screen.level, screen.gold = "3-7", ui.Page.SHOP, 10, 21
    screen.experience = None
    screen.shop_open, screen.shop_auto_refreshing = True, False
    screen.shop_refresh_price, screen.shop_free_refreshes, screen.free_label = 0, None, True
    screen.refresh_button = ui.Label("免费刷新", (1610, 486))
    screen.texts = lambda area: (screen.refresh_button,)
    screen.bench_slots = lambda: tuple(ui.Slot("bench", i, (450+i*100, 900), i in screen.filled)
                                       for i in range(9))
    screen.filled = {0, 7}
    screen.shop_slot_empty = lambda i: i == 3 and not screen.events
    screen.offers = tuple(SimpleNamespace(column=i, name=name, stars=1, cost=3)
                          for i, name in enumerate(["乱破", "黑天鹅", "白厄", "椒丘", "阿格莱雅"]) if i != 3)
    ticks = count()
    screen.image = SimpleNamespace(size=(1920, 1080), tobytes=lambda: b"x" if fault=="frozen" else str(next(ticks)).encode())

    def click(pt, check):
        check()
        assert pt == screen.refresh_button.point
        screen.events.append(pt)
        cards = ["白露", "花火", "符玄", "翡翠", "桂乃芬"]
        if fault == "minor":
            cards = ["乱破", "黑天鹅", "白厄", "翡翠", "阿格莱雅"]
        if fault == "partial":
            cards = cards[:4]
        screen.offers = tuple(SimpleNamespace(column=i, name=name, stars=1, cost=3) for i, name in enumerate(cards))
        if fault == "stage": screen.stage = "3-6"
        if fault == "gold": screen.gold -= 2
        if fault == "bench": screen.filled.add(1)
        if fault == "paid":
            screen.shop_refresh_price, screen.shop_free_refreshes, screen.free_label = 2, 0, False
            screen.refresh_button = ui.Label("刷新", pt)
        if fault == "quote":
            screen.shop_refresh_price, screen.free_label = None, False
    screen.click = click
    return screen, adapter.EdgeBackend(screen, lambda: screen)


@pytest.mark.parametrize("fault", ["", "partial", "paid", "stage", "gold", "bench", "minor", "quote", "frozen"])
@pytest.mark.parametrize("restart", [False, True])
def test_free_click_and_recovery(journal, fault, restart):
    screen, game = make_shop(fault)
    before = game.read()
    assert before.free_label and "rf" in before.allowed and before.free_refreshes is None
    good = fault in ("", "paid", "partial")
    events = []
    emit = lambda name, **fields: events.append((name, fields))
    if restart:
        tx = journal.plan("match", "3-7", 1, ROLL.wire(), before.facts())
        journal.transition(tx, "attempted")
        screen.click(screen.refresh_button.point, lambda: None)
        journal.transition(tx, "unknown")
        result = recover(game, journal, "match", lambda: None, NOW, emit=emit)
        assert result == ("verified" if good else "unknown")
    else:
        exe = Executor(game, journal, "match", lambda: None, wait=NOW, emit=emit)
        if good:
            result = exe.run(Advice(0, 21, (ROLL,)), before, 1)
            assert result.status == "replan" and result.spent == 0
        else:
            with pytest.raises(AdvisorError):
                exe.run(Advice(0, 21, (ROLL,)), before, 1)
    assert screen.events == [(1610, 486)]
    assert bool(journal.pending()) != good
    if good:
        assert any(k == "receipt" and v.get("trigger") == "free_label_pair" for k, v in events)


def test_free_label_only_authorizes_single_refresh():
    _, game = make_shop()
    s = game.read()
    for ops in [(Op("rf", (2,)),), (Op("b", 1), ROLL)]:
        with pytest.raises(InvalidPlan):
            validate(Advice(10, 0, ops), s, History())
    with pytest.raises(InvalidPlan):
        validate(Advice(0, 0, (ROLL,)), replace(s, free_label=False), History())
    assert "单独授权一刷" in request(s, turn=17, epoch=1, timeout=30)["prompt"]


def test_terminal_combined_review_before_input(journal):
    game = Game(stage="3-7", gold=21, level=10, exp=None, page="BOARD", shop=None)
    plan = [{"swap":["B1","F1"]}, {"fight":True}]
    advisor = Advisor(plan, plan, plan)
    run = runtime(game, advisor, journal)
    for _ in range(2):
        run.session.decide(game.state, run._lease(20), scene="prep_plan")
    assert len(advisor.requests) == 3 and "终战尚余21金" in advisor.requests[1]["prompt"]
    assert not game.inputs


def test_target_reserve_and_pair_priority():
    s = board(stage="3-7", level=10, gold=21, exp=None, page="SHOP", occupied=(),
              pieces=(Piece("R4","翡翠",1,0,"R",cost=5), Piece("R3","符玄",1,0,"R",cost=3),
                      Piece("B1","符玄",1,0,"R",cost=3)))
    eco = economy.summarize(s, [], History(), None)
    assert eco["targets"] == [["符玄",1,3,9],["翡翠",2,10,5]]
    assert eco["max"] and "cost" not in eco
    assert "还差2张" in economy.review(Advice(16,5,(Op("rf",(8,"翡翠")),)), s, eco, None)
    assert economy.targets(s, History(sold={"翡翠"})) == [["符玄",1,3,9]]


def test_resume_reopens_shop_after_verified_level_up_only_once(journal):
    first = board(stage="3-7", level=9, exp=(82,84), page="BOARD", shop=None)
    tx = journal.plan("match", "3-7", 1243, {"xp":10}, first.facts())
    journal.transition(tx, "attempted")
    full = replace(first, level=10, exp=None, gold=21)
    journal.transition(tx, "verified", after=full.facts())
    g = Game()
    g.state = replace(full, page="SHOP", shop=(Card(1,"甲",2,1),), occupied=(("front",1,1,0),))
    g.focus = lambda op, state, check: state
    g.planning_view = lambda state: state
    run = runtime(g, Advisor([]), journal)
    run.session.plans_left = 23
    assert run.revisit_shop("3-7")
    assert run.step().status == "skipped"
    restarted = runtime(g, Advisor([]), journal)
    assert not restarted.revisit_shop("3-7")
    assert journal.load_context("match")["_shop_window"] == ["3-7",tx,"level_up"]
    assert economy.shop_window("3-7", []) == ["3-7",0,"terminal"]
    assert economy.shop_window("2-1", []) is None


@pytest.mark.parametrize("op", ["s","xp"])
def test_replan_interrupts_old_fight_on_new_shop_opportunity(journal, op):
    g = Game(stage="3-2", page="BOARD", shop=None, empty=(), exp=(0,4), xp_cost=2,
             pieces=(Piece("F1","甲",1,0,"F"),Piece("B1","乙",1,0,"F",2)))
    g.focus = lambda op, state, check: state
    g.planning_view = lambda state: state
    def dispatch(action, before, check):
        g.inputs.append(action.wire())
        if action.code == "s":
            g.state = replace(before, pieces=before.pieces[:1], empty=("B1",), gold=before.gold+2)
        else:
            g.state = replace(before, level=4, exp=(0,8), gold=before.gold-2, capacity=(1,2))
    g.dispatch = dispatch
    from tasks.weekly.currency_advisor.backend import economic_receipt
    g.verify = lambda action, b, a: "verified" if action.code=="s" else economic_receipt(action,b,a)
    ops = (Op("s",1),) if op=="s" else (Op("xp",4),Op("mv",("B1","F2")))
    if op=="xp":
        g.state = replace(g.state, empty=("F2",))
    result = Executor(g,journal,"match",lambda:None,wait=NOW).run(Advice(10,0,ops+(Op("fight",True),)),g.state,1)
    assert result.reason == "shop_reassess" and g.inputs == [ops[0].wire()]
    assert runtime(g, Advisor([]), journal).revisit_shop("3-2")


def test_free_shop_combined_visibility_and_price_boundary(journal):
    from tasks.weekly.currency_advisor.preparation import PreparationViews
    screen, game = make_shop()
    initial = game.read()
    views = PreparationViews(game.read)
    views.catalog = initial
    physical = board(stage="3-7", page="BOARD", gold=21, level=10, exp=None, shop=None, refresh_cost=None)
    combined = views.combine(physical)
    assert combined.free_label and "rf" in combined.allowed
    changed = replace(initial, refresh_cost=2, free_refreshes=0, free_label=False)
    g = Game()
    g.focus = lambda op, state, check: changed
    g.planning_view = lambda state: combined
    result = Executor(g,journal,"match",lambda:None,wait=NOW).run(Advice(10,0,(ROLL,)),combined,1,physical=physical)
    assert result.reason == "refresh_state_changed" and not g.inputs


def test_free_review_does_not_repeat_across_replans(journal):
    g = Game(stage="3-2", page="SHOP", gold=32, occupied=(("front",1,1,0),),
             pieces=(Piece("F1","翡翠",1,0,"F",cost=5),), free_label=True, refresh_cost=0)
    adv = Advisor([{"fight":True}], [], [])
    run = runtime(g, adv, journal)
    run.session.plans_left = 12
    run.step()
    assert "可免费刷新" in adv.requests[1]["prompt"]
    assert len(adv.requests)==2 and not g.inputs
    assert journal.load_context("match")["_economic_review"] == "3-2"


def test_saved_shop_marker_does_not_hide_upgrade_on_resume(journal):
    from tasks.weekly.currency_advisor.match import MatchFlow, View
    from tasks.weekly.currency_advisor.session import Lease
    from tasks.weekly.currency_advisor.control import as_control
    from utils.pause import PauseController

    class Opened(Exception):
        pass

    calls = []
    def prepare(visit_shop):
        calls.append(visit_shop)
        raise Opened

    g = Game()
    g.focus = lambda op, state, check: state
    g.planning_view = lambda state: state
    run = runtime(g, Advisor([]), journal)
    run.remember(goal={"mode":"normal"})
    driver = SimpleNamespace(observe=lambda: View("BOARD","3-7"), prepare_board=prepare)
    flow = MatchFlow(driver, journal, lambda _: run, Lease.acquire(as_control(PauseController()), 30),
                     series="match", kind="resume", mode="normal")
    flow._save(phase="playing", stage="3-7", shop="3-7")
    tx = journal.plan("match","3-7",1243,{"xp":10},{"level":9})
    journal.transition(tx,"attempted")
    journal.transition(tx,"verified",after={"level":10})
    with pytest.raises(Opened):
        flow._play(run)
    run.remember(_shop_window=["3-7",tx,"level_up"])
    with pytest.raises(Opened):
        flow._play(runtime(g, Advisor([]), journal))
    assert calls == [True, False]


def test_visible_target_does_not_consume_free(journal):
    screen, game = make_shop()
    plan = Advice(0,21,(Op("rf",(1,"白厄")),))
    result = Executor(game,journal,"match",lambda:None,wait=NOW).run(plan,game.read(),1)
    assert result.reason == "refresh_target_visible"
    assert not screen.events and not journal.history("match","3-7")


def test_free_shop_multi_view_fast_replan(journal, monkeypatch):
    from tests.test_tasks.test_advisor_edge import setup_combined_shop
    monkeypatch.setattr("tasks.weekly.currency_advisor.detail.sleep", lambda _: None)
    monkeypatch.setattr(adapter, "sleep", lambda _: None)
    screen = Screen()
    _, toggle = setup_combined_shop(screen, monkeypatch)
    point = (1610, 486)
    screen.refresh_button = ui.Label("免费刷新", point)
    screen.free_label, screen.shop_refresh_price, screen.shop_free_refreshes = True, 0, None
    screen.bench_slots = lambda: tuple(ui.Slot("bench", i, (400+i*120,850), i == 0) for i in range(9))
    screen.offers = tuple(SimpleNamespace(column=i, name=f"商品{i}", cost=2, stars=1) for i in range(5))
    screen.shop_slot_empty = lambda _: False
    ticks = count()
    screen.image = SimpleNamespace(size=(1920,1080), tobytes=lambda: str(next(ticks)).encode())
    click = screen.click
    def refresh(pt, check):
        if pt == point:
            assert screen.shop_open
            screen.events.append(pt)
            for item in screen.offers:
                item.name += "新"
        else:
            click(pt, check)
    screen.click = refresh
    adv = Advisor([{"rf":[1,"翡翠"]}], [{"rf":[1,"翡翠"]}])
    run = runtime(adapter.EdgeBackend(screen, lambda: screen, combined=True), adv, journal)
    run.session.plans_left = 12
    for _ in range(2):
        assert run.step(expected_view=("SHOP", screen.stage)).status == "replan"
    assert screen.events.count(point) == 2 and screen.events.count(toggle) == 2
    assert "商店快查" in adv.requests[-1]["prompt"]
    assert len(adv.requests) == 2 and screen.gold == 10


def test_paid_review_only_when_pair_affordable_after_loss(journal):
    g = Game(stage="3-2", page="SHOP", gold=32, occupied=(("front",1,1,0),),
             pieces=(Piece("F1","甲",1,0,"F",cost=1),Piece("B1","甲",1,0,"F",cost=1)),
             empty=("B2",), refresh_cost=2)
    adv = Advisor([{"fight":True}], [])
    run = runtime(g, adv, journal)
    run.session.plans_left = 12
    run.remember(hp_delta={"from":"3-1","to":"3-2","delta":-6})
    run.step()
    assert "差一张升星" in adv.requests[1]["prompt"] and not g.inputs


@pytest.mark.parametrize("fight", [False, True])
def test_terminal_buy_keeps_free_shop_for_pair(journal, fight):
    # tx2255 后应重读商店，不能在没有 rf 的棋盘上直接决定是否继续找雪衣。
    g = Game(stage="3-7", level=10, exp=None, gold=21, page="SHOP", refresh_cost=0,
             free_label=True, shop=(Card(5,"雪衣",5,1),Card(3,"白厄",5,1)),
             pieces=(Piece("F3","雪衣",1,1,"F",cost=5),),empty=("B2","B3"),occupied=())
    g.focus = lambda op, state, check: state
    g.planning_view = lambda state: state
    ops = (Op("b",5),) + ((Op("fight",True),) if fight else ())
    result = Executor(g,journal,"match",lambda:None,wait=NOW).run(Advice(5,16,ops),g.state,1247)
    assert result.status == "replan" and result.reason == "terminal_buy"
    assert result.state.page == "SHOP" and result.state.gold == 16
    assert g.inputs == [{"b":5}]
    assert runtime(g, Advisor([]), journal).revisit_shop("3-7")
    paired = replace(result.state, pieces=(*result.state.pieces, Piece("B2","雪衣",1,0,"F",cost=5)))
    assert economy.targets(paired, History()) == [["雪衣",1,5,None]]
    assert not journal.pending()
