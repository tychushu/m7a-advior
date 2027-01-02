"""M7A Edge 适配。抓帧不依赖输入，写能力通过 edge_backend 显式创建。"""

from dataclasses import fields, replace
import re
from time import monotonic, sleep

import numpy as np

from .. import currency_wars_ui as ui
from .edge_perception import Frame
from .planner import mergeable
from .preparation import PreparationViews, switch_panel
from . import AdvisorError, UnstableFrame, ViewChanged, detail, investment, step
from . import edge_board, edge_choices, edge_events, edge_items
from .backend import Binding, BoundBackend, economic_receipt
from .executor import DispatchChanged, NotSent, _move_level_matches, _move_occupancy_matches
from .perception import repair_experience, verify_hp
from .snapshot import Piece, Snapshot
from .telemetry import silent


CONSOLE_DISCARD_INTERVAL = 150.0
_last_console_discard = 0.0


def _maybe_discard_console(cloud_game):
    """定期清理浏览器控制台引用，缓解 Edge V8 堆单调上涨；非阻塞且异常不影响抓帧。"""
    global _last_console_discard
    now = monotonic()
    if now - _last_console_discard < CONSOLE_DISCARD_INTERVAL:
        return
    _last_console_discard = now
    try:
        cloud_game.execute_cdp_cmd("Runtime.discardConsoleEntries", {})
    except Exception:
        pass


def capture() -> Frame:
    from module.game import cloud_game
    from module.ocr import ocr

    # 常规 take_screenshot 会在付费时长耗尽时关闭游戏。只借用底层浏览器截图能力。
    raw = cloud_game._take_browser_screenshot()
    if not raw:
        raise UnstableFrame("未读取到当前 Edge 云游戏画面")
    _maybe_discard_console(cloud_game)
    image = cloud_game._decode_screenshot(raw).convert("RGB")
    frame = Frame.from_ocr(image, ocr.recognize_multi_lines(np.asarray(image)) or ())
    # 开启 S2 额外装备模板和特殊选项的识别，策略仍由顾问提供。
    frame.a820 = True
    return frame


def readonly_capture():
    """特殊选项沿用执行端的可见名称和排序，不构造设备，也不展开详情。"""
    frame = capture()
    if (frame.page == ui.Page.CHOICE and frame.choice not in ("投资环境", *ui.INVESTMENT_CHOICES)
            or frame.page in (ui.Page.TEA, ui.Page.CONFIRM_FIGHT)
            or frame.page in edge_events.PAGES):
        state = edge_choices.read_choice(frame)
        if not state or not state.allowed:
            raise UnstableFrame("当前没有可核实的选项")
        return state
    return frame


def read_visible(frame, roster=None):
    state = _visible(frame, roster)
    labels = investment.result_labels(frame)
    return replace(state, investment_results=labels) if labels else state


