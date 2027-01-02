"""只读探测和有账本的执行入口共用同一 V4 协议，互不授予游戏输入能力。"""

from dataclasses import replace
from itertools import count
from threading import Lock
import os
import time

from . import AdvisorError, InvalidPlan, StalePlan, ViewChanged, affixes, step as controlled
from .control import as_control
from .context import board_context
from . import economy
from .executor import Executor, Result, Wait, read_before_input, record_rejection, recover
from .adapter import _same_snapshot
from .planner import History, validate
from .ports import Advisor, Backend, Continuation, Control, Inspection, Journal, MultiView, Preparation, ScanStore
from .protocol import Advice, scene_for
from .provider import LocalAdvisor
from .session import Lease, Session
from .snapshot import Snapshot
from .transport import SocketAdvisor


# 实机一次多帧读盘可能需要约 3 秒，给 16 次回执观察留出余量，仍受任务总时限限制。
RECOVERY_SECONDS = 60


def analyze(capture, pause, *, timeout: float = 45.0, advisor=None, **options) -> Advice:
    """只读接管。capture 可提供独立快照或原生帧，无需账本和写入后端。"""
    lease = Lease.acquire(pause, min(timeout, 60))
    if advisor is None:
        advisor = SocketAdvisor(os.environ.get("M7A_ADVISOR_SOCKET", ""))
    turn = time.time_ns() // 1_000_000
    session = Session(advisor, count(turn).__next__, lease.generation, **options)
    session.health(lease)
    before = capture()
    snapshot = before if isinstance(before, Snapshot) else Snapshot.from_frame(before)
    _, advice = session.decide(snapshot, lease)
    after = capture()
    if isinstance(before, Snapshot):
        stable = after == snapshot
    else:
        stable = (not isinstance(after, Snapshot) and Snapshot.from_frame(after) == snapshot
                  and snapshot.same_positions(before, after))
    if not stable:
        raise StalePlan("盘面已变化，已丢弃旧建议")
    lease.check()
    return advice


