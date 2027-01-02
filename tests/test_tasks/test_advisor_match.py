"""整局使用真实 Runtime、账本、协议校验与动作回执，仅替换游戏和顾问。"""

from dataclasses import asdict, replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.weekly import currency_wars as cw, currency_wars_ui as ui
from tasks.weekly.currency_advisor import AdvisorError, StalePlan, adapter, edge_choices
from tasks.weekly.currency_advisor.controller import Runtime
from tasks.weekly.currency_advisor.edge_match import EdgeMatch
from tasks.weekly.currency_advisor.executor import Wait
from tasks.weekly.currency_advisor.ledger import Ledger
from tasks.weekly.currency_advisor.match import MatchFlow, Progress, View
from tasks.weekly.currency_advisor.provider import LocalAdvisor
from tasks.weekly.currency_advisor.session import Lease
from tasks.weekly.currency_advisor.snapshot import Card, Piece, Snapshot
from utils.pause import PauseController


HOME = View("HOME", active=False)
OPENING = View("CHOICE", "1-1", "投资环境")
BOARD = View("BOARD", "1-1")
FINAL = View("MATCH_RESULT")


class Game:
    verify = staticmethod(edge_choices.receipt)

    def __init__(self):
        self.view = HOME
        self.actions, self.requests, self.matches, self.starts = [], [], [], []
        self.scores = iter(())
        self.win = True
        self.control = PauseController()
        self.result = self.screenshot = self.weekly_score = self.frame = None

    def reset(self, mode, result, on_result):
        self.result = result
        self.on_result = on_result

    def observe(self):
        self.frame = SimpleNamespace(page=ui.Page[self.view.page])
        return self.view

    def enter(self, resume, before_start):
        self.starts.append(resume)
        before_start()
        self.view = OPENING

    def prepare_board(self, visit_shop):
        if visit_shop:
            self.view = replace(self.view, page="SHOP")
        return visit_shop

    def close_shop(self):
        self.view = replace(self.view, page="BOARD")

    def advance_page(self, page):
        if page == "BATTLE":
            self.view = View("NODE_RESULT", "1-1", node_result="胜") if self.view.stage == "1-1" else FINAL
        elif page == "NODE_RESULT":
            self.view = View("BOARD", "2-1")
        elif page == "MATCH_RESULT":
            self.result = self.win
            self.on_result(self.win)
            self.view = HOME
        else:
            raise AssertionError(page)

    def weekly(self):
        self.weekly_score = next(self.scores)
        return self.weekly_score

    def read(self):
        v = self.view
        empty = Snapshot(v.stage, 10, 90, 3, None, (1, 3), None, None, None, page=v.page, allowed=())
        if v.page == "CHOICE":
            return replace(empty, choice_kind=v.title, choices=("甲", "乙"), allowed=("pick",))
        if v.page == "SHOP":
            return replace(empty, shop=(Card(1, "甲", 1, 1),), empty=("B1",), allowed=("b",))
        if v.page == "BOARD":
            return replace(empty, pieces=(Piece("F1", "甲", 1, 0, "F"),), allowed=("fight",),
                           investment_results=("已选择投资环境：乙",))
        return empty

    def dispatch(self, op, before, check):
        check()
        self.actions.append(op.wire())
        self.view = {"pick": BOARD, "fight": View("BATTLE", before.stage)}[op.code]

    def decide(self, q):
        self.requests.append(q)
        ops = {"choice_pick": [{"pick": 2}], "prep_plan": [{"fight": True}]}.get(q.scene, [])
        return dict(t=q.turn, ms=6, rg=4, ops=ops)

    def flow(self, db, kind="single", **kw):
        def factory(match):
            self.matches.append(match)
            return Runtime(self, LocalAdvisor(self.decide), self.control, db, match, wait=Wait(0, 0, 3))

        return MatchFlow(self, db, factory, Lease.acquire(self.control, 20), series="series",
                         mode="normal", kind=kind, **kw)


@pytest.fixture
def db(tmp_path):
    with Ledger(tmp_path / "state", "account") as journal:
        yield journal


def test_frame_choice_strips_only_trailing_ocr_dot():
    frame = object.__new__(ui.Frame)
    frame.__dict__["a820"] = False
    current = ["投资环境·"]
    frame.find = lambda *labels, area=None, **kw: None if labels and labels[0] == ui.FORTUNE_REWARD else ui.Label(current[0], (500, 200))
    assert frame.choice == "投资环境"
    current[0] = "榜样的力量·彩"
    frame.__dict__.pop("choice", None)
    assert frame.choice == "榜样的力量·彩"


def test_prepare_board_view_changed_recovers_bounded(db, monkeypatch):
    from tasks.weekly.currency_advisor import ViewChanged

    game = Game()
    original = game.prepare_board
    calls = []

    def flaky(visit_shop):
        calls.append(visit_shop)
        if len(calls) <= 2:
            raise ViewChanged("切页瞬间等级提升提示未消失")
        return original(visit_shop)

    monkeypatch.setattr(game, "prepare_board", flaky)
    assert game.flow(db).run() is True
    assert len(calls) >= 3

    game2 = Game()
    bad_calls = []

    def always_bad(visit_shop):
        bad_calls.append(visit_shop)
        raise ViewChanged("持续变化")

    monkeypatch.setattr(game2, "prepare_board", always_bad)
    with pytest.raises(ViewChanged):
        game2.flow(db).run()
    assert len(bad_calls) == 3 and game2.actions == [{"pick": 2}]  # 仅开局到棋盘的那次 pick，prepare_board 失败期间无新增业务输入


