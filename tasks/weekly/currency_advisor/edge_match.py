"""M7A 局外与转场接口。复用入口、监战和结算控件，不进入原版阵容与重开流程。"""

from .. import currency_wars as cw
from .. import currency_wars_ui as ui
from ..currency_wars_ui import Page
from . import AdvisorError, UnstableFrame, adapter, edge_events
from .match import View
from . import detail
from .telemetry import silent
from .preparation import switch_panel
from .rewards import OrbRewards


class EdgeMatch(cw.CurrencyWars):
    # 仅限奖励球横扫。Edge 移开指针约 5.5 秒，移至起点还可能耗时 10 秒。
    # 留出复读和拖动时间，仍受整局时限约束，最多按下一次。
    REWARD_SWEEP_SECONDS = 20
    BOARD_ADVANCE_LABELS = ("开启宝库", "幕后茶歇", "开始茶歇", "前往茶歇", "前往补给")

    # 原版中只涉及导航或领取的处理器。新增决策页面须由顾问适配后再开放。
    NAVIGATION = frozenset({
        Page.REVEAL, Page.PREP_COLLAPSED, Page.EQUIPMENT,
        Page.INVENTORY_CRAFT, Page.EMPTY_FRONT, Page.TREASURY, Page.TIMED_SHOP,
        Page.HALO_DETAIL, Page.HALO_TIP, Page.HALO_INFO, Page.BLACK_MARKET, Page.RAIL_SHOP,
    })

    def __init__(self, lease):
        super().__init__()
        self.lease = lease
        self.emit = silent
        self.deadline = lease.deadline
        self._next = None

    def reset(self, mode, result, on_result):
        self._reset_match_state()
        self.mode = mode
        self.result = result
        self.screenshot = self.frame = self._next = self.weekly_score = None
        self.mode_confirmed = self.in_match = False
        self._record = on_result
        self.unidentified_since = None
        self.rank_facts = {}
        self.rewards = OrbRewards()
        self._edge_parked_stage = None

    def _input(self):
        if getattr(self, "_edge_input", None) is None:
            self._edge_input = adapter.edge_input()
        return self._edge_input

    def capture_action(self):
        # 输入回执轮询也可能是唯一看见胜负动画的地方。
        for attempt in range(3):
            self.lease.check()
            try:
                frame = adapter.capture()
            except (ConnectionError, TimeoutError, UnstableFrame):
                if attempt == 2:
                    raise
            else:
                self.lease.check()
                if frame.page not in (Page.DISCONNECTED, Page.CONFLICT):
                    break
                if attempt == 2:
                    raise AdvisorError("多次复核仍无法确认连接或页面，已保留现场")
            cw.time.sleep(0.3)
        if frame.page == Page.MATCH_RESULT:
            self._record_match_result(frame)
        return frame

    def _capture(self):
        frame = adapter.capture()
        if frame.image.size != (1920, 1080):
            raise cw.CurrencyWarsUnavailable("V4 需要 1920×1080 的 Edge 游戏画面")
        return frame

    def _dispatch_input(self, send, *args, **kwargs):
        # 键盘导航也要先移开指针，避免上一页的卡面悬停影响下一页。
        device = self._input()
        if not isinstance(device, adapter.EdgeInput) or getattr(send, "__self__", None) is not device:
            device.park(self.lease.check)
        if isinstance(device, adapter.EdgeInput) and send is cw.auto.press_key:
            # 公共键盘入口可能在暂停卡点阻塞。用本局设备，在 keyDown 前重新核对代次。
            send = device.device.press_key
        result = super()._dispatch_input(send, *args, **kwargs)
        self.lease.check()
        return result

    def _check_budget(self):
        self.lease.check()
        super()._check_budget()
        self.lease.check()

    def _on_match_result(self, frame):
        self._record(self.result)

    def _record_match_result(self, frame):
        if frame.page == Page.MATCH_RESULT:
            won = frame.has(*ui.MATCH_WINS, area=ui.RESULT_TITLE) or (
                self.mode == "normal" and frame.promoted_rank is not None)
            lost = frame.has(*ui.MATCH_LOSSES, area=ui.RESULT_TITLE)
            if won and lost or (won or lost) and self.result is not None and bool(won) != self.result:
                raise cw.CurrencyWarsUnavailable("整局胜负识别冲突，保留结算现场")
        super()._record_match_result(frame)

    def _tap(self, frame, point, **kwargs):
        if (frame.page == Page.MATCH_RESULT and self.result is None
                and point == ui.point(frame.find("返回货币战争", area=(520, 735, 1900, 1055)))):
            raise cw.CurrencyWarsUnavailable("尚未确认整局胜负，已保留结算页")
        self._check_budget()
        if point is None or frame is not self.frame:
            raise cw.CurrencyWarsActionUnready("当前画面未确认目标，取消输入")
        if kwargs.get("enable_auto"):
            if frame.page != Page.BATTLE or not frame.auto_off or point != ui.AUTO_TOGGLE:
                raise cw.CurrencyWarsActionUnready("当前画面无法确认只开启自动战斗")
        elif frame.page in (Page.BATTLE, Page.CONFLICT, Page.UNKNOWN):
            raise cw.CurrencyWarsActionUnready("当前画面不允许发送战前输入")
        return self._dispatch_input(self._input().click, point, self.lease.check,
                                    hold=kwargs.get("hold", cw.CLICK_HOLD), mark_sent=kwargs.get("mark_sent"),
                                    before_input=kwargs.get("before_click"))

    def _drag(self, frame, start, end, *, page=Page.BOARD, mark_sent=None, before_drag=None):
        self._check_budget()
        if frame is not self.frame or frame.page != page:
            raise cw.CurrencyWarsActionUnready("未确认备战棋盘，取消拖动")
        device = self._input()
        # 插值拖动在 CDP 返回较慢时可能直接跳过球心。让球心成为必经事件，
        # 仍只按下一次；慢速模式使用原有三点路径。
        if page == Page.BOARD and isinstance(device, adapter.EdgeInput):
            for orb in frame.reward_orbs():
                if ui.reward_sweep_points(*orb) == (start, end):
                    self.emit("navigation", op="reward_sweep", stage=frame.stage, status="target",
                              src_x=orb[0], src_y=orb[1])
                    return self._dispatch_input(device.drag, start, end, self.lease.check, via=orb, waypoints=(orb,),
                                                mark_sent=mark_sent, before_input=before_drag)
        return self._dispatch_input(device.drag, start, end, self.lease.check,
                                    mark_sent=mark_sent, before_input=before_drag)

    def observe(self):
        frame, self._next = self._next, None
        if frame is None:
            frame = self._observe()
        if (frame.page in (Page.BOARD, Page.BENCH_FULL) and frame.stage
                and self._edge_parked_stage != frame.stage):
            self._input().park(self.lease.check)
            cw.time.sleep(cw.POINTER_SETTLE_SECONDS)
            self.lease.check()
            self._edge_parked_stage = frame.stage
            frame = self._observe()
        if frame.page in (Page.UNKNOWN, Page.CONFLICT):
            if not self.in_match and frame.page == Page.UNKNOWN and (
                self._at_world_entry(frame) or cw.screen.get_current_screen(autotry=False, max_retries=1)
                and cw.screen.can_change_from(cw.screen.current_screen, "currency_wars_homepage")
            ):
                return View("WORLD", None, active=False)
            frame = self._expect(lambda f: f.page not in (Page.UNKNOWN, Page.CONFLICT),
                                 10, "无法确认当前页面，未尝试盲退或重开")
        active = frame.page in cw.ACTIVE_PAGES
        if active:
            self.in_match = True
        if frame.page == Page.MATCH_RESULT:
            self._record_match_result(frame)
        node = ""
        if frame.page == Page.NODE_RESULT:
            win = frame.has("挑战成功", area=ui.RESULT_TITLE)
            loss = frame.has("挑战失败", area=ui.RESULT_TITLE)
            ended = frame.has("挑战结束", area=ui.RESULT_TITLE)
            if sum((bool(win), bool(loss), bool(ended))) == 1:
                node = "胜" if win else "败" if loss else "挑战结束"
        title = frame.choice if frame.page == Page.CHOICE else frame.reveal_kind if frame.page == Page.REVEAL else ""
        decision = (frame.page in edge_events.PAGES or frame.page == Page.CONFIRM_FIGHT
                    or frame.page == Page.BENCH_FULL and not frame.shop_open)
        return View(frame.page.name, frame.stage, title or "", active, node, decision)

    def _home(self, frame):
        if self._at_world_entry(frame):
            def enter(_, *, mark_sent):
                return self._dispatch_input(cw.auto.press_key, "f", mark_sent=mark_sent)
            return self._action(frame, lambda f: () if self._at_world_entry(f) else None, enter,
                                lambda f: f.page == Page.HOME, "未确认进入货币战争", seconds=10, attempts=1)
        if frame.page == Page.UNKNOWN:
            cw.screen.change_to("currency_wars_homepage", max_recursion=0, autotry=False)
            return self._expect(lambda f: f.page == Page.HOME, 12, "未确认货币战争首页")
        if frame.page not in cw.REWARD_PAGES | {Page.MODES, Page.RANK}:
            raise AdvisorError("当前页面不允许返回首页，已保留现场")
        return self._homepage(frame, autotry=False)

    def enter(self, resume_only, before_start):
        frame = self.frame
        if resume_only and frame.page == Page.END_MATCH_CONFIRM:
            frame = self._cancel_end_match(frame)
            if frame.page in cw.ACTIVE_PAGES:
                self._next = frame
                return
        if frame.page not in (Page.MODES, Page.RANK):
            frame = self._mode_menu(self._home(frame), resume_match=resume_only)
            if frame.page in cw.ACTIVE_PAGES:
                self._next = frame
                return
        if frame.page == Page.RANK and resume_only:
            frame = self._go_back(frame, Page.MODES)
        if frame.page == Page.MODES and not frame.unfinished_match and not resume_only:
            frame = self._rank_page(frame)
        if frame.page == Page.MODES and frame.unfinished_match and not resume_only:
            raise AdvisorError("发现未完成存档，已保留现场。请使用续局入口接管原局")
        if frame.page == Page.MODES:
            # 只续同一模式。即使原版配置选择重开，也不在这里结算未完成存档。
            def button(f):
                if f.page == Page.MODES and f.unfinished_match and f.menu_mode == self.mode:
                    return ui.point(f.find(*ui.CONTINUE_MATCH, area=ui.BOTTOM_RIGHT))
            if not button(frame):
                raise AdvisorError("未找到同一模式的存档，未重复开局或放弃存档")
            message = "未确认恢复原存档"
        elif frame.page == Page.RANK and frame.rank_mode == self.mode and not resume_only:
            frame = self._select_rank(frame)
            if frame.page == Page.RANK and frame.rank_mode == self.mode:
                self.rank_facts = {key: value for key, value in (
                    ("tier", frame.rank_tier), ("enemy_rank", frame.enemy_rank),
                    ("affix_count", frame.rank_affixes)) if value is not None}

                if names := getattr(frame, "enemy_affixes", ()):
                    self.rank_facts["affixes"] = list(names)

            def button(f):
                if f.page == Page.RANK and f.rank_mode == self.mode:
                    return ui.point(f.find("开始对局", area=ui.BOTTOM_RIGHT))
            if not button(frame):
                raise AdvisorError("未确认开始对局按钮")
            message = "尚未确认已开局，请核对存档后续跑"
        else:
            raise AdvisorError("博弈模式不符，未启动对局")
        # 开局意图先于点击落盘。收到回执前退出，下一次只查存档。
        before_start()
        self.mode_confirmed = True
        self._next = self._click_to(frame, button, lambda f: f.page in cw.ACTIVE_PAGES,
                                    message, seconds=25, attempts=1)

    def battle_transition(self, stage, mark):
        # 进战加载可能持续数十秒。这里只等已发出的出战回执，不重按出战。
        frame = self._expect(lambda f: f.page in cw.BATTLE_RESULT_PAGES | {Page.CONFIRM_FIGHT},
                             45, "出战后未确认进入战斗或结算")
        if frame.page == Page.CONFIRM_FIGHT:
            self.confirm_battle(stage, mark)

    def confirm_battle(self, stage, mark):
        def button(f):
            if f.page == Page.CONFIRM_FIGHT and f.stage in (None, stage):
                return ui.point(f.find("确认", area=(780, 605, 1280, 830)))

        if not button(self.frame):
            raise AdvisorError("未能核对本节点的出战确认按钮")
        mark()
        self._click_to(self.frame, button, lambda f: f.page in cw.BATTLE_RESULT_PAGES,
                       "确认出战后未进入战斗", seconds=45, attempts=1)

    def _gather(self, frame, *, track_bench=None):
        # 仅顾问模式：已确认满席时先把收矿机会交给顾问，不能调用原版自动卖卡。
        orbs = frame.reward_orbs()
        slots = frame.bench_slots() if orbs else ()
        if (frame.stage and slots and all(slot.occupied or slot.blocked for slot in slots)):
            self.blocked_orbs[frame.stage] = list(orbs)
            self.emit("navigation", op="reward_check", status="blocked", stage=frame.stage,
                      trigger="bench_full")
            return frame
        result = super()._gather(frame, track_bench=track_bench)
        if result.page == Page.BOARD and result.stage == frame.stage and not result.reward_orbs():
            self.blocked_orbs.pop(frame.stage, None)
        return result

    def _free_slot_for_orbs(self, frame, stage):
        # 原版会在此出售或部署。V4 把仍需腾位的棋盘交给顾问决定。
        return frame, True

    def rewards_pending(self, frame):
        # 若本节点已收到备席满提示，先让顾问决定如何腾位，避免反复开关商店。
        if self.blocked_orbs.get(frame.stage) and not any(
                not slot.occupied and not slot.blocked for slot in frame.bench_slots()):
            return False
        return bool(frame.reward_orbs())

    def prepare_board(self, visit_shop):
        frame = self.frame
        if frame.preparation_banner:
            self._next = self._expect(lambda f: f.page != Page.BOARD or not f.preparation_banner,
                                      8, "备战动画尚未结束")
            return True
        advance = frame.board_advance
        if frame.halo_preview() or advance and advance.text == "选择主角":
            return False
        if advance and advance.text in self.BOARD_ADVANCE_LABELS:
            self._next = self._advance_board(frame, advance)
            return True
        if box := self._box_button(frame):
            self._next = self._open_box(frame, box)
            return True
        if frame.reward_orbs() or frame.stage == "1-1" and frame.capacity and not frame.capacity[0]:
            before = frame
            try:
                frame = self._gather(frame, track_bench=True)
            except cw.CurrencyWarsReceiptTimeout:
                self.emit("navigation", op="reward_sweep", stage=before.stage, status="timeout",
                          page=self.frame.page.name, trigger="unconfirmed_collection")
                raise
            self.rewards.observe(before, frame)
            if frame.page != Page.BOARD:
                self._next = frame
                return True
        if visit_shop and frame.find("商店", area=ui.BOARD_SHOP):
            self._next = switch_panel(self._observe, self._tap, frame, shop=True, emit=self.emit,
                                      allow_encounter=True)
            return True
        return False

    def advance_ready(self) -> bool:
        button = getattr(self.frame, "board_advance", None) if self.frame is not None else None
        return bool(button and button.text in self.BOARD_ADVANCE_LABELS)

    def _advance_board(self, frame, fight):
        """V4 模式下点击节点推进按钮时若新节点自动弹开商店，接受 SHOP 并交还主循环处理。"""
        stage = frame.stage

        def advance(f):
            button = f.board_advance
            return button.point if button is not None and button.text == fight.text else None

        return self._click_to(
            frame, advance,
            lambda f: f.page in cw.PLAY_PAGES | {Page.CONFIRM_FIGHT}
            and (f.page != Page.BOARD or f.stage != stage),
            f"点击{fight.text}后未确认离开当前备战节点", seconds=22, attempts=2,
            before_click=self._mark_battle_entry if fight.text == "出战" or fight.text.startswith("跳过") else None,
        )

    def close_shop(self):
        stage = self.frame.stage
        frame = self._observe()
        if frame.page == Page.SHOP and frame.stage == stage:
            frame = switch_panel(self._observe, self._tap, frame, shop=False, emit=self.emit)
        self._next = frame

    def open_shop_for_reconcile(self, stage: str) -> bool:
        """重连将商店收起回同节点棋盘时，仅重新打开商店面板供只读对账，不改动任何游戏资源。"""
        frame = self.frame
        if (frame is None or frame.page != Page.BOARD or frame.stage != stage
                or frame.shop_open or frame.preparation_banner
                or not frame.find("商店", area=ui.BOARD_SHOP)):
            return False
        self._next = switch_panel(self._observe, self._tap, frame, shop=True, emit=self.emit)
        return True

    def _close_rail_catalog(self, frame, catalog, advanced):
        """云游戏的开拓商店目录不响应左上角空白和 Esc。只尝试已核实的普通商店入口。"""
        stage, gold = frame.stage, frame.gold

        def button(f):
            if (stage and gold is not None and catalog(f) and not f.shop_open and f.gold == gold
                    and not f.has("收起", area=ui.BOARD_SHOP)):
                return ui.point(f.find("商店", area=ui.BOARD_SHOP))

        def trace(status, f):
            self.emit("navigation", op="rail_exit", status=status, stage=stage, page=f.page.name)

        original = button(frame)
        fresh = self._observe()
        point = button(fresh)
        if not original or not point or not fresh.same_control(point, frame, original):
            trace("changed", fresh)
            raise AdvisorError("开拓商店目录、余额或普通商店按钮未连续确认，未点击")

        trace("click", fresh)
        self._tap(fresh, point)
        # 普通商店交给原有联合备战流程。转场期间不补点，避免误收起已打开的商店。
        previous = None
        for _ in range(12):
            cw.time.sleep(0.2)
            fresh = self._observe()
            page = fresh.page
            if (fresh.stage and fresh.stage != stage) or page not in (
                    Page.RAIL_SHOP, Page.UNKNOWN, Page.BOARD, Page.SHOP):
                break
            if (advanced(fresh) and fresh.stage == stage and fresh.gold == gold
                    and not fresh.preparation_banner and not fresh.has("开拓商店", area=ui.RAIL_TITLE)
                    and not fresh.rail_catalog_ready()
                    and (page == Page.SHOP and fresh.shop_open and not fresh.shop_auto_refreshing
                         and fresh.find("收起", area=ui.BOARD_SHOP)
                         or page == Page.BOARD and not fresh.shop_open and fresh.capacity
                         and fresh.find("商店", area=ui.BOARD_SHOP))):
                if previous == page:
                    trace("verified", fresh)
                    return fresh
                previous = page
            else:
                previous = None
        trace("unconfirmed", fresh)
        raise AdvisorError("未确认从开拓商店切换到普通商店或棋盘，已停止输入并保留现场")

    def advance_page(self, page):
        before = self.frame
        try:
            self._advance(page)
        except cw.CurrencyWarsRecoverable:
            # 点击回执超时后只接受明确的新页面，不补点旧按钮。
            fresh = self._wait(lambda f: f.page in cw.ACTIVE_PAGES | {Page.HOME}
                               and f.action_context != before.action_context, 6)
            if fresh is None:
                raise
            self._next = fresh

    def _advance(self, page):
        frame = self.frame
        if frame.page.name != page:
            raise AdvisorError("转场前画面发生变化")
        if frame.page == Page.BATTLE:
            next_frame = self._watch_battle(frame)
            if next_frame.page == Page.BATTLE:
                raise AdvisorError("单场战斗等待超时，已保留当前对局")
        elif frame.page in (Page.NODE_RESULT, Page.MATCH_RESULT):
            next_frame = self._result_page(frame)
        elif frame.page == Page.BENCH_FULL and frame.shop_open:
            next_frame = switch_panel(self._observe, self._tap, frame, shop=False, emit=self.emit)
        elif frame.page in detail.PANELS:
            io = adapter.Interaction(self._input(), self._observe, None, self.lease.check, emit=self.emit)
            next_frame = detail.close(io, frame.stage, frame, resume=True)
        elif frame.page == Page.HALO_REPLACE:
            next_frame = self._click_to(
                frame, lambda f: ui.point(f.find("取消", area=(552, 631, 930, 720)))
                if f.page == Page.HALO_REPLACE else None,
                lambda f: f.page == Page.HALO, "未确认已取消光环替换", seconds=8, attempts=1)
        elif frame.page in self.NAVIGATION:
            next_frame = self._play_step(frame)
        else:
            raise AdvisorError(f"「{frame.page.value}」尚无可验证的转场，未代选或自动退出")
        self._next = next_frame

    def weekly(self):
        frame = self.frame or self._observe()
        if frame.page not in (Page.HOME, Page.WEEKLY):
            frame = self._home(frame)
        _, score, _ = self._check_weekly_reward(frame)
        current = self._observe()
        if current.page not in (Page.HOME, Page.WEEKLY):
            raise AdvisorError("核对周积分后未确认已返回安全页面")
        self._next = current
        return score
