"""整局调度。这里只认识页面事实、局内 Runtime 和持久化接口，不依赖浏览器或配置。"""

from dataclasses import asdict, dataclass
from time import monotonic, sleep
from typing import Callable, Protocol
from uuid import uuid4

from . import AdvisorError, AdvisorTimeout, BoardRewardsPending, PlacementRejected, UnstableFrame, ViewChanged
from .controller import RECOVERY_SECONDS, Runtime
from .ports import Journal, MultiView
from .provider import LocalAdvisor
from .session import Lease
from .checkpoints import Progress, parse_run
from .snapshot import Snapshot


SETTLED_PAGES = {"HOME", "WEEKLY", "MODES", "REWARD_RECEIPT", "REWARD_LIMIT"}
BOARD_PLAN_SECONDS = 360
SHOP_PLAN_SECONDS = 240
# 跨页计划还要在购买后重扫棋盘。实机约第 195 秒才返回棋盘，首扫耗时 71 秒。
COMBINED_SHOP_PLAN_SECONDS = 360
# 整局恢复还可能包含一次换人回滚。实机一次分段拖动曾耗时 40 秒。
SWAP_RECOVERY_SECONDS = 120
ADVISOR_TIMEOUT_WAIT_SECONDS = 120.0
ADVISOR_HEALTH_RETRY_SECONDS = 2.0


@dataclass(frozen=True)
class View:
    page: str
    stage: str | None = None
    title: str = ""
    active: bool = True
    # 节点结果只用于下一轮决策。整局结果由单独的回调在翻页前落盘。
    node_result: str = ""
    decision: bool = False


class Driver(Protocol):
    def reset(self, mode: str, result: bool | None, on_result: Callable[[bool], None]) -> None: ...
    def observe(self) -> View: ...
    def enter(self, resume_only: bool, before_start: Callable[[], None]) -> None: ...
    def prepare_board(self, visit_shop: bool) -> bool: ...
    def close_shop(self) -> None: ...
    def confirm_battle(self, stage: str, mark: Callable[[], None]) -> None: ...
    def advance_page(self, page: str) -> None: ...
    def weekly(self) -> tuple[int, int] | None: ...


class RunJournal(Journal, Protocol):
    def load_run(self) -> dict | None: ...
    def save_run(self, data: dict) -> None: ...


def active_run(journal, series):
    data = journal.load_run()
    state = parse_run(data) if data is not None else None
    if not state or state.phase == "complete":
        if getattr(journal, "is_archived", lambda _: False)(series):
            raise AdvisorError("此标识已有归档，请先用 ledger status 查询，再恢复原断点或使用新的任务组标识")
        return None
    if state.series != series:
        raise AdvisorError("该账号仍有其他整局断点，请用 ledger status 查询并沿用原任务组标识 series 作为 M7A_ADVISOR_MATCH")
    return state