@pytest.mark.parametrize("failure", ["advisor_timeout", "advisor_stale_reset", "advisor_send_failed"])
def test_advisor_timeout_waits_for_page_idle_and_reasks_without_replay(db, tmp_path, monkeypatch, failure):
    from tasks.weekly.currency_advisor import AdvisorTimeout

    monkeypatch.setattr("tasks.weekly.currency_advisor.match.sleep", lambda _: None)

    class ExternalAdvisor:
        def __init__(self, always=False):
            self.always = always
            self.health_calls = 0
            self.advise_turns = []
            self.req_ids = []
            self.timed_out = False

        def exchange(self, message, *, deadline, check):
            check()
            kind = message["kind"]
            if kind == "cancel":
                return {"ok": True}
            if kind == "advisor_health":
                if not self.timed_out:
                    return {"ok": True, "pending": False, "ready": True, "reason": "ok"}
                self.health_calls += 1
                ready = self.health_calls >= 3
                return {"ok": True, "pending": not ready, "ready": ready,
                        "reason": "ok" if ready else "generating"}
            self.advise_turns.append(message["turn"])
            self.req_ids.append(message["req_id"])
            if self.always or not self.timed_out:
                self.timed_out = True
                error = AdvisorError("模拟顾问传输失败")
                error.code = failure
                raise error
            ops = {"choice_pick": [{"pick": 2}], "prep_plan": [{"fight": True}]}.get(message["scene"], [])
            return {"ok": True, "decision": {"t": message["turn"], "ms": 6, "rg": 4, "ops": ops}}

    game = Game()
    adv = ExternalAdvisor()

    def factory(match):
        return Runtime(game, adv, game.control, db, match, wait=Wait(0, 0, 3))

    flow = MatchFlow(game, db, factory, Lease.acquire(game.control, 30), series="series",
                     mode="normal", kind="single", node_plans=12)
    assert flow.run() is True
    assert game.actions == [{"pick": 2}, {"fight": True}, {"fight": True}]
    assert len(adv.advise_turns) == len(adv.req_ids) >= 4
    assert adv.health_calls >= 3
    assert adv.advise_turns[0] != adv.advise_turns[1]  # 重问使用新回合号
    assert len(set(adv.req_ids)) == len(adv.req_ids)

    # 同节点第二次超时不再循环，直接抛出且不发游戏动作
    # 第二次场景改用独立账本，验证同节点重复超时直接停止
    from tasks.weekly.currency_advisor.ledger import Ledger
    with Ledger(tmp_path / "state2", "acc") as journal2:
        game2 = Game()
        adv2 = ExternalAdvisor(always=True)
        flow2 = MatchFlow(game2, journal2,
                          lambda match: Runtime(game2, adv2, game2.control, journal2, match, wait=Wait(0, 0, 3)),
                          Lease.acquire(game2.control, 30), series="series2", mode="normal", kind="single", node_plans=12)
        with pytest.raises(AdvisorTimeout):
            flow2.run()
        assert len(adv2.advise_turns) == 2  # 首次 + 仅一次恢复重问
        assert game2.actions == []


@pytest.mark.parametrize("win", [True, False])
def test_cross_plane_and_settlement(db, win):
    game = Game()
    game.win = win
    assert game.flow(db).run() is win
    assert game.actions == [{"pick": 2}, {"fight": True}, {"fight": True}]
    assert [q.scene for q in game.requests] == ["opening_goal", "choice_pick", "shop_decision", "prep_plan",
                                                "shop_decision", "prep_plan"]
    assert game.requests[-1].context == dict(goal=dict(mode="normal", ms=6, rg=4), investments=["乙"],
                                             results=[dict(stage="1-1", outcome="胜")])
    assert db.load_run()["phase"] == "complete"
    assert db.load_run()["outcome"] is win
    assert db.pending() is None


def test_start_interrupted_then_resume_only(db):
    game = Game()
    enter = game.enter

    def crash(resume, save):
        save()
        assert db.load_run()["phase"] == "starting"
        raise ConnectionError

    game.enter = crash
    with pytest.raises(ConnectionError):
        game.flow(db).run()
    game.enter = enter
    assert game.flow(db).run()
    assert game.starts == [True]


def test_resume_settled_loss_does_not_start_a_new_game(db):
    game = Game()
    game.view = FINAL
    db.save_run(asdict(Progress("series", "series", "normal", "loop", phase="playing")))

    def crash(page):
        game.on_result(False)
        assert db.load_run()["phase"] == "settling"
        game.view = HOME
        raise ConnectionError

    game.advance_page = crash
    with pytest.raises(ConnectionError):
        game.flow(db, "loop").run()
    assert game.flow(db, "resume").run() is False
    assert not game.starts and not game.requests
    assert db.load_run()["completed"] == 1


def test_interrupted_fight_is_reconciled_before_moving(db):
    game = Game()
    dispatch = game.dispatch

    def crash(op, before, check):
        dispatch(op, before, check)
        if op.code == "fight":
            raise ConnectionError

    game.dispatch = crash
    with pytest.raises(ConnectionError):
        game.flow(db).run()
    assert db.pending().action == {"fight": True}
    game.dispatch = dispatch
    assert game.flow(db, "resume").run()
    assert game.actions == [{"pick": 2}, {"fight": True}, {"fight": True}]
    assert sum(q.scene == "opening_goal" for q in game.requests) == 1
    assert db.pending() is None


