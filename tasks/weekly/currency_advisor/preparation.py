"""整局备战的跨页读取。只切换已核实的面板，不决定任何资源动作。"""

from dataclasses import replace
from time import monotonic, sleep

from .. import currency_wars_ui as ui
from . import AdvisorError, BoardRewardsPending, UnstableFrame, ViewChanged
from .planner import mergeable
from .telemetry import silent


def _same_node(a, b):
    return (a.stage and a.stage == b.stage and a.gold == b.gold
            and all(x is None or y is None or x == y for x, y in
                    ((a.capacity, b.capacity), (a.level, b.level), (a.hp, b.hp))))


def switch_panel(capture, tap, current, *, shop, validate=None, emit=silent, allow_encounter=False):
    """只对持续不变的原面板补点一次。整局首次开店前可交回自动弹出的遭遇页。"""
    source, target = (ui.Page.BOARD, ui.Page.SHOP) if shop else (ui.Page.SHOP, ui.Page.BOARD)
    overflow = not shop and current.page == ui.Page.BENCH_FULL
    if overflow:
        source = ui.Page.BENCH_FULL
    label = "商店" if shop else "收起"
    stage, gold = current.stage, current.gold
    if not stage or gold is None:
        raise UnstableFrame("未核实商店所在节点或余额")

    def stable(frame, page):
        opened = page == ui.Page.SHOP or (overflow and page == source)
        if overflow and page == target and frame.page == ui.Page.BENCH_FULL:
            if not frame.find("商店", area=ui.BOARD_SHOP):
                return False
        elif frame.page != page:
            return False
        return (frame.stage == stage and frame.gold == gold and frame.shop_open == opened
                and not frame.preparation_banner and not (opened and frame.shop_auto_refreshing))

    def button(frame):
        if stable(frame, source):
            return ui.point(frame.find(label, area=ui.BOARD_SHOP))

    start = monotonic()
    attempts = polls = 0

    def trace(status):
        emit("navigation", op="shop_open" if shop else "shop_close", status=status,
             stage=stage, page=frame.page.name, attempts=attempts, polls=polls,
             elapsed_ms=round((monotonic() - start) * 1000))

    def _supply_ready(f):
        if not getattr(f, "supply_layout", None):
            return False
        selection = f.supply_selection() if hasattr(f, "supply_selection") else None
        return bool(selection and selection[0] == 0 and selection[1] >= 1)

    def choice_interrupt():
        nonlocal polls, frame
        if not (allow_encounter and shop):
            return False
        if frame.page in (ui.Page.BLACK_MARKET, ui.Page.REVEAL) and frame.stage in (None, stage):
            # 节点动画会遮住节点号。仅交还整局导航，不把叠层当成已开店。
            trace("overlay")
            return True
        if frame.page != ui.Page.CHOICE:
            return False
        if frame.choice == "遭遇节点":
            # 进场动画可先显示标题再遮住节点。已点开店时要求两帧相同的完整选项，禁止补点。
            previous = None
            for attempt in range(7):
                if attempt:
                    sleep(0.20)
                    polls += 1
                    frame = capture()
                if (frame.page != ui.Page.CHOICE or frame.choice != "遭遇节点"
                        or frame.stage not in (None, stage)):
                    trace("changed")
                    raise ViewChanged("等待遭遇选项时页面或节点已改变")
                levels = tuple(number for number, _ in frame.encounter_levels)
                if len(levels) == len(ui.ENCOUNTER_CENTERS) and (not attempts or levels == previous):
                    trace("encounter")
                    return True
                previous = levels
            trace("unconfirmed")
            raise UnstableFrame("遭遇节点选项未显示完整，停止补点")
        if frame.choice not in ui.INVESTMENT_CHOICES:
            return False
        from .investment import has_preselection

        # 投资卡片展开后可遮住节点号。只交还主循环，不补点、不代选。
        title = frame.choice
        previous = None
        for attempt in range(7):
            if attempt:
                sleep(0.20)
                polls += 1
                frame = capture()
            if frame.page != ui.Page.CHOICE or frame.choice != title or frame.stage not in (None, stage):
                break
            if has_preselection(frame):
                break
            titles = frame.investment_titles()
            if len(titles) == len(ui.INVESTMENT_CENTERS) and all(titles):
                if previous == titles:
                    trace("investment")
                    return True
                previous = titles
            else:
                previous = None
        trace("unconfirmed")
        raise AdvisorError("开店期间投资选项未稳定、已有预选或节点变化，停止补点")

    frame = capture()
    if choice_interrupt():
        return frame
    if allow_encounter and shop and frame.page == ui.Page.CHOICE and frame.choice == "补给阶段":
        while (frame.page == ui.Page.CHOICE and frame.choice == "补给阶段"
               and frame.stage in (None, stage)):
            if _supply_ready(frame):
                trace("supply")
                return frame
            if polls >= 6:
                trace("unconfirmed")
                raise UnstableFrame("补给阶段选项未显示完整，未点击商店或选项")
            sleep(0.20)
            polls += 1
            frame = capture()
        trace("changed")
        raise ViewChanged("等待补给选项时页面或节点已改变，未点击商店")
    point = button(frame)
    if not point or (validate and not validate(frame)):
        trace("changed")
        raise ViewChanged("切换商店前原页面、商品或按钮已改变")
    original = frame
    retry = True
    hits = 0
    for attempt in (1, 2):
        if attempt == 2:
            polls += 1
            frame = capture()
            if choice_interrupt():
                return frame
            if stable(frame, target):
                sleep(0.12)
                polls += 1
                frame = capture()
                if choice_interrupt():
                    return frame
                if stable(frame, target):
                    trace("verified")
                    return frame
                break
            if button(frame) != point or (validate and not validate(frame)):
                break
            if not shop and hasattr(frame, "shop_catalog_changed") and frame.shop_catalog_changed(original):
                break
        attempts += 1
        trace("click")
        tap(frame, point)
        for _ in range(12):
            sleep(0.20)
            polls += 1
            frame = capture()
            if choice_interrupt():
                return frame
            if stable(frame, target):
                hits += 1
                if hits == 2:
                    trace("verified")
                    return frame
            else:
                hits = 0
            if (button(frame) != point or (validate and not validate(frame))
                    or (not shop and hasattr(frame, "shop_catalog_changed") and frame.shop_catalog_changed(original))):
                retry = False
            if (allow_encounter and shop and frame.page == ui.Page.CHOICE
                    and frame.choice == "补给阶段" and frame.stage == stage):
                # 进节点首次点击商店期间若自动弹出同节点补给阶段，仅在明确 0 已选（证明点击未误选卡片）且布局就绪时交还主循环。
                wait_polls = 0
                while (frame.page == ui.Page.CHOICE and frame.choice == "补给阶段"
                       and frame.stage == stage):
                    if _supply_ready(frame):
                        trace("supply")
                        return frame
                    if wait_polls >= 6:
                        break
                    sleep(0.20)
                    polls += 1
                    wait_polls += 1
                    frame = capture()
                trace("changed")
                raise AdvisorError(f"切换商店时已离开原备战页面（{frame.page.name}），停止补点")
            if (frame.stage and frame.stage != stage) or frame.page not in (source, target, ui.Page.UNKNOWN):
                trace("changed")
                raise AdvisorError(f"切换商店时已离开原备战页面（{frame.page.name}），停止补点")
        if not retry:
            break
    trace("unconfirmed")
    raise AdvisorError(f"商店切换未确认，预期 {target.name}，最后看到 {frame.page.name}，已停止输入")