def _visible(frame, roster=None):
    """仅从当前可见控件生成可执行能力，不为隐藏或无法复核的控件生成坐标。"""

    if frame.image.size != (1920, 1080):
        raise AdvisorError("可写模式需要 1920×1080 的 Edge 游戏画面")
    if frame.page == ui.Page.BENCH_FULL:
        if frame.shop_open:
            return Snapshot(frame.stage, None, None, None, None, None, None, None, None,
                            page="BENCH_FULL", allowed=())
        if frame.preparation_banner or not frame.stage or frame.gold is None or not frame.capacity:
            raise UnstableFrame("请等待备战席溢出页面稳定并收起商店")
        xp = frame.experience_cost
        can_buy = (xp and frame.level and frame.level < 10 and frame.experience
                   and frame.find("购买经验", area=ui.BOARD_XP))
        state = Snapshot(frame.stage, frame.gold, frame.squad_health, frame.level, frame.experience,
                         frame.capacity, None, None, None, page="BENCH_FULL",
                         allowed=("xp",) if can_buy else (), xp_cost=xp)
        return (roster or edge_board.Roster()).enrich(frame, state)
    if frame.page == ui.Page.INVENTORY_CRAFT:
        prompt = frame.inventory_craft_prompt
        if frame.preparation_banner or not frame.stage or frame.gold is None or not prompt:
            raise UnstableFrame("请等待背包装备合成确认浮层稳定")
        _, _, recipe = prompt
        parts = tuple(p for p in recipe.ingredients if p)
        recipes = ui.A820_RECIPES if frame.a820 else ui.RECIPES
        name = recipe.name or (recipes.get(frozenset(parts)) if len(parts) == 2 else None)
        confirmed = ((*parts, name),) if len(parts) == 2 and name else ()
        return Snapshot(frame.stage, frame.gold, frame.squad_health, frame.level, frame.experience,
                        frame.capacity, None, None, None, recipes=confirmed,
                        page="INVENTORY_CRAFT", allowed=())
    choice = edge_choices.read_choice(frame)
    if choice is not None:
        if frame.page == ui.Page.RAIL_SHOP and roster:
            return roster.rail_view(frame, choice)
        if frame.page.name in edge_board.BENCH_OVERLAY_PAGES and roster:
            return roster.bench_overlay_view(frame, choice)
        if frame.page == ui.Page.HALO:
            target = roster.halo_target(frame) if roster else ""
            allowed = tuple(a for a in choice.allowed if a != "pick" or target)
            choice = replace(choice, halo_target=target, allowed=allowed,
                             stage=frame.stage or (roster.stage if roster else None) or choice.stage,
                             pieces=tuple(u for u, _ in roster.entries.values() if u.slot == target) if roster else ())
        return choice
    state = Snapshot.from_frame(frame, allow_empty_shop=True)
    hp = state.hp
    if frame.page == ui.Page.SHOP or frame.shop_open:
        # 商店面板遮住右上角卡面生命值，该区域读数是卡片内容，不能当作生命值参与盘面比较。
        hp = None
    elif hp is None or hp < 10:
        left, top, right, bottom = ui.BOARD_HP
        hp = verify_hp(hp, frame.number((left - 35, top, right, bottom), 150, local=True))
    state = replace(state, hp=hp, page=frame.page.name)
    if state.shop is not None:
        empty = tuple(f"B{s.index + 1}" for s in frame.bench_slots() if not s.occupied and not s.blocked
                      and s.point not in getattr(frame, "locked_bench_slots", ()))
        sold = tuple(i + 1 for i in range(5) if frame.shop_slot_empty(i))
        known = {c.column for c in state.shop}
        if known.intersection(sold) or len(known) + len(sold) != 5:
            missing = set(range(1, 6)) - known - set(sold)
            columns = sorted(missing | known.intersection(sold))
            raise UnstableFrame("有商品列无法确认，已停止操作",
                                diagnosis="shop_columns_" + "_".join(map(str, columns)))
        counts = {int(m[1]) for label in frame.texts(ui.SHOP_REFRESH)
                  if (m := re.fullmatch(r"免费刷新[（(]?(\d{1,2})次?[)）]?", label.text))}
        free = getattr(frame, "shop_free_refreshes", next(iter(counts)) if len(counts) == 1 else None)
        if free is None and state.refresh_cost and state.refresh_cost > 0:
            free = 0
        pieces = ()
        if roster and roster.entries and roster.stage == state.stage:
            slots = frame.slots() or frame.bench_slots()
            pieces = tuple(u for slot in slots if not slot.blocked
                           and slot.point not in getattr(frame, "locked_bench_slots", ())
                           and (u := roster.identify(frame, slot)))
        # 裸免费按钮只能单刷。要求九个备席可见，供回执独立核对占用。
        bare = state.refresh_cost == 0 and free is None and getattr(frame, "free_label", False) is True
        if bare:
            bench = frame.bench_slots()
            bare = (len(bench) == 9 and {s.index for s in bench} == set(range(9))
                    and not any(s.blocked or s.point in frame.locked_bench_slots for s in bench))
        actions = []
        if state.shop and (empty or any(mergeable(pieces, c) for c in state.shop)):
            actions.append("b")
        if state.refresh_cost or (state.refresh_cost == 0 and (free or bare)):
            actions.append("rf")
        version = "|".join(f"{c.column}/{c.name}/{c.stars}/{c.cost}" for c in state.shop)
        return replace(state, empty=empty, pieces=pieces, sold_out=sold, allowed=tuple(actions),
                       traits=getattr(frame, "board_traits", ()),
                       shop_version=version or "empty", free_refreshes=free, free_label=bare)
    exp = state.exp or repair_experience(frame.read_local(ui.BOARD_EXP, recognition_only=True) or "")
    actions = ("xp",) if state.level and state.level < 10 and exp and frame.experience_cost else ()
    state = replace(state, exp=exp, traits=getattr(frame, "board_traits", ()),
                    xp_cost=frame.experience_cost, allowed=actions)
    state = (roster or edge_board.Roster()).enrich(frame, state)
    if edge_choices.hero_button(frame):
        return edge_choices.hero_candidates(frame, state)
    # 允许把首次部署与出战列入同一计划。预检和实际出战前仍须分别确认前台有人。
    can_deploy = ("mv" in state.allowed and state.capacity and state.capacity[0] < state.capacity[1]
                  and any(slot.startswith("F") for slot in state.empty)
                  and any(p.slot.startswith("B") and "F" in p.roles for p in state.pieces))
    if edge_choices.can_fight(frame) and (any(p.slot.startswith("F") for p in state.pieces) or can_deploy):
        state = replace(state, allowed=(*state.allowed, "fight"))
    if edge_choices.can_skip(frame):
        state = replace(state, allowed=(*state.allowed, "skip"))
    return edge_items.enrich(frame, state)


def _settle_piece_gear(states):
    """装备图标偶发不可读(None)时，用同槽其余帧补齐，不把单帧读取抖动当成盘面变化。"""
    if not states or not states[0].pieces:
        return states
    keys = tuple(p.slot for p in states[0].pieces)
    if any(tuple(p.slot for p in state.pieces) != keys for state in states):
        return states
    merged = [list(state.pieces) for state in states]
    fixes = {}
    for index, key in enumerate(keys):
        group = [row[index] for row in merged]
        known = [p for p in group if p.gear is not None]
        if len(known) < 2 or len(known) == len(group) or any(p != known[0] for p in known):
            continue
        chosen = known[0]
        if any(replace(p, gear=chosen.gear, equipment=chosen.equipment, sale=chosen.sale) != chosen
               or p.equipment and p.equipment != chosen.equipment
               or p.sale is not None and p.sale != chosen.sale for p in group):
            continue
        fixes[key] = chosen.gear
        for row in merged:
            row[index] = chosen
    if not fixes:
        return states
    zones = {"front": "F", "back": "R", "bench": "B"}
    result = []
    for state, pieces in zip(states, merged):
        occupied = state.occupied
        if occupied is not None:
            occupied = tuple((zone, slot, stars, fixes.get(zones.get(zone, "?") + str(slot))
                              if gear is None else gear) for zone, slot, stars, gear in occupied)
        result.append(replace(state, pieces=tuple(pieces), occupied=occupied))
    return result