@pytest.mark.parametrize(("limit", "expected"), [(600, 120), (75, 75)])
def test_interrupted_swap_includes_time_for_drag_and_receipt(db, monkeypatch, limit, expected):
    monkeypatch.setattr("tasks.weekly.currency_advisor.match.monotonic", lambda: 0)
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: 0)
    game = Game()
    flow = game.flow(db, "resume")
    flow.lease = Lease.acquire(game.control, limit)
    flow.state = replace(flow.state, phase="playing")
    db.begin_swap(dict(match=flow.state.match, turn=13, stage="1-2", before=game.read().facts(),
                       incoming="B1", outgoing="R2", spare="B8"))
    runtime = Mock()
    runtime.recover.return_value = "rolled_back"
    flow._reconcile(runtime)
    runtime.recover.assert_called_once_with(timeout=expected, rollback_swap=True)


def test_ambiguous_pending_blocks_everything(db):
    game = Game()
    db.save_run(asdict(Progress("series", "series", "normal", "single", phase="playing")))
    tx = db.plan("series", "1-1", db.next_turn(), {"fight": True}, game.read().facts())
    db.transition(tx, "attempted")
    with pytest.raises(AdvisorError, match="未决动作"):
        game.flow(db).run()
    assert not game.starts and not game.requests
    assert db.pending().status == "unknown"


@pytest.mark.parametrize("scores, expected, matches", [
    ([(10, 10)], True, 0), ([(1, 10), (1, 10)], False, 1),
    ([(0, 10), (5, 10), (10, 10)], True, 2),
    ([(0, 10), (1, 10), (2, 10), (3, 10)], False, 3),
    ([(0, 10), None], False, 1),
])
def test_weekly_uses_scores_and_isolates_games(db, scores, expected, matches):
    game = Game()
    game.win = False
    game.scores = iter(scores)
    assert game.flow(db, "weekly").run() is expected
    assert len(game.starts) == matches
    if scores[-1] is None:
        assert db.load_run()["phase"] == "scoring"
        assert db.load_run()["completed"] == matches - 1
    else:
        assert db.load_run()["completed"] == matches
    assert len(set(game.matches)) == max(1, matches)
    assert all(not q.context for q in game.requests if q.scene == "opening_goal")


def test_weekly_score_retry_no_duplicate_match(db):
    game = Game()
    game.scores = iter([(0, 10)])
    with pytest.raises(StopIteration):
        game.flow(db, "weekly").run()
    assert db.load_run()["phase"] == "scoring"
    game.view = BOARD
    with pytest.raises(AdvisorError, match="领奖"):
        game.flow(db, "weekly").run()
    game.view = HOME
    game.scores = iter([(10, 10)])
    assert game.flow(db, "weekly").run()
    assert game.starts == [False]


def test_wrong_kind_series_or_earlier_stage_cannot_dispatch(db):
    game = Game()
    saved = Progress("series", "series", "normal", "single", phase="playing", stage="2-1")
    db.save_run(asdict(saved))
    game.view = BOARD
    with pytest.raises(AdvisorError, match="入口"):
        game.flow(db, "loop")
    with pytest.raises(AdvisorError, match="早于"):
        game.flow(db).run()
    db.save_run(asdict(replace(saved, series="another")))
    with pytest.raises(AdvisorError, match="标识"):
        game.flow(db, "resume")
    assert not game.actions


def test_stalled_or_missing_outcome_is_not_a_win(db):
    game = Game()
    game.view = FINAL
    game.advance_page = Mock()
    with pytest.raises(AdvisorError, match="没有进展"):
        game.flow(db, "resume").run()
    assert db.load_run()["outcome"] is None
    assert game.advance_page.call_count == 6


def test_decision_budget_and_changed_view_stop(db):
    game = Game()
    with pytest.raises(AdvisorError, match="次数上限"):
        game.flow(db, node_plans=1).run()
    assert game.actions == [{"pick": 2}]
    game.view = BOARD
    game.read = Mock(return_value=replace(game.read(), stage="1-2"))
    game.prepare_board = lambda visit_shop: False
    with pytest.raises(StalePlan):
        game.flow(db).run()
    assert game.actions == [{"pick": 2}]


def test_edge_only_resumes_matching_save_and_marks_before_click():
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    driver.reset("normal", None, Mock())
    driver.frame = SimpleNamespace(page=ui.Page.MODES, unfinished_match=True, menu_mode="overclock",
                                   find=Mock(return_value=ui.Label("继续", (11, 20))))
    mark = Mock()
    with pytest.raises(AdvisorError, match="存档"):
        driver.enter(True, mark)
    mark.assert_not_called()
    driver.frame.menu_mode = "normal"

    def click(frame, button, after, message, **kw):
        mark.assert_called_once()
        assert button(frame) == (11, 20) and kw["attempts"] == 1
        return SimpleNamespace(page=ui.Page.BATTLE)

    driver._click_to = click
    driver.enter(True, mark)
    assert driver._next.page == ui.Page.BATTLE


@pytest.mark.parametrize("appears_during_rank", [False, True])
def test_new_entry_preserves_unrelated_unfinished_save(appears_during_rank):
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    driver.reset("normal", None, Mock())
    driver.frame = SimpleNamespace(page=ui.Page.MODES, unfinished_match=not appears_during_rank,
                                   menu_mode="normal", find=Mock(return_value=ui.Label("继续", (11, 20))))
    driver._rank_page = Mock(return_value=SimpleNamespace(page=ui.Page.MODES, unfinished_match=True,
                                                          menu_mode="normal", find=driver.frame.find))
    driver._click_to = Mock()
    mark = Mock()
    with pytest.raises(AdvisorError, match="续局"):
        driver.enter(False, mark)
    mark.assert_not_called()
    driver._click_to.assert_not_called()
    assert driver._rank_page.call_count == int(appears_during_rank)


def test_weekly_missing_score_retries_scoring_without_starting_again(db):
    game = Game()
    game.scores = iter([(0, 10), None])
    assert not game.flow(db, "weekly").run()
    assert db.load_run()["phase"] == "scoring"
    game.scores = iter([(10, 10)])
    assert game.flow(db, "weekly").run()
    assert game.starts == [False]
    assert db.load_run()["phase"] == "complete" and db.load_run()["completed"] == 1


