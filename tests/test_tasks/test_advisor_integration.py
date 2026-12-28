"""不启动游戏、顾问服务或真实知识库，验证可替换的实机接口。"""

from dataclasses import replace
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.weekly.currency_advisor import AdvisorError, UnstableFrame, adapter, entry
from tasks.weekly.currency_advisor.edge_choices import read_choice, receipt, send
from tasks.weekly.currency_advisor.edge_match import EdgeMatch
from tasks.weekly.currency_advisor.knowledge import configured_source, retrieve
from tasks.weekly.currency_advisor.probe import probe
from tasks.weekly.currency_advisor.protocol import Op, request
from tasks.weekly.currency_advisor.provider import LocalAdvisor
from tasks.weekly.currency_advisor.session import Lease, Session
from tasks.weekly.currency_advisor.snapshot import Card, Snapshot
from tasks.weekly.currency_wars_ui import Label, Page
from utils.pause import PauseController


@pytest.fixture
def source(tmp_path):
    (tmp_path / "starrail_cw_notebook_kb.md").write_text(
        "## **开拓者**\n角色资料\n## 乙\n效果（未解锁图鉴）\n## 无关条目\n不应发送", encoding="utf-8")
    (tmp_path / "s2add.md").write_text(
        "|名称|说明|\n|---|---|\n|丙|来自补充库|\n|冶金炉|消耗品|", encoding="utf-8")
    return configured_source({"M7A_ADVISOR_KB_DIR": str(tmp_path)})


def test_external_source_opt_in_and_conflicts(tmp_path):
    assert configured_source({}) is None
    with pytest.raises(ValueError, match="同时"):
        configured_source({"M7A_ADVISOR_EVENTS_KB": "x"})
    one, two = tmp_path / "one", tmp_path / "two"
    one.write_text("## 甲\n一\n## 甲\n二", encoding="utf-8")
    two.write_text("## 乙\n内容", encoding="utf-8")
    env = {"M7A_ADVISOR_EVENTS_KB": str(one), "M7A_ADVISOR_ENCOUNTERS_KB": str(two)}
    with pytest.raises(ValueError, match="重名"):
        configured_source(env)
    with pytest.raises(ValueError, match="同一文件"):
        configured_source({**env, "M7A_ADVISOR_ENCOUNTERS_KB": str(one)})


def test_remote_and_local_use_only_matching_excerpts(source):
    state = Snapshot("1-2", 10, 32, 3, None, None, None, (Card(1, "键山雏", 1, 1),), None,
                     page="CHOICE", choices=("乙（未解锁图鉴） + 丙", "乙 / 附加说明"), inventory=("重铸器",),
                     allowed=("pick",))
    excerpts, missing = retrieve(source, state)
    assert not missing
    assert excerpts == {"开拓者": "角色资料", "乙": "效果", "丙": "来自补充库", "冶金炉": "消耗品"}
    assert retrieve(source, replace(state, choices=("丙·特权",)))[1]
    choose = Mock(return_value=dict(t=1, ms=0, rg=0, ops=[]))
    lease = Lease.acquire(PauseController(), 5)
    Session(LocalAdvisor(choose), lambda: 1, 1, kb=source).decide(state, lease)
    assert choose.call_args.args[0].knowledge == excerpts
    client = Mock()
    client.exchange.return_value = dict(ok=True, decision=choose.return_value)
    Session(client, lambda: 1, 1, kb=source).decide(state, lease)
    prompt = client.exchange.call_args.args[0]["prompt"]
    assert json.loads(prompt.split("\n")[-1])["knowledge"] == excerpts
    assert "未解锁图鉴" not in prompt and "无关条目" not in prompt


def test_optional_knowledge_never_crowds_out_board():
    state = Snapshot("1-2", 10, 32, 3, None, None, None, None, None)
    data = dict(knowledge={"条目": "长文本" * 1000}, allowed=["b"], stage="1-2", summary="数据" * 1000)
    msg = request(state, turn=1, epoch=1, timeout=10, state=data)
    facts = json.loads(msg["prompt"].split("\n")[-1])
    assert facts == dict(data, knowledge=None)
    assert len(msg["prompt"]) <= 4000


