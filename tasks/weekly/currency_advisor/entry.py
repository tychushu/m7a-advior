"""M7A 组合入口。环境变量、全局对象和外部路径只在这里装配。"""

import os
from pathlib import Path

from . import AdvisorError, StalePlan, adapter, objectives
from .controller import Runtime, analyze
from .control import as_control
from .knowledge import configured_source
from .ledger import Ledger
from .match import MatchFlow, active_run
from .session import Lease
from .telemetry import Stats
from .transport import SocketAdvisor


def _session_settings(saved=None):
    rounds = os.getenv("M7A_ADVISOR_SESSION_ROUNDS", "128")
    if not rounds.isdecimal() or len(rounds) > 3 or not 1 <= int(rounds) <= 999:
        raise AdvisorError("请将 M7A_ADVISOR_SESSION_ROUNDS 设为 1 到 999 的整数")
    memo = os.getenv("M7A_ADVISOR_MEMO", "").strip()
    if len(memo) > 240:
        raise AdvisorError("顾问备忘最多 240 个字符")
    rotation = os.getenv("M7A_ADVISOR_ROTATE_ON_PLANE", "0")
    if rotation not in ("0", "1"):
        raise AdvisorError("M7A_ADVISOR_ROTATE_ON_PLANE 只接受 0 或 1")
    goals = (saved or {}).get("objectives") or objectives.load(os.getenv("M7A_ADVISOR_GOALS", "").strip())
    return dict(limit=int(rounds), memo=memo, rotate_on_plane=rotation == "1", objectives=goals)


def run(control, log, limit=None, *, owner=None, takeover=True, weekly=False, loop=False):
    from utils import paths

    if owner is not None and not weekly:
        from ..currency_wars import cfg
        from .launch import check_completion

        check_completion(cfg)
    control = as_control(control)
    mode = os.getenv("M7A_ADVISOR_MODE", "readonly")
    if not takeover and mode != "execute":
        raise AdvisorError("常规入口需要显式授权整局执行")
    stats = Stats.from_env(log.info)
    kb = None
    if mode != "recover":
        try:
            kb = configured_source(os.environ)
        except (OSError, ValueError) as exc:
            raise AdvisorError("请核对两份顾问知识库，并运行 scripts/check_kb_health.py 检查") from exc
    if mode == "probe":
        from .probe import probe

        report = probe(adapter.capture, control, kb=kb, timeout=min(15, limit or 15))
        log.info(report.summary())
        return True
    advisor = SocketAdvisor(os.getenv("M7A_ADVISOR_SOCKET", ""))
    if mode == "readonly":
        advice = analyze(adapter.readonly_capture, control, advisor=advisor, emit=stats, kb=kb,
                         timeout=min(45, limit or 45), **_session_settings())
        if advice.ops and advice.ops[0].code in ("pick", "reroll"):
            op = advice.ops[0]
            label = "建议选项" if op.code == "pick" else "建议免费重选方向"
            log.info(f"V4 只读建议：{label} {op.arg}。未执行游戏操作。")
            return True
        if advice.ops and advice.ops[0].code == "skip":
            log.info("V4 只读建议：跳过当前选项。未执行游戏操作。")
            return True
        columns = "、".join(map(str, advice.columns)) or "无"
        log.info(f"V4 只读建议：最多支出 {advice.spend_limit}，保留 {advice.reserve} 金币，"
                 f"建议购买列：{columns}。未执行游戏操作。")
        return True
    if mode not in ("execute", "recover", "resume", "step"):
        raise AdvisorError("未知的 M7A_ADVISOR_MODE，未执行操作")
    scope = os.getenv("M7A_ADVISOR_SCOPE", "").strip()
    match = os.getenv("M7A_ADVISOR_MATCH", "").strip()
    if not scope or not match:
        raise AdvisorError("执行与对账需要固定的账号实例标识 M7A_ADVISOR_SCOPE 和本局标识 M7A_ADVISOR_MATCH")
    directory = Path(os.getenv("M7A_ADVISOR_STATE", str(Path(paths.data_dir()) / "currency_advisor")))
    with Ledger(directory, scope) as journal:
        saved = active_run(journal, match)
        if mode == "step":
            if not takeover or weekly or loop:
                raise AdvisorError("受控单步仅允许 currencywarstemp 入口")
            return _step(saved, journal, control, log, limit, advisor, kb, stats)
        if mode != "recover":
            full = not takeover or mode == "resume"
            plans = os.getenv("M7A_ADVISOR_MAX_PLANS", "12" if full else "1")
            if not plans.isdecimal() or len(plans) > 2 or not 1 <= int(plans) <= 12:
                raise AdvisorError("请将 M7A_ADVISOR_MAX_PLANS 设为 1 到 12 的整数")
            if full:
                kind = "resume" if takeover else "weekly" if weekly else "loop" if loop else "single"
                return _run_match(owner, control, log, limit, journal, match, kind, int(plans), advisor, kb, stats)
            if saved:
                raise AdvisorError("还有未完成的整局，请用 resume 续跑或 recover 对账")
        runtime = Runtime(adapter.edge_backend(), advisor, control, journal, saved.match if saved else match,
                          kb=kb, emit=stats, **(_session_settings() if mode != "recover" else {}))
        if mode == "recover":
            tx = os.getenv("M7A_ADVISOR_CONFIRMED_NO_EFFECT")
            if tx is not None and (not tx.isdecimal() or len(tx) > 19):
                raise AdvisorError("请指定已人工核对未生效的交易编号")
            pending = journal.pending()
            status = runtime.recover(timeout=min(15, limit or 15),
                                     confirmed_no_effect=int(tx) if tx else None)
            if status == "partial" and pending and "pick" in pending.action:
                raise AdvisorError("已核实事件预选，尚未确认提交，请重新授权原选项")
            if status == "partial":
                raise AdvisorError("已确认合成成功，装备仍在背包。已记录扣料，请重新规划穿戴")
            if status == "unknown":
                raise AdvisorError("证据不足，保留交易锁。请核对账号、对局与原页面")
            log.info(f"V4 对账已完成（{status}），未重放输入")
            return True
        result = runtime.drive(max_plans=int(plans), timeout=min(90, limit or 90))
        if result.status == "partial" and result.state.choices:
            raise AdvisorError("事件已预选，尚未提交，请重新核对选项")
        if result.status == "partial":
            raise AdvisorError("已完成合成，装备仍在背包。已停止后续动作，请重新规划穿戴")
        if result.status == "unavailable":
            raise AdvisorError("当前页面没有可验证的执行动作，未发送输入。请切回只读模式核对")
        log.info(f"V4 当前计划结束（{result.status}），已核实支出 {result.spent} 金币。未自动推进下一节点。")
        if result.status not in ("verified", "skipped", "replan"):
            raise AdvisorError("当前计划未完成，已停止后续动作")
        return True