def test_combined_shop_without_actions_preserves_board(db):
    game = Game()
    game.view = View("SHOP", "1-1")
    read = game.read
    game.read = lambda: replace(read(), occupied=())
    game.decide = lambda q: dict(t=q.turn, ms=0, rg=0, ops=[])
    game.close_shop = Mock()
    with pytest.raises(AdvisorError, match="无可执行指令"):
        game.flow(db, "resume").run()
    game.close_shop.assert_not_called()


def test_edge_match_advance_board_accepts_auto_opened_shop():
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    driver.reset("normal", None, Mock())
    tea = ui.Label("幕后茶歇", (1817, 750))
    start = SimpleNamespace(page=ui.Page.BOARD, stage="2-6", board_advance=tea)
    shop = SimpleNamespace(page=ui.Page.SHOP, stage="2-6", board_advance=tea)
    same_board = SimpleNamespace(page=ui.Page.BOARD, stage="2-6", board_advance=tea)

    def click_to(frame, locate, done, message, **kw):
        assert locate(frame) == (1817, 750)
        assert not done(same_board)
        assert done(shop)
        return shop

    driver._click_to = click_to
    assert driver._advance_board(start, tea) is shop
    driver.frame = shop
    assert driver.advance_ready() is True
    driver.frame = SimpleNamespace(page=ui.Page.SHOP, stage="2-6", board_advance=ui.Label("出战", (1817, 750)))
    assert driver.advance_ready() is False


@pytest.mark.parametrize(("ready", "has_fight", "allowed_close"), [
    (True, False, True),
    (False, False, False),
    (True, True, False),
])
def test_combined_shop_skip_closes_shop_on_tea_advance_node(db, ready, has_fight, allowed_close):
    game = Game()
    game.view = View("SHOP", "2-6")
    read = game.read
    game.read = lambda: replace(read(), occupied=(), allowed=("b", "fight") if has_fight else ("b",))
    game.advance_ready = lambda: ready
    game.decide = lambda q: dict(t=q.turn, ms=0, rg=0, ops=[])
    closed = []

    def close_shop():
        closed.append(True)
        game.view = View("MATCH_RESULT", "2-6")

    game.close_shop = close_shop
    game.prepare_board = lambda visit_shop: False
    if allowed_close:
        assert game.flow(db, "resume").run() is True
        assert closed == [True]
        assert db.load_run()["shop"] == "2-6"
    else:
        with pytest.raises(AdvisorError, match="无可执行指令"):
            game.flow(db, "resume").run()
        assert closed == []


@pytest.mark.parametrize(("limit", "seconds", "timeout"), [(105, 23, True), (600, 23, False), (600, 55, True)])
def test_shop_plan_budget_and_match_deadline(db, monkeypatch, limit, seconds, timeout):
    from tasks.weekly.currency_advisor.backend import economic_receipt

    clock = [0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.match.monotonic", lambda: clock[0])
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])
    game = Game()
    game.view = View("SHOP", "1-2")
    flow = game.flow(db, "resume")
    flow.lease = Lease.acquire(game.control, limit)
    read, dispatch, decide, verify = game.read, game.dispatch, game.decide, game.verify
    bought = []
    cards = tuple(Card(i, str(i), 1, 1) for i in range(1, 5))

    def shop_read():
        if game.view.page != "SHOP":
            return read()
        if not clock[0]:
            clock[0] += 35  # 先读商店、切回棋盘并扫描角色
        return replace(read(), gold=10 - len(bought), shop_version="shop", shop=cards[len(bought):], sold_out=tuple(bought),
                       empty=tuple(f"B{i}" for i in range(len(bought) + 1, 6)))

    def buy(op, before, check):
        if op.code != "b":
            return dispatch(op, before, check)
        check()
        bought.append(op.arg)
        clock[0] += seconds

    game.read, game.dispatch = shop_read, buy
    game.verify = lambda op, before, after: (economic_receipt if op.code == "b" else verify)(op, before, after)
    game.decide = lambda q: (dict(t=q.turn, ms=4, rg=0, ops=[{"b": c.column} for c in cards])
                             if q.scene == "shop_decision" else decide(q))
    if timeout:
        with pytest.raises(AdvisorError, match="超时"):
            flow.run()
        assert db.pending() and not game.actions
    else:
        assert flow.run()
        assert bought == [1, 2, 3, 4] and not db.pending()
        assert game.actions == [{"fight": True}]


def test_rank_metadata_is_saved_before_start(db):
    game = Game()
    enter = game.enter

    def start(resume, mark):
        game.rank_facts = {"tier": 6, "enemy_rank": 43, "affix_count": 3}
        enter(resume, mark)
        assert db.load_context(db.load_run()["match"])["effects"] == {"rank": game.rank_facts}

    game.enter = start
    assert game.flow(db).run()
    assert game.requests[-1].context["effects"]["rank"]["affix_count"] == 3


@pytest.mark.parametrize(("limit", "expected"), [(600, 240), (90, 90)])
def test_board_plan_budget_uses_240_seconds_bounded_by_match_deadline(db, limit, expected):
    from unittest.mock import Mock

    game = Game()
    game.view = View("BOARD", "2-5")
    flow = game.flow(db, "resume")
    flow.lease = Lease.acquire(game.control, limit)
    runtime = Mock()
    runtime.session.context = {"goal": "保血"}
    runtime.step.side_effect = AdvisorError("stop")
    flow.make_runtime = lambda match: runtime
    with pytest.raises(AdvisorError, match="stop"):
        flow._play(runtime)
    assert runtime.step.call_args.kwargs["timeout"] == pytest.approx(expected, abs=0.5)