def frame(page, **fields):
    return SimpleNamespace(page=page, stage="1-3", image=SimpleNamespace(size=(1920, 1080), tobytes=lambda: b""),
                           **fields)


def test_probe_retries_and_never_opens_input_or_advisor(monkeypatch, source):
    choice = frame(Page.CHOICE, choice="4费聘用书", recruitment_cards=[Label("丙", (500, 399))],
                   gold=10, squad_health=75)
    capture = Mock(side_effect=[frame(Page.DISCONNECTED), choice, choice, choice])
    monkeypatch.setenv("M7A_ADVISOR_MODE", "probe")
    monkeypatch.setenv("M7A_ADVISOR_KB_DIR", str(source.sources[0].parent))
    monkeypatch.setattr(adapter, "capture", capture)
    for obj, name in ((entry, "SocketAdvisor"), (entry, "Ledger"), (adapter, "edge_backend")):
        monkeypatch.setattr(obj, name, Mock(side_effect=AssertionError))
    log = Mock()
    assert entry.run(PauseController(), log)
    assert capture.call_count == 4
    summary = log.info.call_args.args[0]
    assert "知识命中 1" in summary and "CHOICE" in summary and "丙" not in summary


def test_probe_exhausts_bad_frames():
    capture = Mock(return_value=frame(Page.CONFLICT))
    with pytest.raises(UnstableFrame):
        probe(capture, PauseController())
    assert capture.call_count == 3


@pytest.mark.parametrize("title", ["选择主角", "请选择主角", "3费聘用书", "选择主角光环", "主角光环", "遭遇节点"])
def test_extra_choice_uses_visible_card(title):
    one, two = Label("普通遭遇", (545, 375)), Label("乙", (920, 375))
    initial = frame(Page.CHOICE, choice=title, recruitment_cards=(one, two), halo_title_label=lambda i: (one, two)[i],
                    encounter_levels=(), gold=8, squad_health=90, choice_confirm=lambda: None,
                    encounter_refresh_count=0, find=lambda *names, **kw: one if one.text in names else None)
    state = read_choice(initial)
    assert state.allowed == ("pick",)
    successor = frame(Page.BATTLE)
    io = Mock()
    io.wait.side_effect = lambda predicate: successor if predicate(successor) else pytest.fail("未确认转场")
    send(Op("pick", 1), state, initial, io)
    io.click.assert_called_once_with(one.point)
    assert receipt(Op("pick", 1), state.facts(), read_choice(successor)) == "verified"


@pytest.mark.parametrize("case", ["ready", "animation", "partial", "different_stage", "other_choice",
                                  "changed_during_wait", "after_tap", "after_tap_partial"])
def test_board_shop_preflight_encounter(monkeypatch, case):
    from tasks.weekly.currency_advisor import preparation

    monkeypatch.setattr(preparation, "sleep", lambda _: None)
    board = frame(Page.BOARD, board_advance=None, preparation_banner=False, gold=39, shop_open=False,
                  halo_preview=lambda: False, reward_orbs=lambda: (), texts=lambda _: (),
                  find=lambda *a, **kw: Label("商店", (1624, 982)))
    board.stage = "1-7"
    levels = ((1, Label("遭遇其一", (667, 390))), (3, Label("遭遇其三", (1252, 390))))

    def encounter(visible):
        return SimpleNamespace(page=Page.CHOICE, stage=None, choice="遭遇节点", encounter_levels=visible,
                               encounter_refresh_count=1, find=lambda *a, **kw: None, gold=None, squad_health=None)

    ready, partial = encounter(levels), encounter(levels[1:])
    first = encounter(())
    if case == "different_stage":
        first.stage = "1-8"
    if case == "other_choice":
        first.choice = "投资环境"
    frames = {"ready": [ready], "animation": [first, partial, ready], "after_tap": [board, first, partial, ready, ready],
              "after_tap_partial": [board, partial], "changed_during_wait": [first, board]}.get(case, [first])
    driver = EdgeMatch(Lease.acquire(PauseController(), 20))
    driver.reset("normal", None, Mock())
    driver.frame = board
    driver._observe = Mock(side_effect=lambda: frames.pop(0) if frames else partial)
    driver._tap = Mock()
    driver.emit = Mock()
    if case in ("ready", "animation", "after_tap"):
        assert driver.prepare_board(visit_shop=True)
        view = driver.observe()
        assert (view.page, view.title, view.stage) == ("CHOICE", "遭遇节点", None)
        assert read_choice(ready).choices == ("遭遇其一", "遭遇其三")
        assert driver.emit.call_args.kwargs["attempts"] == int(case == "after_tap")
    else:
        with pytest.raises(AdvisorError):
            driver.prepare_board(visit_shop=True)
        assert driver._next is None
    assert driver._tap.call_count == int(case.startswith("after_tap"))
    assert driver._observe.call_count <= 8


