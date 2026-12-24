"""独立启动入口复用上游的模拟云游戏环境。"""

import pytest

from tasks.base import task_steps
from tasks.daily import daily
from tasks.weekly import currency_wars
from tasks.weekly.currency_advisor.launch import launch
from tests.test_tasks.test_cloud_task_mode import currency_wars_game, runner  # noqa: F401
from utils.pause import RunStopRequested


def test_advisor_readonly_uses_existing_session_without_after_finish(runner, monkeypatch):
    monkeypatch.setenv("M7A_GEMINI_ADVISOR", "1")
    runner.cfg.control_backend = "cloud"
    runner.cfg.ui_profile = "pc_1080"
    runner.cfg.browser_type = "edge"
    runner.cfg.after_finish = "Exit"
    assert launch(runner, "currencywarstemp")
    runner.game.connect_to_running_cloud_game.assert_called_once_with()
    runner.CurrencyWars.return_value.start.assert_called_once_with(resume=True)
    runner.game.start.assert_not_called()
    runner.game.stop.assert_not_called()
    runner.game.get_game_controller.assert_not_called()


@pytest.mark.parametrize("action", ["currencywars", "currencywarsloop", "currencywarstemp"])
def test_advisor_rejects_unsupported_entry_before_game_start(runner, monkeypatch, action):
    monkeypatch.setenv("M7A_GEMINI_ADVISOR", "1")
    runner.cfg.control_backend = "local"
    with pytest.raises(task_steps.GameRecoveryError):
        launch(runner, action)
    runner.game.start.assert_not_called()
    runner.game.prepare_local_takeover.assert_not_called()
    runner.CurrencyWars.assert_not_called()


@pytest.mark.parametrize("action", ["currencywars", "currencywarsloop", "weekly", "pause", "resume", "stop"])
def test_v4_match_enters_monitors_and_settles(runner, currency_wars_game, monkeypatch, tmp_path, action):
    from tasks.weekly.currency_advisor import adapter, edge_choices, entry, executor
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.provider import LocalAdvisor
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot
    from utils.pause import PauseController

    runner.CurrencyWars = runner.main.__globals__["CurrencyWars"]
    state = currency_wars_game
    for key, value in dict(GEMINI_ADVISOR="1", ADVISOR_MODE="execute", ADVISOR_STATE=str(tmp_path / "state"),
                           ADVISOR_SCOPE="account", ADVISOR_MATCH="session").items():
        monkeypatch.setenv("M7A_" + key, value)
    for config in (currency_wars.cfg, runner.cfg):
        config.control_backend = "cloud"
        config.browser_type = "edge"
        config.ui_profile = "pc_1080"
    monkeypatch.setattr(currency_wars, "pause_ctl", PauseController())
    monkeypatch.setattr(executor, "sleep", lambda seconds: None)
    requests = []

    def choose(q):
        requests.append(q.scene)
        if q.scene == "prep_plan" and action in ("pause", "stop") and len(requests) == 2:
            if action == "stop":
                currency_wars.pause_ctl.request_stop()
            else:
                currency_wars.pause_ctl.request_pause()
                currency_wars.pause_ctl.request_resume()
        return dict(t=q.turn, ms=0, rg=0, ops=[] if q.scene == "opening_goal" else [{"fight": True}])

    class Backend:
        verify = staticmethod(edge_choices.receipt)

        def read(self):
            if state.page == "board":
                return Snapshot("1-1", 5, 90, 3, None, (1, 1), None, None, None, page="BOARD",
                                pieces=(Piece("F1", "甲", 1, 0, "F"),), allowed=("fight",))
            assert state.page == "battle"
            return Snapshot(None, None, None, None, None, None, None, None, None, page="BATTLE", allowed=())

        def dispatch(self, op, before, check):
            check()
            assert op.code == "fight"
            currency_wars.auto.click_element_with_pos((1818, 750), press_duration=0.1)
            self.transition(before.stage)

    from tasks.weekly.currency_advisor.edge_match import EdgeMatch

    class MatchInput:
        @staticmethod
        def park(check):
            check()

        @staticmethod
        def click(point, check, *, hold=0.1):
            check()
            currency_wars.auto.click_element_with_pos(point, press_duration=hold)

    monkeypatch.setattr(adapter, "capture", currency_wars.CurrencyWars._capture)
    monkeypatch.setattr(EdgeMatch, "_input", lambda self: MatchInput())
    monkeypatch.setattr(entry, "SocketAdvisor", lambda path: LocalAdvisor(choose))

    def backend(capture, *, battle_transition, rewards_pending):
        assert callable(rewards_pending)
        game = Backend()
        game.transition = battle_transition
        return game

    monkeypatch.setattr(adapter, "edge_backend", backend)
    if action == "weekly":
        assert daily.Daily._run_currency_wars()
        currency_wars.cfg.save_timestamp.assert_called_once_with("currencywars_timestamp")
    else:
        if action in ("pause", "stop"):
            currency_wars.pause_ctl.start_in_memory()
            try:
                if action == "stop":
                    with pytest.raises(RunStopRequested):
                        launch(runner, "currencywars")
                    assert state.page == "board" and state.completed == 0
                    return
                assert launch(runner, "currencywars")
            finally:
                currency_wars.pause_ctl.stop_in_memory()
        elif action == "resume":
            monkeypatch.setenv("M7A_ADVISOR_MODE", "resume")
            state.page = "board"
            assert launch(runner, "currencywarstemp")
        elif action == "currencywarsloop":
            runner.pause_ctl.checkpoint.side_effect = [None, None, RunStopRequested()]
            with pytest.raises(RunStopRequested):
                launch(runner, action)
        else:
            assert launch(runner, action)
        runner.game.connect_to_running_cloud_game.assert_called_once_with()
        runner.game.start.assert_not_called()
        runner.game.stop.assert_not_called()
    count = 2 if action == "currencywarsloop" else 1
    assert state.completed == count
    assert requests == ["opening_goal", "prep_plan"] * count + (["prep_plan"] if action == "pause" else [])
    opening = [] if action == "resume" else ["home", "mode", "rank"]
    assert [name for name, _ in state.clicks] == (opening + ["board", "result"]) * count
    with Ledger(tmp_path / "state", "account") as journal:
        saved = journal.load_run()
        assert saved["phase"] == "complete" and saved["outcome"] is True
        if count == 2:
            assert saved["match"] != "session"