def test_edge_capture_uses_v4_frame_and_checks_dimensions(monkeypatch):
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    frame = SimpleNamespace(image=SimpleNamespace(size=(1920, 1080)), a820=True)
    monkeypatch.setattr(adapter, "capture", lambda: frame)
    assert driver._capture() is frame
    frame.image.size = (1280, 720)
    with pytest.raises(cw.CurrencyWarsUnavailable):
        driver._capture()


@pytest.mark.parametrize("case", [
    "launch", "shop", "board", "missing", "moved", "gold", "stage", "back_to_launch",
    "stuck", "one_hit", "residual", "other_node", "changed_gold", "other_page",
])
def test_edge_rail_catalog_only_switches_once_and_requires_two_receipts(monkeypatch, case):
    from PIL import Image

    monkeypatch.setattr(cw.time, "sleep", lambda _: None)
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    driver.reset("normal", None, Mock())
    image = Image.new("RGB", (1920, 1080))
    point = (1624, 982)
    title = ui.Label("开拓商店", (1046, 75))
    details = tuple(ui.Label("详情", (x, 442)) for x in ui.RAIL_COLUMNS)

    def view(page, *labels, stage="1-3", gold=10):
        frame = ui.Frame(image, labels)
        frame.__dict__.update(page=page, stage=stage, gold=gold, capacity=(5, 5))
        return frame

    def catalog(button=point, **kwargs):
        buttons = (ui.Label("商店", button),) if button else ()
        return view(ui.Page.RAIL_SHOP, title, *details, ui.Label("累计消耗解锁", (1550, 331)),
                    *buttons, **kwargs)

    first = catalog()
    launch = view(ui.Page.RAIL_SHOP, title, ui.Label("星穹列车，跃迁！", (1012, 380)), ui.Label("商店", point))
    launch.number = lambda *a, **kw: 0
    shop = view(ui.Page.SHOP, ui.Label("收起", point), ui.Label("刷新", (1602, 484)))
    board = view(ui.Page.BOARD, ui.Label("商店", point))
    before = {"missing": catalog(None), "moved": catalog((1600, 982)), "gold": catalog(gold=9),
              "stage": catalog(stage="1-4"), "back_to_launch": launch}
    after = {"stuck": first, "one_hit": first, "board": board, "other_page": view(ui.Page.BATTLE),
             "residual": view(ui.Page.BOARD, title, ui.Label("商店", point)),
             "other_node": view(ui.Page.BOARD, ui.Label("商店", point), stage="1-4"),
             "changed_gold": view(ui.Page.BOARD, ui.Label("商店", point), gold=9)}
    frames = [first, before.get(case, catalog())]
    if case == "launch":
        frames[:0] = [launch, launch]
    frames.append(shop if case == "one_hit" else view(ui.Page.UNKNOWN))
    driver.frame = launch if case == "launch" else first
    driver._observe = Mock(side_effect=lambda: frames.pop(0) if frames else after.get(case, shop))
    driver.emit = Mock()
    taps = []

    def tap(frame, target, *, mark_sent=None, before_click=None, **kwargs):
        if mark_sent:
            mark_sent()
        if before_click:
            before_click()
        taps.append(target)
        return True

    driver._tap = tap
    driver._dispatch_input = Mock(side_effect=AssertionError("禁止盲按退出键"))
    if case in ("launch", "shop", "board"):
        driver.advance_page("RAIL_SHOP")
        assert driver._next is (board if case == "board" else shop)
        status = "verified"
    else:
        with pytest.raises(AdvisorError, match="开拓商店"):
            driver.advance_page("RAIL_SHOP")
        assert driver._next is None
        status = "changed" if case in before else "unconfirmed"
    assert driver.emit.call_args.kwargs["status"] == status
    assert taps == ([(1012, 380)] if case == "launch" else []) + ([] if case in before else [point])
    assert driver._observe.call_count <= 16
    driver._dispatch_input.assert_not_called()


def test_edge_navigation_input_uses_guarded_cdp():
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    frame = SimpleNamespace(page=ui.Page.BOARD)
    driver.frame = frame
    device = SimpleNamespace(click=Mock(), drag=Mock())
    driver._input = lambda: device
    driver._dispatch_input = Mock(side_effect=lambda fn, *args, **kw: fn(
        *args, **({"hold": kw["hold"]} if "hold" in kw else {})))
    driver._tap(frame, (100, 200))
    device.click.assert_called_once_with((100, 200), driver.lease.check, hold=cw.CLICK_HOLD)
    driver._tap(frame, (100, 200), hold=cw.BOX_HOLD)
    device.click.assert_called_with((100, 200), driver.lease.check, hold=cw.BOX_HOLD)
    driver._drag(frame, (100, 200), (300, 400))
    device.drag.assert_called_once_with((100, 200), (300, 400), driver.lease.check)
    with pytest.raises(cw.CurrencyWarsActionUnready):
        driver._tap(SimpleNamespace(page=ui.Page.BOARD), (100, 200))


def test_edge_navigation_parks_before_keyboard_dispatch():
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    device = SimpleNamespace(park=Mock())
    driver._input = lambda: device
    send = Mock()
    driver._dispatch_input(send, "esc")
    device.park.assert_called_once_with(driver.lease.check)
    send.assert_called_once_with("esc")


def test_resume_weekly_continues_original_series_after_scoring(db):
    game = Game()
    saved = Progress("series", "child", "normal", "weekly", phase="scoring", outcome=True, score=0)
    db.save_run(asdict(saved))
    game.scores = iter([(5, 10), (10, 10)])
    assert game.flow(db, "resume").run()
    assert game.starts == [False]
    assert db.load_run()["completed"] == 2