def _switch(io, current, read, *, shop):
    page = ui.Page.SHOP if shop else ui.Page.BOARD

    def matches(frame):
        if frame.page.name != current.page:
            return False
        if shop:
            return True
        from .snapshot import Snapshot
        visible = Snapshot.from_frame(frame, allow_empty_shop=True)
        return visible.shop == current.shop and visible.refresh_cost == current.refresh_cost

    switch_panel(io.frame, lambda _, point: io.inspect(point), current, shop=shop, validate=matches, emit=io.emit)
    # 面板已连续两帧到位，但随后的多帧 OCR 仍可能遇到动画。只补读，不再点击或重新询问顾问。
    try:
        fresh = read()
    except UnstableFrame:
        io.check()
        io.emit("navigation", op="shop_open" if shop else "shop_close",
                status="reread", stage=current.stage, page=page.name)
        sleep(0.2)
        io.check()
        fresh = read()
    io.check()
    if fresh.page != page.name or not _same_node(current, fresh):
        raise ViewChanged("商店和棋盘不属于同一备战状态")
    return fresh


class PreparationViews:
    def __init__(self, read, rewards_pending=None):
        self.read = read
        self.rewards_pending = rewards_pending
        self.catalog = None

    def scan(self, io):
        shop = self.read()
        if shop.page != "SHOP" or not shop.stage:
            raise ViewChanged("读取商店时页面已改变")
        _switch(io, shop, self.read, shop=False)
        board = io.frame()
        if board.page != ui.Page.BOARD or board.stage != shop.stage or board.shop_open:
            raise ViewChanged("准备查看卡位时棋盘已改变")
        # 选项可直达商店，绕过整局的棋盘入口。拾取可能改变余额、背包和卡位，
        # 此时丢弃本次商店读数，在重新观察棋盘后沿用原有收取和回执流程。
        if self.rewards_pending and self.rewards_pending(board):
            raise BoardRewardsPending("收起商店后仍有晶矿，先返回棋盘核对奖励")
        io.roster.scan(io, board)
        self.catalog = shop

    def combine(self, board):
        shop = self.catalog
        if not shop:
            return board
        if board.page != "BOARD" or not _same_node(shop, board) or board.choice_kind:
            raise ViewChanged("棋盘与商店读数不一致")
        if board.enemy_affixes and shop.enemy_affixes and board.enemy_affixes != shop.enemy_affixes:
            raise ViewChanged("商店和棋盘敌方词缀不一致")
        allowed = list(board.allowed)
        if shop.shop and ("s" in allowed or any(k.startswith("B") for k in board.empty)
                          or any(mergeable(board.pieces, card) for card in shop.shop)):
            allowed.append("b")
        if "rf" in shop.allowed:
            allowed.append("rf")
        return replace(board, page="SHOP", allowed=tuple(allowed), shop=shop.shop, uncollected_columns=shop.uncollected_columns,
                       enemy_affixes=board.enemy_affixes or shop.enemy_affixes,
                       traits=board.traits or shop.traits,
                       shop_version=shop.shop_version, sold_out=shop.sold_out,
                       refresh_cost=shop.refresh_cost, free_refreshes=shop.free_refreshes, free_label=shop.free_label)

    def focus(self, io, op, current):
        if not self.catalog:
            return current
        shop = op.code in ("b", "rf")
        if current.page == ("SHOP" if shop else "BOARD"):
            return current
        fresh = _switch(io, current, self.read, shop=shop)
        if shop:
            catalog = self.catalog
            if (fresh.shop != catalog.shop or fresh.sold_out != catalog.sold_out
                    or fresh.uncollected_columns != catalog.uncollected_columns
                    or fresh.refresh_cost != catalog.refresh_cost
                    or fresh.free_refreshes != catalog.free_refreshes or fresh.free_label != catalog.free_label):
                raise ViewChanged("重新打开商店时商品或刷新报价已改变")
        else:
            # 买牌可能触发合成或自动换位，不能靠原坐标推断新成员。
            self.catalog = current
            io.roster.scan(io, io.frame())
            board = self.read()
            if board.page != "BOARD" or not _same_node(fresh, board):
                raise ViewChanged("购入后棋盘已改变")
            fresh = board
        return fresh