class MatchFlow:
    def __init__(self, driver: Driver, journal: RunJournal, runtime: Callable[[str], Runtime],
                 lease: Lease, *, series: str, mode: str, kind: str, max_weekly=3,
                 node_plans=12, report=lambda message: None):
        self.driver, self.db, self.make_runtime = driver, journal, runtime
        self.lease, self.report = lease, report
        self.max_weekly, self.node_plans = max_weekly, node_plans
        self.resume_only = kind == "resume"
        saved = active_run(journal, series)
        if saved and (saved.mode != mode or not self.resume_only and saved.kind != kind):
            raise AdvisorError("断点模式或任务入口不一致，请使用原入口和原博弈模式续跑")
        if saved:
            self.state = saved
        else:
            # 只有主动接管才允许承接单节点账本，常规新局始终从空上下文开始。
            match = series if self.resume_only and not journal.load_run() else self._new_id(series)
            self.state = Progress(series, match, mode, kind)

    @staticmethod
    def _new_id(series):
        return f"{series}/{uuid4().hex}"

    def _save(self, **fields):
        for key, value in fields.items():
            setattr(self.state, key, value)
        self.db.save_run(asdict(self.state))

    def _check_takeover(self):
        if self.state.phase == "ready" and self.state.kind != "resume":
            raise AdvisorError("发现没有对应断点的局内画面，请确认账号和模式后使用 resume 接管")

    def _result(self, win):
        self._check_takeover()
        if type(win) is not bool or self.state.outcome not in (None, win):
            raise AdvisorError("整局胜负记录冲突，已停止翻页")
        self._save(phase="settling", outcome=win)
        self.report("已确认整局胜利" if win else "已确认整局战败")

    def _time(self, cap):
        self.lease.check()
        return min(cap, self.lease.deadline - monotonic())

    def mark_confirmation(self):
        pending = self.db.pending()
        if (not pending or pending.action != {"fight": True} or pending.match != self.state.match
                or pending.stage != self.state.stage or self.state.confirmation == pending.id):
            raise AdvisorError("未找到可继续的出战请求，未重复确认")
        self._save(confirmation=pending.id)

    def _reconcile(self, runtime):
        swap = self.db.interrupted_swap()
        pending = self.db.pending()
        if pending or swap:
            playing = self.state.phase == "playing"
            if (pending and not swap and playing
                    and pending.before.get("page") == "SHOP"
                    and any(k in pending.action for k in ("b", "rf"))
                    and pending.stage == self.state.stage
                    and hasattr(self.driver, "open_shop_for_reconcile")):
                view = self.driver.observe()
                if view.page == "BOARD" and view.stage == pending.stage:
                    self.driver.open_shop_for_reconcile(pending.stage)
            if (pending and playing and not swap and pending.match == self.state.match
                    and "pick" in pending.action):
                from .investment import precision_reward_baseline
                baseline = precision_reward_baseline(self.db, pending)
                target_stage = baseline[0] if baseline else None
                if pending.before.get("choice_kind") == "补给阶段":
                    from .protocol import Op
                    from .supply_receipt import expected_reward
                    reward = expected_reward(self.db, pending.match, pending.id, pending.before,
                                             Op("pick", pending.action["pick"]))
                    target_stage = reward.stage if reward else None
                if target_stage:
                    view = self.driver.observe()
                    if view.page == "SHOP" and view.stage == target_stage:
                        # 仅在整局续跑时收起遮住工具栏的普通商店，不购买也不提交选项。
                        self.driver.close_shop()
            budget = SWAP_RECOVERY_SECONDS if swap and playing else RECOVERY_SECONDS
            outcome = runtime.recover(timeout=self._time(budget), rollback_swap=playing)
            pending = self.db.pending()
            if (outcome == "unknown" and pending and pending.action == {"fight": True}
                    and pending.stage == self.state.stage and self.state.phase == "playing"
                    and pending.id != self.state.confirmation and self.driver.observe().page == "CONFIRM_FIGHT"):
                # 只完成原请求尚未派发的确认步骤，绝不重按棋盘上的出战按钮。
                self.driver.confirm_battle(pending.stage, self.mark_confirmation)
                outcome = runtime.recover(timeout=self._time(RECOVERY_SECONDS))
            if outcome == "unknown":
                raise AdvisorError("仍有未决动作，请回到原对局页面对账，未重放输入")
            self.report(f"已核对中断动作（{outcome}），将从新画面重新规划")

    def run(self):
        while True:
            self.lease.check()
            s = self.state
            self.driver.reset(s.mode, s.outcome, self._result)
            runtime = self.make_runtime(s.match)
            self._reconcile(runtime)
            if s.phase != "scoring":
                self._play(runtime)
            if s.phase == "complete":
                return True
            if s.phase != "scoring" or s.outcome is None:
                raise AdvisorError("尚未确认整局结果，不能开始下一局")
            self.lease.check()
            completed = s.completed + 1
            if s.kind != "weekly":
                self._save(phase="complete", completed=completed)
                return s.outcome
            if self.driver.observe().page not in SETTLED_PAGES:
                raise AdvisorError("未确认已回到领奖页面，已保留积分核对断点")
            score = self.driver.weekly()
            if score is None:
                self.report("周积分暂未确认，已保留结算核对断点")
                return False
            full = score[0] == score[1]
            if full or completed >= self.max_weekly or s.score is not None and score[0] <= s.score:
                self._save(phase="complete", completed=completed, score=score[0])
                if not full:
                    self.report("周积分未达标、没有增加或无法确认，本次停止继续开局")
                return full
            self.state = Progress(s.series, self._new_id(s.series), s.mode, s.kind,
                                  score=score[0], completed=completed)
            self._save()

    def _play(self, runtime):
        s = self.state

        def count_flow(event):
            record = getattr(self.db, "count_flow", None)
            if record:
                try:
                    record(s.match, event)
                except AdvisorError:
                    self.report("流程指标写入失败，本次统计可能不完整")

        count_flow("runs")
        blocked_view = None
        counts = {}
        placement_replans = set()
        reward_returns = 0
        changes = 0
        prepare_changes = 0
        advisor_timeouts = {}
        stalls = 0
        settlement = previous = None
        for _ in range(512):
            self.lease.check()
            view = self.driver.observe()
            self.lease.check()
            page = view.page
            if view != blocked_view:
                blocked_view = None
            stalls = stalls + 1 if previous == view else 0
            previous = view
            if page in ("NODE_RESULT", "MATCH_RESULT"):
                if settlement is None:
                    settlement = monotonic()
                if monotonic() - settlement >= 180:
                    raise AdvisorError("结算页停留超过 180 秒，已保留断点")
            else:
                settlement = None
            if stalls >= 6:
                count_flow("no_progress_exits")
                raise AdvisorError(f"{page} 连续多次没有进展，已保留断点")

            if page in SETTLED_PAGES and s.outcome is not None:
                self._save(phase="scoring")
                return
            if s.outcome is not None and page != "MATCH_RESULT":
                raise AdvisorError("已记录战果，但尚未确认返回首页，请核对结算页面")
            if not view.active:
                if s.phase == "ready" and s.kind == "weekly" and s.score is None:
                    score = self.driver.weekly()
                    if not score:
                        raise AdvisorError("未能确认周积分，未启动新对局")
                    if score[0] == score[1]:
                        self._save(phase="complete", score=score[0])
                        return
                    self._save(score=score[0])
                    continue
                runtime.session.health(self.lease)
                resume = s.kind == "resume" or s.phase != "ready"

                def before_start():
                    facts = getattr(self.driver, "rank_facts", None)
                    if facts:
                        runtime.remember(effects={"rank": facts})
                    self._save(phase="starting")

                self.driver.enter(resume, before_start)
                continue
            self._check_takeover()
            if s.phase in ("ready", "starting"):
                self._save(phase="playing")
            if view.stage and s.stage != view.stage:
                if self._stage(view.stage) < (self._stage(s.stage) if s.stage else (0, 0)):
                    raise AdvisorError("当前节点早于断点，不能确认属于原局")
                self._save(stage=view.stage)
            if page == "NODE_RESULT" and view.node_result and s.last_node != (view.stage or s.stage):
                node = view.stage or s.stage
                runtime.remember(result={"stage": node, "outcome": view.node_result})
                self._save(last_node=node)
            if not view.decision and page not in ("BOARD", "SHOP", "CHOICE", "HALO", "TEA"):
                self.driver.advance_page(page)
                continue
            if "goal" not in runtime.session.context:
                self._opening(runtime, view)
            if page == "BOARD":
                try:
                    visit = bool(view.stage and (s.shop != view.stage or runtime.revisit_shop(view.stage)))
                    opened = self.driver.prepare_board(visit_shop=visit)
                except ViewChanged:
                    if self.db.pending() or self.db.interrupted_swap():
                        raise
                    prepare_changes += 1
                    if prepare_changes > 2:
                        raise
                    runtime.session.emit("replan", page=page, stage=view.stage, trigger="prepare_board_changed")
                    continue
                prepare_changes = 0
                if opened:
                    continue
            key = view.stage or s.stage or view.title
            if counts.get(key, 0) >= self.node_plans:
                raise AdvisorError("当前节点已达决策次数上限，已停止继续操作")
            runtime.session.plans_left = self.node_plans - counts.get(key, 0)
            runtime.session.blocked_orb_stage = (view.stage if page in ("BOARD", "SHOP")
                and getattr(self.driver, "blocked_orbs", {}).get(view.stage) else None)
            try:
                budget = BOARD_PLAN_SECONDS if page == "BOARD" else 210
                if page == "SHOP":
                    budget = COMBINED_SHOP_PLAN_SECONDS if isinstance(runtime.game, MultiView) else SHOP_PLAN_SECONDS
                result = runtime.step(timeout=self._time(budget), expected_view=(page, view.stage))
            except PlacementRejected:
                # 不延续任何前缀动作。每节点只允许一次新观察，继续受决策数和租约约束。
                if (page not in ("BOARD", "SHOP") or not key or key in placement_replans
                        or self.db.pending() or self.db.interrupted_swap()):
                    raise
                placement_replans.add(key)
                runtime.session.emit("replan", page=page, stage=view.stage, trigger="placement_rejected")
                runtime.refresh()
                continue
            except BoardRewardsPending:
                # 尚未请求顾问，不占节点决策次数，也不重置同一会话的上下文。
                reward_returns += 1
                runtime.session.emit("navigation", op="reward_check", status="pending", stage=view.stage)
                if reward_returns > 2:
                    raise AdvisorError("多次收起商店后仍检测到晶矿，已停止切页并保留棋盘")
                continue
            except ViewChanged:
                blocked_view = None
                runtime.session.emit("replan", page=page, stage=view.stage, trigger="view_changed")
                changes += 1
                if changes > 2:
                    raise
                runtime.refresh()
                continue
            except AdvisorTimeout:
                # 仅处理本轮未派发任何动作（无未决账本）的顾问请求超时；先等网页生成空闲再重问。
                if self.db.pending() or self.db.interrupted_swap():
                    raise
                used = advisor_timeouts.get(key, 0)
                if used >= 1:
                    raise
                advisor_timeouts[key] = used + 1
                runtime.session.emit("replan", page=page, stage=view.stage, trigger="advisor_timeout_wait_idle")
                deadline = monotonic() + min(ADVISOR_TIMEOUT_WAIT_SECONDS, max(0.0, self.lease.deadline - monotonic()))
                recovered_idle = False
                while monotonic() < deadline:
                    self.lease.check()
                    try:
                        runtime.session.health(self.lease)
                        recovered_idle = True
                        break
                    except AdvisorError:
                        sleep(min(ADVISOR_HEALTH_RETRY_SECONDS, max(0.0, deadline - monotonic())))
                if not recovered_idle:
                    raise
                runtime.refresh()
                previous = None
                blocked_view = None
                continue
            except UnstableFrame as exc:
                if self.db.pending() or self.db.interrupted_swap():
                    raise
                if runtime.decision_started:
                    blocked_view = None
                elif blocked_view is None:
                    count_flow("predecision_blocks")
                    blocked_view = view
                runtime.session.emit("replan", page=page, stage=view.stage, trigger="unstable_frame",
                                     diagnosis=exc.diagnosis)
                # 询问前的读帧波动不改变已确认的对话基线。
                if runtime.decision_started:
                    runtime.refresh()
                continue
            finally:
                # 只计算已进入 decide 的计划，包含回复后才失效的计划。
                # 读盘失败仍受独立的同页无进展、切页和整局时限保护。
                if runtime.decision_started:
                    counts[key] = counts.get(key, 0) + 1
            blocked_view = None
            changes = prepare_changes = reward_returns = 0
            if result.status in ("verified", "partial") or (result.status in ("no_effect", "rolled_back", "replan") and result.spent > 0):
                previous = None
            elif result.status == "replan" and result.interrupted and result.interrupted.code == "rf":
                # 免费刷新没有支出；只有本轮确有核销记录才算进展，命中现货未发送不能重置。
                rows = self.db.history(s.match, key)
                turn = (runtime.session.context.get("replan") or {}).get("turn")
                if (rows and rows[-1].status == "verified" and "rf" in rows[-1].action
                        and rows[-1].turn == turn and rows[-1].before.get("refresh_cost") == 0):
                    previous = None
            if (result.status == "budget" and result.interrupted and page in ("BOARD", "SHOP")
                    and result.state.stage == view.stage and not self.db.pending() and not self.db.interrupted_swap()):
                # 已执行的前缀只认账本回执。保持原节点上限和无进展保护，重新计算余额。
                self.report("计划受预算限制，已停止剩余动作并交由顾问重新评估")
                continue
            if result.status == "no_effect" and result.state.page == "HALO_REPLACE":
                self.report("该选择会替换已有光环，已停止提交，等待核对取消按钮")
                continue
            if result.status == "no_effect" and result.state.page in ("BOARD", "BENCH_FULL", "INVENTORY_CRAFT"):
                self.report("动作未生效，已解锁并将从最新盘面重新规划")
                continue
            if result.status == "rolled_back":
                self.report("换人未生效，已回滚并将从最新盘面重新规划")
                continue
            if result.status == "partial":
                self.report("事件已预选，重新核对后再提交" if result.state.choices
                            else "已核实部分生效（合成或装备落点变动），将从最新盘面重新规划")
                continue
            if result.status not in ("verified", "skipped", "replan", "unchanged", "unavailable"):
                raise AdvisorError(f"节点动作未完成（{result.status}），已停止本局")
            if (page == "SHOP" and result.status in ("skipped", "unchanged", "unavailable")
                    and result.state.shop is not None and result.state.occupied is not None
                    and not (result.status == "skipped" and "fight" not in result.state.allowed
                             and getattr(self.driver, "advance_ready", lambda: False)())):
                raise AdvisorError("SHOP 无可执行指令，保留现场，不自动出战或代选")
            if page == "SHOP" and result.status != "replan":
                self._save(shop=view.stage or s.stage)
                self.driver.close_shop()
            elif result.status in ("unchanged", "unavailable", "skipped"):
                raise AdvisorError(f"{page} 无可执行指令，保留现场，不自动出战或代选")
        raise AdvisorError("整局页面切换次数已达上限，已保留现场")

    @staticmethod
    def _stage(value):
        parts = value.split("-")
        if len(parts) != 2 or not all(p.isdecimal() for p in parts):
            raise AdvisorError("节点编号无效，已停止跨节点执行")
        return tuple(map(int, parts))

    def _opening(self, runtime, view):
        session = runtime.session
        session.health(self.lease)
        # 外部顾问在第一次实际决策时一并给出预算。保留进程内策略的开局回调。
        if not isinstance(session.advisor, LocalAdvisor):
            runtime.remember(goal={"mode": self.state.mode, "kind": self.state.kind})
            return
        scene = Snapshot(view.stage or self.state.stage or None, None, None, None, None, None, None, None, None,
                         traits=(self.state.mode, self.state.kind), page=view.page, allowed=())
        _, goal = session.decide(scene, self.lease, scene="opening_goal")
        runtime.remember(goal={"mode": self.state.mode, "ms": goal.spend_limit, "rg": goal.reserve})
        self.report("整局顾问已就绪，后续动作逐轮授权")