def test_resume_ready_weekly_starts_next_match_and_rejects_unrelated_active(db):
    game = Game()
    saved = Progress("series", "child", "normal", "weekly", score=5, completed=1)
    db.save_run(asdict(saved))
    game.view = BOARD
    with pytest.raises(AdvisorError, match="resume"):
        game.flow(db, "resume").run()
    assert not game.actions
    game.view = HOME
    game.scores = iter([(10, 10)])
    assert game.flow(db, "resume").run()
    assert game.starts == [False]


def test_edge_result_seen_in_action_capture_and_conflict(monkeypatch):
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    save = Mock()
    driver.reset("normal", None, save)
    frame = SimpleNamespace(page=ui.Page.MATCH_RESULT, image=object(), promoted_rank=None,
                            has=lambda *names, **kw: names == tuple(ui.MATCH_LOSSES))
    monkeypatch.setattr(adapter, "capture", lambda: frame)
    driver.capture_action()
    save.assert_called_once_with(False)
    frame.has = lambda *names, **kw: True
    with pytest.raises(cw.CurrencyWarsUnavailable, match="冲突"):
        driver.capture_action()


def test_new_task_cannot_claim_unrelated_active_match(db):
    game = Game()
    game.view = BOARD
    with pytest.raises(AdvisorError, match="resume"):
        game.flow(db, "weekly").run()
    assert db.load_run() is None and not game.actions
    assert game.flow(db, "resume").run()
    assert not game.starts


@pytest.mark.parametrize("already_sent", [True, False])
def test_confirmation_only_finishes_unsent_second_step(db, already_sent):
    game = Game()
    game.view = BOARD
    tx = db.plan("series", "1-1", db.next_turn(), {"fight": True}, game.read().facts())
    db.transition(tx, "attempted")
    db.save_run(asdict(Progress("series", "series", "normal", "single", phase="playing",
                                stage="1-1", confirmation=tx if already_sent else None)))
    game.view = View("CONFIRM_FIGHT")

    def confirm(stage, mark):
        mark()
        assert db.load_run()["confirmation"] == tx
        game.view = View("BATTLE", stage)

    game.confirm_battle = Mock(side_effect=confirm)
    if already_sent:
        with pytest.raises(AdvisorError, match="未决动作"):
            game.flow(db).run()
        game.confirm_battle.assert_not_called()
        assert db.pending().id == tx
    else:
        assert game.flow(db).run()
        game.confirm_battle.assert_called_once()
        assert db.pending() is None
        assert game.actions == [{"fight": True}]  # 只发出了第二个节点的出战


def test_battle_monitor_timeout_and_unknown_outcome_cannot_leave():
    driver = EdgeMatch(Lease.acquire(PauseController(), 10))
    driver.reset("normal", None, Mock())
    driver.frame = SimpleNamespace(page=ui.Page.BATTLE)
    driver._watch_battle = lambda frame: frame
    with pytest.raises(AdvisorError, match="战斗等待超时"):
        driver.advance_page("BATTLE")
    label = ui.Label("返回货币战争", (1234, 999))
    driver.frame = SimpleNamespace(page=ui.Page.MATCH_RESULT, find=Mock(return_value=label))
    with pytest.raises(cw.CurrencyWarsUnavailable, match="尚未确认"):
        driver._tap(driver.frame, label.point)


def test_no_implicit_fight_on_empty_decision(db):
    game = Game()
    game.view = BOARD
    game.decide = lambda q: dict(t=q.turn, ms=0, rg=0, ops=[])
    with pytest.raises(AdvisorError, match="无可执行指令"):
        game.flow(db, "resume").run()
    assert not game.actions
    assert db.load_run()["phase"] == "playing"


def test_takeover_recover_uses_active_child_without_dispatch(monkeypatch, tmp_path):
    from tasks.weekly.currency_advisor import entry

    game = Game()
    game.view = BOARD
    path = tmp_path / "state"
    with Ledger(path, "user") as db:
        db.save_run(asdict(Progress("series", "child", "normal", "loop", phase="playing", stage="1-1")))
        tx = db.plan("child", "1-1", db.next_turn(), {"fight": True}, game.read().facts())
        db.transition(tx, "attempted")
    monkeypatch.setenv("M7A_ADVISOR_STATE", str(path))
    monkeypatch.setenv("M7A_ADVISOR_MATCH", "series")
    monkeypatch.setenv("M7A_ADVISOR_SCOPE", "user")
    monkeypatch.setenv("M7A_ADVISOR_MODE", "execute")
    monkeypatch.setattr(adapter, "edge_backend", lambda: game)
    with pytest.raises(AdvisorError, match="resume"):
        entry.run(game.control, Mock())
    game.view = View("BATTLE", "1-1")
    monkeypatch.setenv("M7A_ADVISOR_MODE", "recover")
    assert entry.run(game.control, Mock())
    assert not game.actions
    with Ledger(path, "user") as db:
        assert db.pending() is None and db.load_run()["phase"] == "playing"
        assert db.history("child", "1-1")[0].status == "verified"


def test_weekly_full_and_no_score_do_not_request_advice_or_start(db):
    game = Game()
    game.scores = iter([None, (10, 10)])
    with pytest.raises(AdvisorError, match="周积分"):
        game.flow(db, "weekly").run()
    assert game.flow(db, "weekly").run()
    assert not game.starts and not game.requests