@pytest.mark.parametrize("case", ["pre_ready", "post_tap_ok", "post_tap_selected",
                                  "post_tap_wrong_stage", "post_tap_other_choice"])
def test_board_shop_preflight_and_post_tap_supply_choice(monkeypatch, case):
    from tasks.weekly.currency_advisor import preparation

    monkeypatch.setattr(preparation, "sleep", lambda _: None)
    board = frame(Page.BOARD, board_advance=None, preparation_banner=False, gold=61, shop_open=False,
                  halo_preview=lambda: False, reward_orbs=lambda: (), texts=lambda _: (),
                  find=lambda *a, **kw: Label("商店", (1624, 982)))
    board.stage = "2-3"
    supply_stage = "2-4" if case == "post_tap_wrong_stage" else "2-3"
    supply_title = "投资环境" if case == "post_tap_other_choice" else "补给阶段"
    supply_sel = (1, 1) if case == "post_tap_selected" else (0, 1)
    supply = SimpleNamespace(
        page=Page.CHOICE, stage=supply_stage, choice=supply_title,
        supply_layout=(250, 605, 960, 1315, 1670),
        supply_selection=lambda: supply_sel,
        find=lambda *a, **kw: None, gold=None, squad_health=None,
    )
    banner_board = frame(Page.BOARD, board_advance=None, preparation_banner=True, gold=61, shop_open=False,
                         halo_preview=lambda: False, reward_orbs=lambda: (), texts=lambda _: (),
                         find=lambda *a, **kw: Label("商店", (1624, 982)))
    banner_board.stage = "2-3"
    frames = [supply] if case == "pre_ready" else [board, banner_board, supply]
    driver = EdgeMatch(Lease.acquire(PauseController(), 20))
    driver.reset("normal", None, Mock())
    driver.frame = board
    driver._observe = Mock(side_effect=lambda: frames.pop(0) if frames else supply)
    driver._tap = Mock()
    driver.emit = Mock()
    if case in ("pre_ready", "post_tap_ok"):
        assert driver.prepare_board(visit_shop=True)
        view = driver.observe()
        assert (view.page, view.title, view.stage) == ("CHOICE", "补给阶段", "2-3")
        assert driver._tap.call_count == int(case == "post_tap_ok")
    else:
        with pytest.raises(AdvisorError):
            driver.prepare_board(visit_shop=True)
        assert driver._next is None
        assert driver._tap.call_count == 1


@pytest.mark.parametrize("case", ["before", "after", "selected", "marked", "wrong_stage", "incomplete", "plan"])
def test_r9u_investment_interrupt(monkeypatch, case):
    from tasks.weekly.currency_advisor import preparation

    monkeypatch.setattr(preparation, "sleep", lambda _: None)
    board = frame(Page.BOARD, preparation_banner=False, gold=32, shop_open=False,
                  find=lambda *a, **kw: Label("商店", (1624, 982)))
    board.stage = "3-2"
    choice = SimpleNamespace(
        page=Page.CHOICE, stage="3-3" if case == "wrong_stage" else None, choice="请选择投资策略",
        investment_confirm=lambda **kw: case == "selected",
        investment_card_point=lambda i: (400 + i * 500, 400),
        find=lambda *a, **kw: case == "marked",
        investment_titles=lambda: ("临时工合约", "治疗星徽套组", None if case == "incomplete" else "采购专员·彩"),
    )
    frames = [] if case == "before" else [board]
    tap = Mock()
    capture = Mock(side_effect=lambda: frames.pop() if frames else choice)
    if case in ("before", "after"):
        assert preparation.switch_panel(capture, tap, board, shop=True, allow_encounter=True) is choice
        assert capture.call_count == 2 + int(case == "after")
    else:
        with pytest.raises(AdvisorError):
            preparation.switch_panel(capture, tap, board, shop=True, allow_encounter=case != "plan")
    assert tap.call_count == int(case != "before")