def _step(saved, journal, control, log, limit, advisor, kb, stats):
    from ..currency_wars import cfg
    from . import detail, step
    from .edge_input import input_guard

    step.check_run(saved, cfg.currencywars_type, journal)
    lease = Lease.acquire(control, min(90, limit if limit is not None else 90))
    settings = _session_settings(journal.load_context(saved.match))
    with input_guard(lease.check):
        lease.check()
        frame = adapter.capture()
        lease.check()
        page = frame.page.name
        if frame.stage != saved.stage or (page not in step.PAGES and frame.page not in detail.PANELS):
            raise AdvisorError("单步页面或节点与断点不符，未派发输入")
        view = (page, saved.stage)
        game = adapter.edge_backend(expected_view=view)
        runtime = Runtime(game, advisor, control, journal, saved.match, kb=kb, emit=stats,
                          single_step=True, **settings)
        result = runtime.step(expected_view=view, timeout=min(90, limit or 90))
    if result.status not in ("verified", "skipped"):
        raise AdvisorError(f"单步未完成（{result.status}），已停止，原整局断点保留")
    log.info(f"V4 单步结束（{result.status}），已核实支出 {result.spent} 金币，原整局断点保留")
    return True


def _run_match(owner, control, log, limit, journal, series, kind, plans, advisor, kb, stats):
    from .edge_input import input_guard
    from .. import currency_wars as cw
    from .edge_match import EdgeMatch

    mode = cw.cfg.currencywars_type
    if mode not in ("normal", "overclock") or cw.cfg.currencywars_rank_difficulty not in (
            "lowest", "current", "highest", cw.strategy.PROMOTION_CAP_DIFFICULTY):
        raise AdvisorError("货币战争模式或职级难度配置无效")
    lease = Lease.acquire(control, limit if limit is not None else float("inf"))
    for attempt in range(3):
        driver = EdgeMatch(lease)
        driver.emit = stats

        def factory(match):
            backend = adapter.edge_backend(
                driver.capture_action,
                battle_transition=lambda stage: driver.battle_transition(stage, flow.mark_confirmation),
            )
            return Runtime(backend, advisor, control, journal, match, kb=kb, emit=stats,
                           confirm_rewards=driver.rewards.confirm, **_session_settings(journal.load_context(match)))

        flow = MatchFlow(driver, journal, factory, lease, series=series, kind=kind, mode=mode,
                         node_plans=plans, max_weekly=cw.MAX_WEEKLY_MATCHES, report=log.info)
        try:
            with cw.screenshot_retry_timeout(cw.CAPTURE_SECONDS), input_guard(lease.check):
                success = flow.run()
            if owner and kind == "loop":
                owner._loop_matches += 1
                log.info(f"V4 循环第 {owner._loop_matches} 局已结算")
            return success
        except cw.CurrencyWarsReceiptTimeout as error:
            page = driver.frame.page.name if driver.frame else "未知页面"
            raise AdvisorError(f"{page} 导航回执超时，已停止输入，请核对当前界面和断点") from error
        except StalePlan:
            if attempt == 2 or control.control_epoch == lease.generation:
                raise
            control.checkpoint()
            lease = Lease(control, control.control_epoch, lease.deadline)
            log.info("控制权已恢复，将核对断点并重新识别当前画面")
        except AdvisorError as error:
            if (kind != "weekly" or not driver.frame or driver.frame.page not in (cw.Page.HOME, cw.Page.WEEKLY)
                    or journal.pending() or journal.interrupted_swap()):
                raise
            log.warning(f"V4 周常未完成，已保留断点并跳过本次任务（{error}）")
            return False
        finally:
            if owner:
                owner.result, owner.screenshot = driver.result, driver.screenshot
                owner.weekly_score = driver.weekly_score