def test_repeated_loop_on_same_series_does_not_reuse_previous_context(db):
    game = Game()
    game.win = False
    assert not game.flow(db, "loop").run()
    game.win = True
    assert game.flow(db, "loop").run()
    assert len(set(game.matches)) == 2
    assert [q.context for q in game.requests if q.scene == "opening_goal"] == [{}, {}]


def test_notebook_must_be_ready_before_takeover_prepares_board(db):
    game = Game()
    game.view = BOARD
    game.prepare_board = Mock()
    advisor = Mock()
    advisor.exchange.return_value = dict(ok=True, ready=False, pending=False)

    def factory(match):
        return Runtime(game, advisor, game.control, db, match)

    flow = MatchFlow(game, db, factory, Lease.acquire(game.control, 20), series="original",
                     mode="normal", kind="resume")
    with pytest.raises(AdvisorError, match="顾问尚未就绪"):
        flow.run()
    game.prepare_board.assert_not_called()
    assert "goal" not in db.load_context("original")


def test_notebook_starts_with_first_real_choice_and_stays_across_planes(db):
    import json
    from tests.test_tasks.test_advisor_runtime import Advisor

    game = Game()
    advisor = Advisor([{"pick": 2}], [], [{"fight": True}], [], [{"fight": True}])

    def factory(match):
        return Runtime(game, advisor, game.control, db, match, wait=Wait(0, 0, 3))

    flow = MatchFlow(game, db, factory, Lease.acquire(game.control, 20), series="original",
                     mode="normal", kind="single")
    assert flow.run()
    assert [m["scene"] for m in advisor.requests] == ["choice_pick", "shop_decision", "prep_plan",
                                                      "shop_decision", "prep_plan"]
    first = json.loads(advisor.requests[0]["prompt"].splitlines()[-1])
    assert first["context"]["goal"] == {"mode": "normal", "kind": "single"}
    assert first["choices"] == ["甲", "乙"]
    assert not any(m["rotate_session"] for m in advisor.requests)
    assert len({m["session_epoch"] for m in advisor.requests}) == 1


@pytest.mark.parametrize("spent", [4, 0])
def test_board_no_effect_replans_without_aborting_and_stalls_guard_remains(db, spent):
    from tasks.weekly.currency_advisor.executor import Result

    game = Game()
    game.view = BOARD
    game.prepare_board = lambda visit_shop: False
    board = replace(game.read(), page="BOARD")
    runtime = Mock()
    runtime.session.context = {"goal": "保血"}
    results = [Result("no_effect", board, spent=spent), Result("verified", board)]
    runtime.step.side_effect = results
    reports = []
    flow = MatchFlow(game, db, lambda match: runtime, Lease.acquire(game.control, 60),
                     series="original", mode="normal", kind="resume", report=reports.append)
    # 第二次 verified 后触发无推进保护而退出，证明第一次 no_effect 已被放行进入下一轮
    with pytest.raises(AdvisorError, match="next_turn"):
        runtime.step.side_effect = [
            Result("no_effect", board, spent=spent),
            AdvisorError("next_turn"),
        ]
        flow._play(runtime)
    assert runtime.step.call_count == 2
    assert any("动作未生效" in m for m in reports)


def test_board_repeated_zero_spent_no_effect_hits_stall_guard(db):
    from tasks.weekly.currency_advisor.executor import Result

    game = Game()
    game.view = BOARD
    game.prepare_board = lambda visit_shop: False
    board = replace(game.read(), page="BOARD")
    runtime = Mock()
    runtime.session.context = {"goal": "保血"}
    runtime.step.return_value = Result("no_effect", board, spent=0)
    flow = MatchFlow(game, db, lambda match: runtime, Lease.acquire(game.control, 60),
                     series="original", mode="normal", kind="resume")
    with pytest.raises(AdvisorError, match="连续多次没有进展"):
        flow._play(runtime)
    assert runtime.step.call_count == 6


def test_match_replans_after_clean_swap_rollback(db):
    from tasks.weekly.currency_advisor.executor import Result

    game = Game()
    game.view = BOARD
    game.prepare_board = lambda visit_shop: False
    board = replace(game.read(), page="BOARD")
    runtime = Mock()
    runtime.session.context = {"goal": "保血"}
    runtime.step.side_effect = [
        Result("rolled_back", board, spent=0),
        AdvisorError("next_turn"),
    ]
    reports = []
    flow = MatchFlow(game, db, lambda match: runtime, Lease.acquire(game.control, 60),
                     series="original", mode="normal", kind="resume", report=reports.append)
    with pytest.raises(AdvisorError, match="next_turn"):
        flow._play(runtime)
    assert runtime.step.call_count == 2
    assert any("已回滚" in m for m in reports)


@pytest.mark.parametrize("case", ["ok", "wrong_stage", "swap", "board_action"])
def test_reconcile_opens_collapsed_shop_for_pending_shop_action(db, case):
    from tasks.weekly.currency_advisor.checkpoints import Progress
    from dataclasses import asdict

    match = "original/run-1"
    db.save_run(asdict(Progress("original", match, "normal", "single", phase="playing", stage="2-5", shop="2-4")))
    before = {"page": "BOARD" if case == "board_action" else "SHOP", "stage": "2-5", "gold": 31}
    tx = db.plan(match, "2-5", 176, {"b": 3}, before)
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", reason="observation")
    if case == "swap":
        db.begin_swap({"match": match, "stage": "2-5", "turn": 176, "before": before,
                       "incoming": "B1", "outgoing": "F1", "spare": "B2"})

    game = Game()
    game.view = View("BOARD", "2-4" if case == "wrong_stage" else "2-5")
    opened = []

    def open_shop(stage):
        opened.append(stage)
        game.view = View("SHOP", stage)
        return True

    game.open_shop_for_reconcile = open_shop
    runtime = Mock()
    runtime.recover.side_effect = ["verified"] if case == "ok" else ["unknown"]
    flow = MatchFlow(game, db, lambda m: runtime, Lease.acquire(game.control, 60),
                     series="original", mode="normal", kind="resume")
    if case == "ok":
        flow._reconcile(runtime)
        assert opened == ["2-5"] and runtime.recover.call_count == 1
    else:
        with pytest.raises(AdvisorError, match="未决动作"):
            flow._reconcile(runtime)
        assert opened == [] and runtime.recover.call_count == 1