def _same_snapshot(left, right):
    """忽略卡片顺序和肖像摘要低位噪声，保留装备、报价与占用核验。"""
    if left == right:
        return True
    if replace(left, pieces=right.pieces) != right or len(left.pieces) != len(right.pieces):
        return False
    prior = {p.slot: p for p in left.pieces}
    if len(prior) != len(left.pieces) or len({p.slot for p in right.pieces}) != len(prior):
        return False
    for p in right.pieces:
        old = prior.get(p.slot)
        if not old or replace(p, portrait=old.portrait) != old:
            return False
        if old.portrait != p.portrait:
            if not old.portrait or len(old.portrait) != len(p.portrait):
                return False
            try:
                if (int(old.portrait, 16) ^ int(p.portrait, 16)).bit_count() > 24:
                    return False
            except ValueError:
                return False
    return True


class EdgeReader:
    """多帧核验。以实际图像摘要去重，不向顾问或账本暴露帧。"""

    def __init__(self, capture_frame=None, decode=None):
        self.capture = capture_frame or capture
        self.decode = decode or read_visible

    def __call__(self):
        from hashlib import blake2s

        from .perception import vote_numeric

        numeric = ("gold", "hp", "level", "refresh_cost")
        failure = None
        for _attempt in range(5):
            samples = []
            for _ in range(3):
                frame = self.capture()
                state = self.decode(frame)
                signature = blake2s(frame.image.tobytes(), digest_size=12).digest()
                samples.append((signature, state))
            states = [state for _, state in samples]
            if len({sig for sig, _ in samples}) == len(samples):
                states = _settle_piece_gear(states)
            samples = [(sig, state) for (sig, _), state in zip(samples, states)]
            latest = samples[-1][1]
            votes = {key: vote_numeric((sig, getattr(state, key)) for sig, state in samples) for key in numeric}
            changed = [f.name for f in fields(latest) if f.compare and f.name not in numeric
                       and any(getattr(state, f.name) != getattr(latest, f.name) for _, state in samples)]
            if changed:
                failure = UnstableFrame("盘面正在变化，请等待界面稳定", diagnosis="changed_" + "_".join(changed))
                if changed == ["shop_version"] and latest.page == "TEA":
                    from .edge_tea import dialogue_only_changed
                    if all(dialogue_only_changed(latest, sample) for sample in states):
                        continue  # 限于当前读帧预算，不重复发送输入
                if set(changed) - {"occupied", "pieces", "traits", "exp"}:
                    raise failure
                continue
            mismatch = [k for k in numeric if votes[k] != getattr(latest, k)]
            if mismatch:
                failure = UnstableFrame("最新帧与多帧读数不符", diagnosis="vote_" + "_".join(mismatch))
                continue
            return latest
        raise failure


class EdgeInput:
    """只接受本地解析出的 1080p 逻辑坐标。动作绑定可复用点击、拖动和输入守卫。"""

    def __init__(self, device, timing=None, *, viewport=None, click_seconds=(0.08, 0.10, 0.08)):
        from .edge_input import DragTiming

        self.device = device
        self.viewport = viewport
        self.click_seconds = click_seconds
        self._parked = False
        self._slow_park = None
        self.timing = timing or DragTiming(0.05, 0.10, 0.08, 0.45, 0.10, 0.10)

    def _ensure_parked(self, check):
        from .edge_input import input_guard

        if self._parked and (self.device.last_x, self.device.last_y) == (12, 12):
            with input_guard(check):
                check()
                if self.viewport:
                    self.viewport()
                    check()
            return
        self.park(check)

    def park(self, check):
        from .edge_input import input_guard

        with input_guard(check):
            check()
            if self.viewport:
                self.viewport()
                check()
            if self._move_to_corner() is False:
                raise AdvisorError("指针未能移出卡牌区域")

    def _move_to_corner(self):
        self._parked = False
        self._slow_park = None
        started = monotonic()
        result = self.device.mouse_move(12, 12)
        finished = monotonic()
        if result is True:
            self._parked = True
            if finished - started >= 1:
                self._slow_park = finished
        return result

    def slow_parked(self):
        return (self._slow_park is not None and monotonic() - self._slow_park < 10
                and (self.device.last_x, self.device.last_y) == (12, 12))

    def drag(self, src, dst, check, *, via=None, waypoints=None):
        from .edge_input import drag_timing
        from .edge_input import input_guard

        if via is not None and self.slow_parked():
            # 复用刚完成的停靠，仍需验证视口和控制权。
            with input_guard(check):
                check()
                if self.viewport:
                    self.viewport()
        else:
            via = None
            self.park(check)
        self._parked = False
        self._slow_park = None
        with drag_timing(self.timing, via=via, waypoints=waypoints), input_guard(check):
            check()
            try:
                if self.device.mouse_drag(*src, *dst) is False:
                    raise AdvisorError("拖动未确认")
            finally:
                check()
                self._move_to_corner()

    def click(self, point, check, *, hold=0):
        from .edge_input import input_guard

        if not (0 <= point[0] < 1920 and 0 <= point[1] < 1080):
            raise AdvisorError("点击坐标超出游戏画面")
        dwell, press, settle = self.click_seconds
        self._ensure_parked(check)
        with input_guard(check):
            check()
            self._parked = False
            if self.device.mouse_move(*point) is False:
                raise AdvisorError("指针未能移动到点击目标")
            sleep(dwell)
            check()
            if not self.device.mouse_down(*point):
                raise AdvisorError("点击按下未确认")
            try:
                sleep(max(hold, press))
            finally:
                # 控制权变化时也必须释放已经按下的按键。
                released = self.device.mouse_up()
            check()
            if not released:
                raise AdvisorError("点击释放未确认")
            sleep(settle)
            self.park(check)


