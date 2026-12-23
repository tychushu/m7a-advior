"""独立进程借用现有 Edge。上游 CLI、日常任务和全局完成后设置均不改写。"""

from contextvars import ContextVar
import os
from time import monotonic

ACTIONS = ("currencywarstemp", "currencywars", "currencywarsloop")
_borrowed = ContextVar("advisor_borrowed", default=False)


def check_completion(config):
    """原版入口在任务返回后会执行完成后操作，不能让借用会话触发退出或关机。"""
    if _borrowed.get():
        return
    from utils.runs import effective_after_finish
    from . import AdvisorError

    if effective_after_finish(getattr(config, "after_finish", "None")) not in (None, "None"):
        raise AdvisorError("当前入口设有完成后操作，请改用 python -m tasks.weekly.currency_advisor 启动")


def _validate(host, action):
    if action not in ACTIONS or os.getenv("M7A_GEMINI_ADVISOR") != "1":
        raise host.GameRecoveryError("仅支持已显式启用的 V4 货币战争任务")
    if action != "currencywarstemp" and os.getenv("M7A_ADVISOR_MODE") != "execute":
        raise host.GameRecoveryError("V4 整局需要 execute 模式，只读或续局请使用 currencywarstemp")
    if (host.get_control_backend(host.cfg) != "cloud" or host.cfg.browser_type != "edge"
            or host.get_ui_profile(host.cfg).name != "pc_1080"):
        raise host.GameRecoveryError("V4 需要 Edge 云游戏和简体中文 PC 界面")


def launch(host, action):
    from utils.runs import observe_step, publish_progress

    _validate(host, action)
    publish_progress(phase="launch")
    host.task_power_request.acquire(host.log)
    if not host.game.connect_to_running_cloud_game():
        raise host.GameStartupUnavailable("未连接到正在运行的 Edge 云游戏")
    publish_progress(phase="execute")
    war = host.CurrencyWars()
    loop = action == "currencywarsloop"

    def play():
        while True:
            host.pause_ctl.checkpoint()
            host.telemetry.track_task_start(action)
            started = monotonic()
            success = False
            try:
                result = war.start(loop=True) if loop else war.start(resume=action == "currencywarstemp")
                success = result is not False
            finally:
                host.telemetry.track_task_complete(action, success, monotonic() - started)
            if not loop:
                return success

    token = _borrowed.set(True)
    try:
        result = observe_step(action, play)()
    finally:
        _borrowed.reset(token)
    publish_progress(phase="finish")
    return result


def run(host, action):
    """复用 M7A 的运行锁、设备配置、控制文件和退出码，不调用 game.start/stop。"""
    code = host.EXIT_FAILED
    try:
        _validate(host, action)
        host.first_run()
        host.ensure_exclusive_run()
        host.pause_ctl.start()
        with host._game_connection(action):
            if launch(host, action):
                code = host.EXIT_OK
    except host.RunStopRequested:
        host.run_session.note(status=host.STATUS_STOPPED)
        code = host.EXIT_STOPPED
    except KeyboardInterrupt:
        host.run_session.note(status=host.STATUS_INTERRUPTED, error="手动停止")
    except SystemExit as error:
        code = host.exit_code_of(error)
        raise
    except Exception as error:
        safe = isinstance(error, (host.GameRecoveryError, host.GameStartupUnavailable))
        message = str(error) if safe else type(error).__name__
        host.log.error(f"V4 任务已停止：{message}")
        host.run_session.note(error=message)
    finally:
        try:
            host.task_power_request.release(host.log)
        finally:
            try:
                host.exit_handler()
            finally:
                host.run_session.finish(code)
    return code