def test_supply_intro_banner_sets_preparation_banner_only_below_header():
    from tasks.weekly.currency_advisor.edge_perception import Frame
    from PIL import Image

    image = Image.new("RGB", (1920, 1080), (20, 20, 30))
    mid_banner = Frame(image, (Label("粉丝礼物，正在送达！", (960, 480)),))
    assert mid_banner.preparation_banner is True
    choice_header = Frame(image, (Label("补给阶段", (961, 162)),))
    assert choice_header.preparation_banner is False


def test_encounter_reread_does_not_renumber_right_card():
    right = (3, Label("遭遇其三", (1252, 390)))
    current = frame(Page.CHOICE, choice="遭遇节点", a820=True, encounter_levels=(right,),
                    find=lambda *a, **kw: None, encounter_refresh_count=1, gold=None, squad_health=None)
    with pytest.raises(UnstableFrame, match="全部选项"):
        read_choice(current)
    current.encounter_levels = (right, (1, Label("遭遇其一", (667, 390))))
    assert read_choice(current).choices == ("遭遇其一", "遭遇其三")


def test_halo_replace_is_never_accepted_as_pick():
    prompt = frame(Page.HALO_REPLACE, find=lambda *names, **kw: Label("取消", (720, 680)) if "取消" in names else None)
    after = read_choice(prompt)
    assert receipt(Op("pick", 1), {"page": "HALO"}, after) == "no_effect"
    driver = EdgeMatch(Lease.acquire(PauseController(), 5))
    driver.frame = prompt

    def click(f, button, done, message, **kw):
        assert button(f) == (720, 680) and kw["attempts"] == 1
        assert done(frame(Page.HALO)) and not done(frame(Page.BOARD))
        return frame(Page.HALO)

    driver._click_to = click
    driver.advance_page("HALO_REPLACE")
    assert driver._next.page == Page.HALO


def test_confirm_fight_only_when_selected():
    label = Label("确认", (1010, 680))
    prompt = frame(Page.CONFIRM_FIGHT, find=lambda *names, **kw: label)
    state = read_choice(prompt)
    assert state.choices == ("确认出战",)
    io = Mock()
    send(Op("pick", 1), state, prompt, io)
    io.click.assert_called_once_with(label.point)
    assert receipt(Op("pick", 1), state.facts(), read_choice(frame(Page.BATTLE))) == "verified"


def test_partial_event_only_for_new_marks_in_selected_pair():
    cards = tuple((Label(name, (x, 350)), x) for name, x in (("甲", 500), ("乙", 900), ("丙", 1300)))

    def selection(indices):
        return read_choice(frame(Page.DANCE, gold=10, squad_health=80, dance_cards=cards,
                                 employee_event_card_selected=lambda x: x in indices))
    before = selection(set()).facts()
    assert receipt(Op("pick", 2), before, selection({500})) == "partial"
    assert receipt(Op("pick", 2), before, selection({900})) == "unknown"
    assert receipt(Op("pick", 2), before, selection(set())) == "unknown"


def test_action_capture_reconnect_is_bounded(monkeypatch):
    from tasks.weekly import currency_wars as cw
    monkeypatch.setattr(cw.time, "sleep", lambda _: None)
    driver = EdgeMatch(Lease.acquire(PauseController(), 3))
    capture = Mock(side_effect=[TimeoutError(), frame(Page.DISCONNECTED), frame(Page.BATTLE)])
    monkeypatch.setattr(adapter, "capture", capture)
    assert driver.capture_action().page == Page.BATTLE
    capture.side_effect = None
    capture.return_value = frame(Page.DISCONNECTED)
    with pytest.raises(AdvisorError, match="复核"):
        driver.capture_action()
    assert capture.call_count == 6