class Interaction:
    """一次有时限的界面操作。只接受本地 Frame 解析出来的位置。"""

    def __init__(self, device, observe, roster, check, *, emit=silent, operation="observe"):
        self.device, self.observe, self.roster, self.check = device, observe, roster, check
        self.sent = False
        self.emit, self.operation = emit, operation

    def frame(self):
        self.check()
        current = self.observe()
        self.check()
        if current.image.size != (1920, 1080):
            raise UnstableFrame("Edge 画面尺寸已变化")
        return current

    def wait(self, predicate, *, message="未确认预期页面，请检查当前游戏画面", op=None, slot="",
             substage="", on_poll=None, on_timeout=None):
        started = monotonic()
        operation = op or self.operation
        for polls in range(1, 25):
            sleep(0.12)
            current = self.frame()
            if on_poll is not None:
                on_poll(current)
            matched = predicate(current)
            if matched or polls == 24:
                extra = {}
                diag_code, diag_details = "", {}
                if not matched and on_timeout is not None:
                    diag_code, diag_details = on_timeout(current, polls)
                    if diag_code:
                        extra["trigger"] = diag_code
                if substage:
                    extra["substage"] = substage
                self.emit("navigation", op=operation, status="verified" if matched else "timeout",
                          page=current.page.name, stage=current.stage, slot=slot, polls=polls,
                          elapsed_ms=round((monotonic() - started) * 1000), **extra)
                if not matched and substage and self.sent:
                    from . import DispatchTimeout
                    raise DispatchTimeout(
                        f"{message}（{operation}，最后页面 {current.page.name}，已观察 {polls} 帧）",
                        stage=substage, diagnostic=diag_code, details=diag_details,
                    )
            if matched:
                return current
        raise AdvisorError(f"{message}（{operation}，最后页面 {current.page.name}，已观察 {polls} 帧）")

    def _send(self, kind, action, *points):
        self.check()
        start = monotonic()
        if kind != "inspect":
            self.sent = True
        status = "interrupted"
        try:
            action(*points, self.check)
            status = "sent"
        finally:
            self.emit("input", op=self.operation, status=status, trigger=kind,
                      elapsed_ms=round((monotonic() - start) * 1000))

    def inspect(self, point):
        """仅打开或关闭查看面板，不代表出售等业务输入已发出。"""
        self._send("inspect", self.device.click, point)

    def click(self, point):
        self._send("click", self.device.click, point)

    def drag(self, start, end, *, waypoints=None):
        if waypoints and isinstance(self.device, EdgeInput):
            self._send("drag", lambda s, e, check: self.device.drag(s, e, check, waypoints=waypoints), start, end)
            return
        self._send("drag", self.device.drag, start, end)

    def slot(self, frame, key):
        slot = edge_board.available(frame).get(key)
        if not slot:
            raise AdvisorError("目标卡位不可用")
        return slot

    def ensure_target(self, frame, key, before):
        self.check()
        target = edge_board.available(frame).get(key)
        prior = next((u for u in before.pieces if u.slot == key), None)
        if (not target or not prior or frame.stage != before.stage or frame.capacity != before.capacity
                or self.roster.identify(frame, target) != prior):
            if (not self.sent and self.operation in ("eq", "craft", "use")
                    and frame.page == ui.Page.BOARD and frame.stage == before.stage):
                raise DispatchChanged("拖动前目标未通过核对，未派发")
            raise AdvisorError("操作前目标身份或装备已变化")
        return target


def _economic(op, before, frame, io):

    if op.code == "b":
        point = next((o.point for o in frame.offers if o.column + 1 == op.arg), None)
    elif op.code == "rf":
        button = getattr(frame, "refresh_button", None) or frame.find(*ui.SHOP_REFRESH_LABELS, area=ui.SHOP_REFRESH)
        if before.free_label and (not button or button.text != "免费刷新" or frame.shop_auto_refreshing
                                  or not frame.free_label or frame.shop_refresh_price != 0):
            raise NotSent("免费刷新按钮已改变")
        point = ui.point(button)
    else:
        point = ui.point(frame.find("购买经验", area=ui.BOARD_XP))
    if not point:
        raise NotSent("未确认目标控件")
    io.click(point)