@pytest.mark.parametrize("case", ["ok", "unsupported", "disabled", "disconnect", "stopped", "lost", "busy"])
def test_process_lifecycle(runner, monkeypatch, case):
    from contextlib import nullcontext
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor.launch import run

    monkeypatch.setenv("M7A_GEMINI_ADVISOR", "0" if case == "disabled" else "1")
    from utils import runs

    for name in ("EXIT_OK", "EXIT_FAILED", "EXIT_STOPPED", "STATUS_STOPPED", "STATUS_INTERRUPTED", "exit_code_of"):
        setattr(runner, name, getattr(runs, name))
    runner.RunStopRequested = RunStopRequested
    runner.cfg.control_backend = "adb" if case == "unsupported" else "cloud"
    runner.cfg.ui_profile = "pc_1080"
    runner.cfg.browser_type = "edge"
    runner._game_connection = Mock(return_value=nullcontext())
    runner.exit_handler = Mock()
    runner.game.connect_to_running_cloud_game.return_value = case != "disconnect"
    if case == "busy":
        runner.ensure_exclusive_run.side_effect = SystemExit(4)
        with pytest.raises(SystemExit):
            run(runner, "currencywarstemp")
        runner.run_session.finish.assert_called_once_with(4)
    else:
        if case == "stopped":
            runner.pause_ctl.checkpoint.side_effect = RunStopRequested()
        runner.CurrencyWars.return_value.start.return_value = case != "lost"
        code = run(runner, "currencywarstemp")
        assert code == {"ok": 0, "stopped": runner.EXIT_STOPPED}.get(case, 1)
        runner.run_session.finish.assert_called_once_with(code)
    if case in ("unsupported", "disabled", "busy"):
        runner._game_connection.assert_not_called()
    if case not in ("ok", "lost"):
        runner.CurrencyWars.return_value.start.assert_not_called()
    runner.game.start.assert_not_called()
    runner.game.stop.assert_not_called()
    runner.exit_handler.assert_called_once()
    runner.task_power_request.release.assert_called_once()


def test_legacy_completion_rejected_and_borrowed_context_restored(runner, monkeypatch):
    from tasks.weekly.currency_advisor import AdvisorError
    from tasks.weekly.currency_advisor.launch import check_completion

    monkeypatch.setenv("M7A_GEMINI_ADVISOR", "1")
    runner.cfg.control_backend = "cloud"
    runner.cfg.ui_profile = "pc_1080"
    runner.cfg.browser_type = "edge"
    runner.cfg.after_finish = "Shutdown"
    runner.CurrencyWars.return_value.start.side_effect = lambda **kw: check_completion(runner.cfg)
    assert launch(runner, "currencywarstemp")
    with pytest.raises(AdvisorError, match="完成后操作"):
        check_completion(runner.cfg)