class Runtime:
    """一局一个实例。每次 step 至多请求一份计划，重规划交由调用者按页面驱动。"""

    def __init__(self, game: Backend, advisor: Advisor | LocalAdvisor, control: Control, journal: Journal,
                 match: str, *, wait=Wait(), confirm_rewards=None, **options):
        if not match:
            raise AdvisorError("必须指定稳定的对局标识")
        control = as_control(control)
        self.game, self.control, self.journal, self.match = game, control, journal, match
        self.wait = wait
        self.confirm_rewards = confirm_rewards
        self.session = Session(advisor, journal.next_turn, journal.next_epoch(),
                               context=journal.load_context(match), **options)
        if self.session.objectives and "objectives" not in self.session.context:
            self.session.context["objectives"] = self.session.objectives
            journal.save_context(match, self.session.context)
        if isinstance(game, Inspection):
            if isinstance(journal, ScanStore):
                game.configure_inspection(self.session.emit, journal.load_scan(match),
                                          lambda data: journal.save_scan(match, data))
            else:
                game.configure_inspection(self.session.emit, {}, None)
        if hasattr(game, "bind_hero_history") and not self.session.single_step:
            game.bind_hero_history(lambda: journal.history(match, "", all_stages=True))
        self.session.save_effects = lambda effects: self.remember(effects=effects)
        self._lock = Lock()
        self._shop_checkpoint = None
        self._generation = control.control_epoch
        self.decision_started = False
        self._last = None

    def _lease(self, timeout):
        lease = Lease.acquire(self.control, timeout)
        if lease.generation != self._generation:
            self._generation = lease.generation
            self.invalidate()
        epoch = self.session.epoch
        return replace(lease, active=lambda: self.session.epoch == epoch)

    def refresh(self):
        """画面变化时重发完整事实，保持同一局的会话与控制代次。"""
        self._shop_checkpoint = None
        self.session.refresh()
        self._last = None

    def invalidate(self):
        """显式接管或恢复时丢弃上下文基准，旧操作不得续跑。"""
        self.session.epoch = self.journal.next_epoch()
        self._shop_checkpoint = None
        self.session.reset()
        if hasattr(self.game, "clear_inspection"):
            self.game.clear_inspection()
        self._last = None
        self.session.emit("invalidate")

    def remember(self, *, result=None, **facts):
        if facts.keys() - {"goal", "summary", "memo", "effects", "investments", "halo", "drops", "orb_drops", "hp_delta", "hp_history", "replan", "_budget", "_contract", "_economic_review", "_level_watch", "_shop_window", "_terminal_review"}:
            raise AdvisorError("不支持的局内状态字段")
        context = self.session.context | facts
        if result is not None:
            context["results"] = [*context.get("results", []), result][-3:]
        self.journal.save_context(self.match, context)
        self.session.context = context
        self._last = None

    def recover(self, timeout=RECOVERY_SECONDS, *, confirmed_no_effect=None, rollback_swap=False):
        if not self._lock.acquire(blocking=False):
            raise AdvisorError("顾问正在执行，不能同时对账")
        try:
            self.invalidate()
            lease = replace(self._lease(timeout), timeout_message="对账超时，未确认动作结果，请保留现场并核对原对局")
            pending = self.journal.pending()
            status = recover(self.game, self.journal, self.match, lease.check, self.wait,
                             confirmed_no_effect=confirmed_no_effect, emit=self.session.emit)
            if status == "unknown" and rollback_swap and not self.journal.pending():
                executor = Executor(self.game, self.journal, self.match, lease.check,
                                    wait=self.wait, emit=self.session.emit)
                status = executor.restore_swap()
            if status == "verified" and pending and "pick" in pending.action:
                self._remember_pick(pending.before, pending.action["pick"])
            return status
        finally:
            self._lock.release()

    def revisit_shop(self, stage):
        if not stage or not isinstance(self.game, MultiView):
            return False
        window = economy.shop_window(stage, self.journal.history(self.match, stage))
        if not window or self.session.context.get("_shop_window") == window:
            return False
        self.session.emit("shop_revisit", stage=stage, trigger=window[2], tx=window[1])
        return True

    def _remember_pick(self, before, index):
        kind = before["choice_kind"]
        if kind in ("投资环境", "请选择投资策略", "投资策略"):
            name = before["choices"][index - 1]
            extra = {"_contract": "pending"} if name.startswith("临时工合约") else {}
            self.remember(investments=[*self.session.context.get("investments", []), name][-12:], **extra)
        elif before.get("page") == "DRAGON_CLEANSE":
            name = before["choices"][index - 1]
            self.remember(effects=affixes.cleanse(self.session.context.get("effects"), before, name))
        elif kind == "主角光环":
            self.remember(halo={"target": before["halo_target"], "name": before["choices"][index - 1]})

    def step(self, *, scene=None, timeout=180, reason="", expected_view=None) -> Result:
        if not self._lock.acquire(blocking=False):
            raise AdvisorError("顾问已有在途操作")
        try:
            return self._step(scene, timeout, reason, expected_view=expected_view)
        finally:
            self._lock.release()

    def drive(self, *, max_plans: int, timeout=180) -> Result:
        """可选的有界重规划。只在本节点发生可核对变化且明确需要重规划时继续。"""
        if self.session.single_step:
            raise AdvisorError("受控单步不能自动续接")
        if type(max_plans) is not int or not 1 <= max_plans <= 12:
            raise AdvisorError("一次节点驱动只允许 1 到 12 份计划")
        if not self._lock.acquire(blocking=False):
            raise AdvisorError("顾问已有在途操作")
        try:
            lease = self._lease(timeout)
            seen = set()
            spent = 0
            expected = None
            for index in range(max_plans):
                lease.check()
                result = self._step(None, timeout, "", expected=expected, lease=lease, seen=seen)
                spent += result.spent
                if (index + 1 == max_plans or result.state in seen
                        or any(result.state.stage != state.stage for state in seen)):
                    break
                if result.status == "replan":
                    expected = result.state
                elif (result.status == "verified" and self._last and isinstance(self.game, Continuation)
                      and self.game.advance(self._last[1], result.state, lease.check)):
                    expected = result.state if result.state.choices else None
                else:
                    break
            return replace(result, spent=spent)
        finally:
            self._lock.release()

    def _step(self, scene, timeout, reason, *, expected=None, lease=None, seen=None, expected_view=None):
        self.decision_started = False
        lease = lease or self._lease(timeout)
        lease.check()
        if self.journal.pending() or self.journal.interrupted_swap():
            raise AdvisorError("存在未决交易，请先对账")
        prepared = isinstance(self.game, Preparation) and expected is None
        checkpoint, self._shop_checkpoint = self._shop_checkpoint, None
        quick = None
        if prepared:
            self.session.health(lease)
            if (checkpoint and expected_view == ("SHOP", checkpoint[0].stage)
                    and not self.session.single_step and not self.session.blocked_orb_stage):
                quick = self.game.continue_shop(checkpoint, lease.check)
            if not quick:
                self.game.prepare(lease.check)
            lease.check()
        if quick:
            physical, state = quick
            self.session.emit("shop_fast", stage=state.stage, status="verified")
        else:
            physical = self.game.read()
            state = self.game.planning_view(physical) if prepared and isinstance(self.game, MultiView) else physical
        lease.check()
        if expected_view is not None:
            page, stage = expected_view
            preview = page == "HALO" and state.choice_kind == "主角人选"
            returned = (page == "BOARD" and state.page == "HALO" and state.choice_kind == "主角光环"
                        and bool(state.halo_target) and getattr(self.game, "returned_hero", None) == state.halo_target)
            matches = controlled.matches_page(page, state.page) if self.session.single_step else state.page == page
            if (not matches and not preview and not returned) or (stage and state.stage != stage):
                raise ViewChanged("准备期间节点或页面已变化")
        if seen is not None:
            if any(old.stage != state.stage for old in seen):
                raise StalePlan("续接期间节点已变化")
            if state in seen:
                return Result("unchanged", state)
            seen.add(state)
        if expected is not None and state != expected:
            raise StalePlan("重规划前盘面已变化，请重新接管")
        if self.session.single_step:
            if not expected_view or not expected_view[1] or physical != state:
                raise AdvisorError("受控单步需要同一节点的当前页面")
            state = controlled.restrict(state)
        if not state.stage:
            raise AdvisorError("未确认当前节点")
        effects = affixes.observed_effects(self.session.context.get("effects"), state.stage,
                                           state.enemy_affixes, "screen")
        if effects != self.session.context.get("effects", {}):
            self.remember(effects=effects)
        confirmed = self.confirm_rewards(state) if self.confirm_rewards and not quick else ()
        if confirmed:
            self.remember(orb_drops=[*self.session.context.get("orb_drops", []), [state.stage, confirmed]][-3:])
        if not state.allowed:
            if self.session.single_step and state.page == "SHOP" and not state.empty:
                raise AdvisorError("单步商店未确认空备席或可合成角色，请用 resume 核对完整棋盘")
            return Result("unavailable", state)
        if state.page == "BENCH_FULL":
            scene = "roster_adjust"
        if ((scene == "choice_pick" and not (state.choices or state.rerolls or "skip" in state.allowed))
                or (scene == "roster_adjust" and state.page != "BENCH_FULL" and state.capacity and state.capacity[0] >= state.capacity[1])
                or (state.allowed == ("b",) and not state.shop)):
            return Result("skipped", state)
        if scene is None and (state.choices or state.page in ("CHOICE", "HALO")):
            scene = "choice_pick"
        if scene is None and state.shop is not None and not self.session.single_step and (state.pieces or physical != state):
            scene = "prep_plan"
        if self._last == (scene, state):
            self.session.emit("deduplicated")
            return Result("unchanged", state)
        records = self.journal.history(self.match, state.stage)
        history = History.read(records)

        if not quick and state.occupied is not None:
            previous = self.session.context.get("summary")
            bought = set(history.bought)
            if isinstance(previous, dict) and previous.get("stage") and previous["stage"] != state.stage:
                bought.update(History.read(self.journal.history(self.match, previous["stage"])).bought)
            updates = board_context(state, self.session.context, bought, confirmed)
            if any(self.session.context.get(k) != v for k, v in updates.items()):
                self.remember(**updates)

        # 只在整局备战启用跨节点预算。单步、只读与选择页不继承可执行报价。
        self.session.economy = {}
        if (self.session.plans_left is not None and not self.session.single_step
                and scene_for(state, scene) == "prep_plan"):
            eco = economy.summarize(state, records, history, self.session.context.get("_budget"), quick=bool(quick))
            if "cost" in eco:
                watch = self.session.context.get("_level_watch")
                if not watch or watch["to"] != eco["to"]:
                    watch = dict(stage=state.stage, to=eco["to"], gap=eco["gap"])
                    self.remember(_level_watch=watch)
                if watch["stage"] != state.stage:
                    eco["watch"] = [watch["stage"], watch["gap"], eco["gap"]]
            contract = self.session.context.get("_contract")
            if contract and eco and not quick:
                if contract == "pending":
                    contract = state.stage
                    self.remember(_contract=contract)
                if contract == state.stage:
                    eco["contract"] = "已识别" if "project" in eco else "未识别，不能预支投影收益"
                else:
                    self.remember(_contract=None)
            self.session.economy = eco
            if state.shop is not None:
                self.session.emit("shop_opportunity", stage=state.stage, status=eco.get("rf", "blocked"),
                                  gold=state.gold, refresh_cost=state.refresh_cost,
                                  free_refreshes=state.free_refreshes, targets=len(eco.get("targets", ())))
            if eco:
                self.session.emit("economy", stage=state.stage, gold=state.gold, **eco)

        def preflight(plan, turn):
            if quick and len(plan.ops) > 1 and any(op.code == "b" for op in plan.ops):
                raise InvalidPlan("ops", "快速商店仅选一个购买列，购后重新核盘")
            if self.session.single_step:
                controlled.validate(plan)
            if scene == "opening_goal" and plan.ops:
                raise InvalidPlan("ops", "开局目标不能派发动作")
            if scene == "choice_pick" and any(o.code not in ("pick", "reroll", "skip") for o in plan.ops):
                raise InvalidPlan("ops", "选项页面只允许选取、重选和跳过")
            if any(r.status in ("rejected", "no_effect") and r.reason in ("illegal_move", "target_occupied")
                   and r.before == state.facts() and r.action in [o.wire() for o in plan.ops] for r in records):
                raise StalePlan("同一盘面已驳回该动作")
            if any(r.status == "no_effect" and (r.after or {}).get("page") == "HALO_REPLACE"
                   and r.before == state.facts() and r.action in [o.wire() for o in plan.ops] for r in records):
                raise InvalidPlan("pick", "该选择会替换已有光环，请更换目标或跳过")
            try:
                validate(plan, state, history)
            except InvalidPlan as error:
                record_rejection(self.journal, self.match, state, turn, error)
                raise

        blocked = history.active_blocked_crafts(state)
        advised_state = state
        if blocked:
            blocked_pairs = {b.parts for b in blocked}
            remaining_recipes = tuple(r for r in state.recipes if tuple(sorted(r[:2])) not in blocked_pairs)
            remaining_allowed = tuple(a for a in state.allowed if a != "craft" or remaining_recipes)
            advised_state = replace(state, recipes=remaining_recipes, allowed=remaining_allowed)
        receipts = [(r.turn, r.action, r.status, r.reason) for r in records[-8:]]
        if blocked:
            by_turn = {b.turn: b for b in blocked}
            receipts = [
                (turn, action, status,
                 f"{by_turn[turn].substage}:{reason};suppressed_same_bag"
                 if turn in by_turn and status == "no_effect" and "craft" in action and "suppressed_same_bag" not in (reason or "")
                 else reason)
                for turn, action, status, reason in receipts
            ]
            seen_turns = {turn for turn, *_ in receipts}
            for b in blocked:
                if b.turn not in seen_turns:
                    receipts.append((b.turn, {"craft": [*b.parts, ""]}, "no_effect",
                                     f"{b.substage}:{b.reason};suppressed_same_bag"))
        self.session.receipts = receipts
        if not prepared:
            self.session.health(lease)
        # 备战计划和选项请求受当前租约与宿主时限共同约束。
        socket_long = (not self.session.single_step and isinstance(self.session.advisor, SocketAdvisor)
                       and scene_for(advised_state, scene) in ("prep_plan", "choice_pick"))
        self.session.shop_only = bool(quick)
        self.decision_started = True
        turn, plan = self.session.decide(advised_state, lease, scene=scene, reason=reason, validate=preflight,
                                         timeout=150 if socket_long else 45)
        lease.check()
        eco = self.session.economy
        changes = {}
        if eco:
            saved = self.session.context.get("_budget")
            estimate = economy.roll_costs(plan, state)
            if estimate and estimate[1] and state.level and (not saved or saved["stage"] != state.stage):
                changes["_budget"] = dict(stage=state.stage, level=state.level, reserve=plan.reserve,
                                           roll_cap=eco["roll"] + estimate[1])
            if self.session._reviewed_refresh == state.stage and self.session.context.get("_economic_review") != state.stage:
                changes["_economic_review"] = state.stage
        def remember_change(reason, **fields):
            goals = dict.fromkeys(op.code for op in plan.ops)
            refresh = next((list(op.arg[1:]) for op in plan.ops if op.code == "rf"), [])
            if refresh:
                fields["refresh_targets"] = refresh
            self.remember(replan=dict(stage=state.stage, turn=turn, reason=reason,
                                      goals=list(goals), **fields))

        latest = read_before_input(self.game, lease.check, self.wait)
        if not _same_snapshot(latest, physical):
            if plan.ops and latest.stage == state.stage:
                remember_change("response_view_changed", spent=0)
            self.refresh()
            if (plan.ops and plan.ops[0].code == "mv" and latest.stage == physical.stage
                    and latest.page == physical.page and plan.ops[0].arg[1] in {p.slot for p in latest.pieces}):
                error = InvalidPlan("mv", "target_occupied", plan.ops[0])
                record_rejection(self.journal, self.match, latest, turn, error)
                self.session.emit("action", op="mv", status="rejected")
            raise ViewChanged("顾问响应期间盘面已变化")
        if eco and state.shop is not None and not quick:
            window = economy.shop_window(state.stage, records)
            if window and self.session.context.get("_shop_window") != window:
                self.remember(_shop_window=window)
        if (self.session.terminal_reviewed
                and self.session.context.get("_terminal_review") != self.session.terminal_reviewed):
            self.remember(_terminal_review=self.session.terminal_reviewed)
        if quick and not plan.ops:
            self._last = None
            self.session.emit("shop_fast", stage=state.stage, status="return_board")
            return Result("replan", physical)
        if quick and plan.ops[0].code == "b":
            # 仅提交已在实时商店选中的购买，若切页后任一事实变化，整份计划作废。
            self.game.prepare(lease.check)
            physical = self.game.read()
            combined = self.game.planning_view(physical)
            if ("b" not in combined.allowed or not _same_snapshot(replace(combined, allowed=state.allowed), state)):
                raise ViewChanged("商店购买前复核出现盘面变化")
            state = combined
        step_reserve = 35.0 if (timeout >= 180 and self.wait.interval > 0) else 0.0
        executor = Executor(self.game, self.journal, self.match, lease.check,
                            wait=self.wait, emit=self.session.emit,
                            remaining=lease.remaining, step_reserve=step_reserve)
        try:
            result = executor.run(plan, state, turn, physical=physical, single_step=self.session.single_step)
        except ViewChanged:
            if not self.journal.pending() and not self.journal.interrupted_swap():
                remember_change("view_changed")
            raise
        if changes:
            if "_budget" in changes and economy.totals(self.journal.history(self.match, state.stage))["roll"] <= eco["roll"]:
                changes.pop("_budget", None)
            if changes:
                self.remember(**changes)
        if result.status == "verified" and plan.ops and plan.ops[0].code == "pick":
            self._remember_pick(state.facts(), plan.ops[0].arg)
        if (result.status == "replan" and result.reason in ("refresh_limit", "batch_finished")
                and len(plan.ops) == 1 and plan.ops[0].code == "rf" and state.page == "SHOP"
                and result.state.page == "SHOP" and state.stage == result.state.stage
                and state.occupied is not None and state.pieces and result.state.shop
                and result.state.gold is not None and result.state.gold == state.gold - result.spent
                and not any(c.name in plan.ops[0].arg[1:] for c in result.state.shop)
                and callable(getattr(self.game, "continue_shop", None))):
            self._shop_checkpoint = (state, result.state)
        if result.interrupted:
            # 只保存意图和中止点。后续必须按新盘面重新决策，不能续派旧计划。
            op = result.interrupted
            detail = dict(stage=state.stage, turn=turn, reason=result.reason, op=op.wire(),
                          spent=result.spent, gold=result.state.gold)
            index = next(i for i, action in enumerate(plan.ops) if action is op)
            if index + 1 < len(plan.ops):
                detail["remaining_goals"] = list(dict.fromkeys(action.code for action in plan.ops[index + 1:]))
            self.remember(replan=detail)
            self.session.emit("plan_interrupt", stage=state.stage, turn=turn, op=op.code, trigger=result.reason)
        elif self.session.context.get("replan"):
            self.remember(replan=None)
        if result.status == "replan":
            self.session.emit("replan")
        self._last = (scene, state) if result.status in ("skipped", "verified") else None
        return result