class EdgeBackend(BoundBackend):
    def __init__(self, device, capture_frame, *, battle_transition=None, combined=False, expected_view=None,
                 rewards_pending=None, vlm=None):
        self.emit = silent
        self.expected_view = expected_view
        self.battle_transition = battle_transition
        self.device = device
        self.vlm = vlm
        self.roster = edge_board.Roster()
        self._hero_history = None
        self._verified_hero = None
        self.returned_hero = None
        self._rail_roster = None
        self._garden_target = None
        self.reader = EdgeReader(capture_frame, self._read_visible)
        bindings = {}
        for codes, send, receipt in (
            (("b", "xp", "rf"), _economic, economic_receipt),
            (("s", "mv"), edge_board.send, edge_board.receipt),
            (("eq", "craft", "use"), edge_items.send, edge_items.receipt),
            (("pick", "reroll", "fight", "skip"), edge_choices.send, edge_choices.receipt),
        ):
            bindings.update(dict.fromkeys(codes, Binding(self._guarded(send), receipt)))
        super().__init__(self.reader, bindings)
        self.views = PreparationViews(self.read, rewards_pending) if combined else None

    def bind_hero_history(self, history):
        self._hero_history = history

    def _resume_hero(self, initial, io):
        """只借用最近已核实的选人身份；候选光环、报价及权限仍从新画面读取。"""
        if not self._hero_history:
            return False
        preview = initial.page == ui.Page.BOARD and initial.halo_preview()
        if not preview and initial.page != ui.Page.HALO:
            return False
        # 可连续重选光环，但不能跨过别的交易沿用旧主角。
        rerolls = []
        for record in reversed(self._hero_history()):
            if record.status != "verified" or not record.after:
                return False
            if record.before.get("choice_kind") == "主角光环" and "reroll" in record.action:
                rerolls.append(record)
                continue
            break
        else:
            return False
        old, after = record.before, record.after
        if old.get("choice_kind") != "主角人选" or old.get("page") != "BOARD":
            return False
        key = after.get("halo_target")
        index = record.action.get("pick")
        choices = old.get("choices", ())
        stage = record.stage
        if (not stage or old.get("stage") != stage or after.get("stage") != stage
                or after.get("page") != "HALO" or not key or not key.startswith("F")
                or type(index) is not int or not 1 <= index <= len(choices)
                or any(r.stage != stage or r.before.get("halo_target") != key
                       or r.after.get("halo_target") != key or r.after.get("page") != "HALO" for r in rerolls)):
            raise AdvisorError("主角选择回执不完整，停止重复选人")
        unit = next((p for p in old["pieces"] if p["slot"] == key), None)
        if (not unit or not unit.get("portrait") or choices[index - 1] != f"{key} {unit['name']}"
                or after.get("pieces") != [unit] or initial.stage not in (None, stage)):
            raise AdvisorError("主角身份或节点与选人回执不符")
        if self.roster.stage != stage or key not in self.roster.entries or self.roster.entries[key][0].portrait != unit["portrait"]:
            self.roster.restore(old)
        if preview:
            for frame in (initial, io.frame()):
                if (frame.page != ui.Page.BOARD or frame.stage != stage or not frame.halo_preview()
                        or frame.preparation_banner or frame.gold != old["gold"] or not frame.capacity
                        or list(frame.capacity) != old["capacity"]):
                    raise AdvisorError("主角预览盘面已变化，未点击")
                slot = edge_board.available(frame).get(key)
                if (not slot or not slot.occupied or not edge_board._matches(frame, slot, *self.roster.entries[key])
                        or frame.card_stars(slot, separate_glow=True) != unit["stars"]):
                    raise AdvisorError("未核实预览页主角肖像与星级，未点击")
            button = frame.find("返回主角选择", area=ui.TEA_RETURN)
            if not button or button.text != "返回主角选择":
                raise AdvisorError("未确认返回主角选择按钮")
            io.inspect(button.point)
            initial = io.wait(lambda f: f.page == ui.Page.HALO, op="halo_return")
        if not initial.halo_target_present() and initial.stage in (None, stage) and edge_choices._empty_halo_target(initial):
            # 预览返回或重连未保留主角落位时，交回 prepare 走一次带账本的新选人。
            self.emit("navigation", op="halo_resume", stage=stage, slot=key, status="target_empty")
            return False
        if (initial.stage not in (None, stage) or not initial.halo_target_present()
                or self.roster.halo_target(initial) != key):
            raise AdvisorError("光环页主角未与选人回执匹配，未重复拖动")
        if preview:
            self.returned_hero = key
        self._verified_hero = key
        self.emit("navigation", op="halo_resume", stage=stage, slot=key, status="verified")
        return True

    def configure_inspection(self, emit, cache, save):
        self.emit = emit
        self.roster.cache.bind(cache, save)

    def clear_inspection(self):
        self.roster.cache.equipped.clear()

    def continue_shop(self, checkpoint, check):
        """仅沿用上一笔纯刷新已核实的商店。棋盘只供顾问参考，不能授权交易。"""
        if not self.views:
            return None
        reference, receipt = checkpoint
        check()
        frame = self.reader.capture()
        if (frame.page != ui.Page.SHOP or frame.stage != reference.stage
                or frame.shop_auto_refreshing or frame.preparation_banner):
            return None
        fresh = self.read()
        check()
        if (fresh.page != "SHOP" or not fresh.shop or not fresh.shop_version
                or not _same_snapshot(fresh, receipt) or "rf" not in fresh.allowed
                or fresh.refresh_cost != reference.refresh_cost or fresh.choices
                or any(mergeable(reference.pieces, c) for c in fresh.shop)):
            return None
        self.views.catalog = fresh
        # 只开放实时可见且已核实的经济操作。购买前另走完整盘面复核。
        view = replace(reference, gold=fresh.gold, shop=fresh.shop, shop_version=fresh.shop_version,
                       refresh_cost=fresh.refresh_cost, free_refreshes=fresh.free_refreshes, free_label=fresh.free_label,
                       uncollected_columns=fresh.uncollected_columns, sold_out=fresh.sold_out,
                       allowed=tuple(k for k in fresh.allowed if k in ("b", "rf")))
        return fresh, view

    def planning_view(self, current):
        return self.views.combine(current) if self.views else current

    def focus(self, op, current, check):
        if not self.views:
            return current
        io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
        return self.views.focus(io, op, current)

    def _active_roster(self, frame):
        if self._rail_roster and frame.page == ui.Page.RAIL_SHOP:
            return self._rail_roster
        return self.roster

    def _read_visible(self, frame):
        if self._rail_roster and frame.page == ui.Page.RAIL_SHOP:
            return read_visible(frame, self._rail_roster)
        state = read_visible(frame, self.roster)
        if (self._verified_hero and state.page == "HALO"
                and (state.halo_target != self._verified_hero or state.stage != self.roster.stage)):
            raise ViewChanged("光环决策前主角或节点变化")
        if self._garden_target and frame.page == ui.Page.PREP_COLLAPSED:
            return self.roster.collapsed_view(frame, state, self._garden_target)
        return state

    def _dismiss_market(self, check, stage, trigger, validate=None):
        """所有黑市回执共用同一关闭路径。取两帧空白点交集，只派发一次导航。"""
        if self.device is None:
            return False
        io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
        # 1920×1080 黑市下沿与备席之间，避开 R7 边框、商品及出战按钮。
        points = [(1550, 700), (1550, 755)]
        for _ in range(2):
            frame = io.frame()
            if frame.page != ui.Page.BLACK_MARKET:
                reason = "changed_page"
            elif validate and not validate(frame):
                reason = "evidence_mismatch"
            else:
                points = [point for point in points if detail._blank(frame, point)]
                if points:
                    continue
                reason = "no_common_blank"
            self.emit("navigation", op="market_close", status="skipped", stage=stage,
                      trigger=trigger, diagnosis=reason)
            return False
        io.inspect(points[0])
        self.emit("navigation", op="market_close", status="click", stage=stage,
                  trigger=trigger, dst_x=points[0][0], dst_y=points[0][1])
        return True

    def dismiss_move_market(self, before, check, *, recovery_move=None):
        """仅收起遮挡。恢复时另核对备席到场上的移动痕迹，不据此核销。"""
        if self.device is None or before.get("page") != "BOARD" or before.get("gold") is None:
            return
        expected = None
        if recovery_move:
            src, dst = recovery_move
            # 未定名的占用格也必须保留，不能仅用已识别角色重建备席。
            bench = {f"B{i}" for zone, i, _, _ in before.get("occupied") or () if zone == "bench"}
            empty = set(before.get("empty", ()))
            if (src not in bench or bench & empty or not dst.startswith(("F", "R")) or dst not in empty
                    or not any(p["slot"] == src for p in before.get("pieces", ()))
                    or bench | {s for s in empty if s.startswith("B")} != {f"B{i}" for i in range(1, 10)}):
                return
            expected = bench - {src}

        def matches(frame):
            if frame.stage not in (None, before["stage"]) or frame.gold != before["gold"]:
                return False
            if expected is None:
                return True
            slots = frame.bench_slots()
            return (_move_level_matches(before, frame.level, frame.experience)
                    and len(slots) == 9 and not any(s.blocked for s in slots)
                    and {f"B{s.index+1}" for s in slots if s.occupied} == expected)

        return self._dismiss_market(check, before["stage"], "move_recover" if recovery_move else "move", matches)

    def dismiss_investment_market(self, before, check):
        if before.get("page") == "CHOICE" and before.get("choice_kind") in investment.KINDS:
            return self._dismiss_market(check, before["stage"], "investment")

    def dismiss_encounter_market(self, before, check):
        if before.get("page") == "CHOICE" and before.get("choice_kind") == "遭遇节点":
            return self._dismiss_market(check, before["stage"], "encounter")

    def dismiss_supply_market(self, reward, check):
        from collections import Counter
        added = None

        def matches(frame):
            nonlocal added
            if frame.stage not in (None, reward.stage):
                return False
            stock = Counter(name or "未知成品" for _, name in edge_items.inventory(frame))
            bench = [(s.index + 1, frame.card_stars(s)) for s in frame.bench_slots() if s.occupied and not s.blocked]
            slot = reward.added_slot(bench)
            if not slot or added not in (None, slot) or stock != Counter(reward.stock + (reward.gear,)):
                return False
            added = slot
            return True

        return self._dismiss_market(check, reward.stage, "supply", matches)

    def read_receipt(self, op, before):
        from .observation import PartialObservation
        from .receipt_reader import read_partial_frame

        if "read" in self.__dict__ or not hasattr(self.reader, "capture"):
            return PartialObservation(self.read(), tier=1)
        frame = self.reader.capture()
        if op.code == "mv" and frame.page == ui.Page.BLACK_MARKET:
            raise UnstableFrame("黑市遮挡移动回执", diagnosis="move_black_market")
        roster = self._active_roster(frame)
        obs = read_partial_frame(frame, op, before, roster=roster)
        if (op.code == "mv" and op.arg[0].startswith("B") and op.arg[1].startswith(("F", "R"))
                and not obs.snapshot.move_refused and _move_occupancy_matches(op, before, obs.snapshot)):
            unit = roster.restored_deployment(frame, *op.arg)
            if unit:
                # 每帧独立识别，不在候选阶段改写 roster。
                obs = replace(obs, snapshot=replace(obs.snapshot, pieces=(*obs.snapshot.pieces, unit)))
        if (self._garden_target and frame.page == ui.Page.PREP_COLLAPSED
                and obs.snapshot.page == "PREP_COLLAPSED"):
            state = self.roster.collapsed_view(frame, obs.snapshot, self._garden_target)
            from dataclasses import replace as _replace
            obs = _replace(obs, snapshot=state)
        return obs

    def corroborate_receipt(self, op, before, obs):
        if self.vlm is None:
            return None
        return self.vlm.corroborate_receipt(op, before, obs)

    def prepare(self, check):
        self.returned_hero = self._verified_hero = None
        self._rail_roster = None
        self._garden_target = None
        io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
        if isinstance(self.device, EdgeInput):
            self.device.park(check)
            if self.device.slow_parked() and hasattr(self.device.device, "recover_hidden_tab"):
                restored = self.device.device.recover_hidden_tab(check)
                self.emit("navigation", op="visibility", status="restored" if restored else "visible")
            sleep(0.3)
        initial = io.frame()
        if self.expected_view:
            page, stage = self.expected_view
            if initial.page in detail.PANELS and initial.page.name == page:
                initial = detail.close(io, stage, initial, resume=True)
            if initial.stage != stage or not step.matches_page(page, initial.page.name):
                raise ViewChanged("单步准备前页面或节点已变化")
        if self.views:
            self.views.catalog = None
            if initial.page == ui.Page.SHOP:
                self.views.scan(io)
                return
        if self._resume_hero(initial, io):
            return
        initial = io.frame()
        if initial.page == ui.Page.HALO:
            button = initial.find("返回备战界面", area=ui.TEA_RETURN)
            if button:
                io.click(button.point)
                preview = io.wait(lambda f: f.page == ui.Page.BOARD and f.halo_preview() and not f.preparation_banner)
                self.roster.scan(io, preview, front_only=True)
                if initial.halo_target_present():
                    fresh = io.frame()
                    if fresh.page != ui.Page.BOARD or fresh.stage != preview.stage or not fresh.halo_preview():
                        raise UnstableFrame("主角预览棋盘已变化")
                    button = edge_choices.hero_button(fresh)
                    if not button:
                        raise UnstableFrame("未确认返回主角选择的按钮")
                    io.click(button.point)
                    io.wait(lambda f: f.page == ui.Page.HALO)
                return
        if initial.page == ui.Page.BOARD and initial.halo_preview():
            self.roster.scan(io, initial, front_only=True)
            return
        self.roster.scan(io, initial)

    def advance(self, before, after, check):
        """只有多计划驱动在同一节点内才会调用。下一阶段需重新取得顾问授权。"""
        if before.stage != after.stage:
            return False
        if before.choice_kind == "主角人选" and after.halo_target:
            return True
        if before.choices and before.choice_kind == after.choice_kind:
            return before.choices != after.choices or before.choice_counts != after.choice_counts
        if before.page != "SHOP" or after.page != "SHOP" or before.shop == after.shop:
            return False
        io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
        frame = io.frame()
        if self.reader.decode(frame) != after:
            raise UnstableFrame("收起商店前商品已变化")
        switch_panel(io.frame, lambda _, point: io.inspect(point), after, shop=False,
                     validate=lambda fresh: self.reader.decode(fresh) == after, emit=self.emit)
        return True

    def restore(self, facts):
        self._rail_roster = None
        self._garden_target = None
        self.roster.restore(facts)

    def commit_verified(self, op):
        if op.code == "s":
            self.roster.evict(f"B{op.arg}")
        elif op.code == "mv":
            self.roster.note_move(*op.arg)

    def inspect_item_receipt(self, op, before, check):
        if self.device is None or op.code not in ("eq", "craft") or before.get("page") != "BOARD":
            return None
        slot_key = op.arg[-1]
        prior = next((p for p in before["pieces"] if p["slot"] == slot_key), None)
        if not prior or prior["gear"] is None:
            return None
        from ..currency_wars_equipment import FULL_LOADOUT_ITEMS

        if op.code == "eq":
            item = op.arg[0]
            expected_gear = edge_items.expected_equip_count(prior, item)
        else:
            parts = op.arg[:-1]
            product = next((name for a, b, name in before["recipes"] if sorted((a, b)) == sorted(parts)), None)
            if not product:
                return None
            expected_gear = 3 if product in FULL_LOADOUT_ITEMS and prior["gear"] == 0 else prior["gear"] + 1
        io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
        try:
            frame = io.frame()
            if frame.page != ui.Page.BOARD or frame.stage != before["stage"]:
                return None
            gear, equipment, closed = edge_board.inspect_slot_equipment(io, frame, slot_key, prior["name"])
            if gear is None or gear != expected_gear or closed is None:
                return None
            state = self.reader.decode(closed)
        except (AdvisorError, UnstableFrame, ViewChanged):
            return None
        if state.page != "BOARD" or state.stage != before["stage"] or slot_key in state.empty:
            return None
        pieces = list(state.pieces)
        current_idx = next((i for i, p in enumerate(pieces) if p.slot == slot_key), None)
        if current_idx is not None:
            current = pieces[current_idx]
            updated = replace(current, gear=gear, equipment=equipment)
            if (current.name != prior["name"]
                    or (prior.get("portrait") and current.portrait and current.portrait != prior["portrait"]
                        and not (op.code == "craft" and edge_items.exact_craft_equipment(op, prior, updated, product)))):
                return None
            pieces[current_idx] = updated
        else:
            if slot_key not in self.roster.entries:
                return None
            slot = edge_board.available(closed).get(slot_key)
            if (slot is None or not slot.occupied
                    or not edge_board._matches(closed, slot, *self.roster.entries[slot_key])
                    or self.roster.entries[slot_key][0].name != prior["name"]):
                return None
            updated = replace(self.roster.entries[slot_key][0], slot=slot_key,
                              stars=prior["stars"], gear=gear, sale=None, equipment=equipment)
            pieces.append(updated)
        if slot_key in self.roster.entries:
            old_unit, old_mark = self.roster.entries[slot_key]
            self.roster.entries[slot_key] = (replace(old_unit, gear=gear, equipment=equipment, sale=None), old_mark)
        return replace(state, pieces=tuple(pieces))

    def restore_garden(self, target):
        self._garden_target = target

    def inspect_move_receipt(self, op, before, check):
        if self.device is None or op.code != "mv" or before.get("page") != "BOARD":
            return None
        src, dst = op.arg
        old = next((p for p in before["pieces"] if p["slot"] == src), None)
        if not old:
            return None
        io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
        try:
            frame = io.frame()
            if frame.page != ui.Page.BOARD or frame.stage != before["stage"]:
                return None
            matched, closed = edge_board.inspect_slot_identity(io, frame, dst, old["name"])
            if not matched or closed is None:
                return None
            state = self.reader.decode(closed)
        except (AdvisorError, UnstableFrame, ViewChanged):
            return None
        zones = {"F": "front", "R": "back", "B": "bench"}
        occupied = {(z, i): (s, g) for z, i, s, g in state.occupied or ()}
        row = occupied.get((zones[dst[0]], int(dst[1:])))
        if (state.page != "BOARD" or state.stage != before["stage"] or src not in state.empty
                or dst in state.empty or row != (old["stars"], old["gear"])):
            return None
        piece = Piece(dst, old["name"], old["stars"], old["gear"], old.get("roles", ""), None,
                      tuple(old.get("equipment", ())), old.get("cost"), old.get("portrait", ""))
        slot = edge_board.available(closed).get(dst)
        if slot is not None and slot.occupied:
            self.roster.entries[dst] = (piece, closed.slot_mark(slot.point))
        pieces = tuple(p for p in state.pieces if p.slot != dst) + (piece,)
        return replace(state, pieces=pieces)

    def read_investment_check(self):
        def decode(frame):
            return investment.info_panel(frame) or self._read_visible(frame)

        return BoundBackend(EdgeReader(self.reader.capture, decode), self.bindings).read()

    def read_equipment_check(self, before, source, target):
        roster = edge_board.EquipmentCheckRoster(source, target)
        roster.restore(before)
        reader = EdgeReader(self.reader.capture, lambda frame: read_visible(frame, roster))
        return BoundBackend(reader, self.bindings).read()

    def restore_rail(self, facts):
        self._rail_roster = edge_board.Roster()
        self._rail_roster.restore(facts)

    def _guarded(self, send):
        def dispatch(op, before, check):
            io = Interaction(self.device, self.reader.capture, self.roster, check, emit=self.emit)
            io.operation = op.code
            io.battle_transition = self.battle_transition
            try:
                if isinstance(self.device, EdgeInput):
                    self.device.park(check)
                frame = io.frame()
                fresh = self.reader.decode(frame)
                if not _same_snapshot(fresh, before):
                    changed = [f.name for f in fields(before) if f.compare
                               and getattr(before, f.name) != getattr(fresh, f.name)]
                    self.emit("dispatch_changed", op=op.code, page=fresh.page, stage=fresh.stage,
                              diagnosis="changed_" + "_".join(changed))
                    if before.stage and fresh.stage == before.stage and fresh.page == before.page:
                        raise DispatchChanged("派发前画面已变化")
                    raise NotSent("派发前画面已变化")
                self.roster.cache.forget_equipment(op)
                return send(op, before, frame, io)
            except NotSent as exc:
                if io.sent:
                    raise AdvisorError("操作已开始，需核对当前页面") from exc
                raise
            except (UnstableFrame, ViewChanged) as exc:
                if not io.sent:
                    # 尚未进入业务派发，纯读帧/预检抖动交回整局循环有界重试
                    raise DispatchChanged("派发前画面不稳定") from exc
                raise
        return dispatch