@pytest.mark.parametrize("after_decision", [False, True])
def test_node_limit_counts_decisions_not_failed_observations(db, after_decision):
    from tasks.weekly.currency_advisor import UnstableFrame

    game = Game()
    game.view = View("SHOP", "2-2")
    flow = game.flow(db, "resume", node_plans=1)
    runtime = flow.make_runtime(flow.state.match)
    runtime.session.context["goal"] = {"mode": "normal"}
    stable = game.read()
    jitter = UnstableFrame("读数不稳定", diagnosis="changed_shop_shop_version")
    game.read = Mock(side_effect=[stable, jitter, jitter] if after_decision else [jitter, jitter, stable, stable])
    with pytest.raises(AdvisorError, match="次数上限"):
        flow._play(runtime)
    assert len(game.requests) == 1
    assert not game.actions


@pytest.mark.parametrize("after_decision", [False, True])
def test_flow_metrics_group_stalls_without_creating_transactions(db, after_decision):
    from scripts import advisor_metrics
    from tasks.weekly.currency_advisor import UnstableFrame

    game = Game()
    game.view = View("TEA", "1-8")
    flow = game.flow(db, "resume")
    runtime = flow.make_runtime(flow.state.match)
    runtime.session.context["goal"] = {"mode": "normal"}
    if after_decision:
        runtime.session.decide = Mock(side_effect=UnstableFrame("响应后变化"))
        game.read = lambda: Snapshot("1-8", 19, 18, None, None, None, None, None, None,
                                     page="TEA", choices=("继续",), allowed=("pick",))
    else:
        game.read = Mock(side_effect=UnstableFrame("抖动", diagnosis="changed_shop_version"))
    for attempt in (1, 2):
        with pytest.raises(AdvisorError, match="连续多次没有进展"):
            flow._play(runtime)
        path = db.path / "ledger.sqlite3"
        metrics = advisor_metrics.load_flow_metrics(path)
        assert metrics["matches"][flow.state.match] == metrics["aggregate"] == {
            "runs": attempt, "predecision_blocks": 0 if after_decision else attempt,
            "no_progress_exits": attempt}
        assert advisor_metrics.load_ledger_readonly(path) == []
        report = advisor_metrics.format_report(path, {**advisor_metrics.summarize_records([]), "flow": metrics})
        assert f"no_progress_exits={attempt}" in report and "blocks/100tx=0.00" in report


def test_invalid_placement_reobserves_only_once_per_node(db):
    from tasks.weekly.currency_advisor import PlacementRejected

    game = Game()
    game.view = BOARD
    game.prepare_board = lambda visit_shop: False
    runtime = Mock()
    runtime.session.context = {"goal": "胜利"}
    runtime.step.side_effect = PlacementRejected("mv", "illegal_move")
    flow = MatchFlow(game, db, lambda match: runtime, Lease.acquire(game.control, 60),
                     series="original", mode="normal", kind="resume")
    with pytest.raises(PlacementRejected):
        flow._play(runtime)
    assert runtime.step.call_count == 2 and runtime.refresh.call_count == 1
    assert not game.actions


@pytest.mark.parametrize("titles,expected", [({"挑战结束"}, "挑战结束"), ({"挑战成功", "挑战结束"}, ""),
                                             ({"挑战成功"}, "胜"), ({"挑战失败"}, "败")])
def test_neutral_node_result_does_not_invent_a_win_or_loss(titles, expected):
    driver = EdgeMatch(Lease.acquire(PauseController(), 30))
    driver._next = SimpleNamespace(page=ui.Page.NODE_RESULT, stage="1-9", has=lambda name, **kw: name in titles)
    assert driver.observe().node_result == expected


def test_edge_battle_progress_extends_in_process_with_telemetry(monkeypatch):
    import json
    from tasks.weekly.currency_advisor.telemetry import Stats

    clock = [0]
    monkeypatch.setattr(cw, "time", SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda dt: clock.__setitem__(0, clock[0] + dt)))
    driver = EdgeMatch(Lease.acquire(PauseController(), 1200))
    driver.reset("normal", None, Mock())
    lines = []
    driver.emit = Stats(lines.append)
    driver._tap = Mock()
    driver.frame = SimpleNamespace(page=ui.Page.BATTLE, auto_off=False, battle_progress=("3-7", 82))
    result = SimpleNamespace(page=ui.Page.MATCH_RESULT)

    def observe():
        if clock[0] >= 673:
            return result
        progress = 82 if clock[0] < 550 else 83 if clock[0] < 620 else 84
        return SimpleNamespace(page=ui.Page.BATTLE, auto_off=False, battle_progress=("3-7", progress))

    driver._observe = observe
    driver.advance_page("BATTLE")
    assert driver._next is result
    driver._tap.assert_not_called()
    events = [json.loads(line) for line in lines]
    assert [e["status"] for e in events] == ["baseline", "advanced", "extended", "advanced", "ended"]
    assert all(e["event"] == "battle_wait" and e["stage"] == "3-7" for e in events)
    assert events[2]["window_seconds"] == 780 and events[2]["elapsed_ms"] == 600000
    assert events[-1]["progress"] == 84 and events[-1]["extensions"] == 1