def test_event_bench_overflow_must_be_same_stage():
    after = Snapshot("1-2", 10, 70, 3, None, None, None, None, None, page="BENCH_FULL", allowed=())
    before = {"page": "RANGER", "stage": "1-2"}
    assert receipt(Op("pick", 1), before, after) == "verified"
    assert receipt(Op("pick", 1), before, replace(after, stage="1-3")) == "unknown"


def test_ambiguous_complete_pair_is_not_authorized_for_repeat():
    cards = tuple((Label(name, (x, 350)), x) for name, x in (("甲", 500), ("乙", 900)))
    initial = frame(Page.DANCE, gold=10, squad_health=80, dance_cards=cards,
                    employee_event_card_selected=lambda x: False)
    before = read_choice(initial)
    initial.employee_event_card_selected = lambda x: True
    assert receipt(Op("pick", 1), before.facts(), read_choice(initial)) == "unknown"


def test_readonly_special_choice_and_knowledge_share_same_decoding(source, monkeypatch):
    choice = frame(Page.CHOICE, choice="3费聘用书", recruitment_cards=[Label("丙", (500, 399))],
                   gold=10, squad_health=75)
    monkeypatch.setenv("M7A_ADVISOR_MODE", "readonly")
    monkeypatch.setenv("M7A_ADVISOR_KB_DIR", str(source.sources[0].parent))
    monkeypatch.setattr(adapter, "capture", lambda: choice)
    monkeypatch.setattr(adapter, "edge_backend", Mock(side_effect=AssertionError))

    def decide(query):
        assert query.knowledge == {"丙": "来自补充库"} and query.scene == "choice_pick"
        return dict(t=query.turn, ms=0, rg=0, ops=[{"pick": 1}])

    monkeypatch.setattr(entry, "SocketAdvisor", lambda _: LocalAdvisor(decide))
    assert entry.run(PauseController(), Mock())


def test_marked_card_recovery_releases_only_unfinished_selection(tmp_path):
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.executor import Wait
    from tasks.weekly.currency_advisor.ledger import Ledger

    cards = tuple((Label(name, (x, 350)), x) for name, x in (("甲", 500), ("乙", 900), ("丙", 1300)))
    current = frame(Page.DANCE, gold=10, squad_health=80, dance_cards=cards,
                    employee_event_card_selected=lambda x: False)
    initial = read_choice(current)
    current.employee_event_card_selected = lambda x: x == 500
    with Ledger(tmp_path / "state", "profile") as journal:
        tx = journal.plan("match", initial.stage, 1, {"pick": 2}, initial.facts())
        journal.transition(tx, "attempted")
        device = Mock()
        game = adapter.EdgeBackend(device, lambda: current)
        runtime = Runtime(game, LocalAdvisor(Mock(side_effect=AssertionError)), PauseController(),
                          journal, "match", wait=Wait(0, 0, 3))
        assert runtime.recover() == "partial"
        assert journal.pending() is None and journal.history("match", initial.stage)[0].status == "partial"
        assert not device.mock_calls


@pytest.mark.parametrize("page", [Page.BLACK_MARKET, Page.REVEAL])
@pytest.mark.parametrize("before", [True, False])
def test_r12_handoff_node_overlays_without_repeating_shop(page, before):
    from tasks.weekly.currency_advisor import preparation

    board = frame(Page.BOARD, preparation_banner=False, gold=10, shop_open=False,
                  find=lambda *a, **kw: Label("商店", (1624, 982)))
    board.stage = "3-6"
    overlay = SimpleNamespace(page=page, stage=None)
    tap = Mock()
    captures = iter([overlay] if before else [board, overlay])
    assert preparation.switch_panel(captures.__next__, tap, board, shop=True, allow_encounter=True) is overlay
    assert tap.call_count == int(not before)
    overlay.stage = "3-7"
    with pytest.raises(AdvisorError):
        preparation.switch_panel(lambda: overlay, tap, board, shop=True, allow_encounter=True)
    assert tap.call_count == int(not before)