def edge_input():
    from .edge_input import CdpInput, DragTiming
    from module.game import cloud_game
    from module.logger import log
    import os

    timing = os.environ.get("M7A_ADVISOR_DRAG_SECONDS")
    if timing:
        try:
            seconds = [float(value) for value in timing.split(",")]
        except ValueError:
            raise AdvisorError("拖拽时序只接受用逗号分隔的数值") from None
        if len(seconds) != 6 or any(not 0 <= value <= 5 for value in seconds):
            raise AdvisorError("拖拽时序需要六个 0 到 5 秒的数值")
        timing = DragTiming(*seconds)
    try:
        click = tuple(float(s) for s in os.getenv("M7A_ADVISOR_CLICK_SECONDS", "0.08,0.10,0.08").split(","))
        if len(click) != 3 or any(not 0.02 <= value <= 1 for value in click):
            raise ValueError
    except ValueError:
        raise AdvisorError("点击时序需要三个 0.02 到 1 秒的数值，分别为悬停、按住和释放后等待") from None
    device = CdpInput(cloud_game, log)
    return EdgeInput(device, timing, viewport=device.check_viewport, click_seconds=click)


def edge_backend(capture_frame=None, *, battle_transition=None, expected_view=None, rewards_pending=None):
    return EdgeBackend(edge_input(), capture_frame or capture, battle_transition=battle_transition,
                       combined=battle_transition is not None, expected_view=expected_view,
                       rewards_pending=rewards_pending)
