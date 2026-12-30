"""角色详情导航。只使用本地界面事实，不参与角色决策和交易派发。"""

from time import monotonic, sleep

from .. import currency_wars_ui as ui
from . import AdvisorError, ViewChanged

BOARDS = (ui.Page.BOARD, ui.Page.BENCH_FULL)
PANELS = (ui.Page.DETAIL, ui.Page.PARTNER_DETAIL)
# 在角色行上方和两行之间的空白区取点，避开头像、功能栏、返回键和出售区。
DISMISS = ((480, 260), (460, 522))
FALLBACK = (700, 280)


def detail_page(frame):
    """只在明确打开详情之后识别阶段文字被遮挡的面板。"""
    if frame.page != ui.Page.UNKNOWN or frame.stage is not None:
        return frame.page
    partner = (frame.has("特殊角色携带的装备无法拆除", area=(1390, 648, 1790, 706), contains=True)
               or frame.has("前台", "后台", "前后台", area=ui.PARTNER_DETAIL_ROLE)
               and frame.value(ui.EMPLOYEE_NAME, ui.PARTNER_DETAIL_NAME) and frame.texts(ui.PARTNER_DETAIL_TEXT))
    if partner:
        return ui.Page.PARTNER_DETAIL
    if (frame.find("出售", area=ui.DETAIL_SELL) and frame.has("详情", area=(1400, 879, 1598, 958))
            and frame.employee_name(local=True)):
        return ui.Page.DETAIL
    return frame.page


def _blank(frame, point):
    x, y = point
    area = x - 28, y - 22, x + 28, y + 22
    if getattr(frame, "texts", lambda _: ())(area):
        return False
    pixels = frame.crop(area)
    return bool(pixels.size and pixels.std(axis=(0, 1)).max() < 22)


def _board(frame, stage):
    return (frame.page in BOARDS and frame.stage == stage and not frame.shop_open
            and not frame.preparation_banner and frame.gold is not None and frame.capacity is not None)


def _identity(frame, panel):
    if panel == ui.Page.DETAIL:
        return frame.employee_name(local=True)
    return frame.value(ui.EMPLOYEE_NAME, ui.PARTNER_DETAIL_NAME)


def _same_panel(frame, panel, stage, name):
    if detail_page(frame) != panel or frame.stage not in (None, stage):
        return False
    return _identity(frame, panel) == name


def close(io, stage, opened, *, slot="", resume=False, precheck=None):
    """首次和补点前均重新取帧。过渡、身份变化和迟到回执不能触发额外点击。"""
    panel = detail_page(opened)
    if (not stage or panel not in PANELS or opened.stage not in (None, stage)
            or (resume and opened.stage != stage)):
        raise ViewChanged("无法核对角色详情所属节点，已停止输入")
    name = _identity(opened, panel)
    if resume and not name:
        raise AdvisorError("未核实残留的角色详情，已停止输入")
    start = monotonic()
    frame = io.frame() if precheck is None else precheck
    attempts = polls = 0
    previous = None

    def trace(status):
        io.emit("navigation", op="detail_close", status=status, page=frame.page.name, slot=slot,
                stage=stage, attempts=attempts, polls=polls, elapsed_ms=round((monotonic() - start) * 1000))

    def observe():
        nonlocal previous
        if _board(frame, stage):
            current = (frame.page, frame.gold, frame.capacity)
            if current == previous:
                return True
            previous = current
        else:
            previous = None
        return False

    retry = True
    for point in (*DISMISS, FALLBACK):
        if not retry or attempts >= 2:
            break
        if attempts:
            # 补点前再取一帧，吸收最后一次轮询之后才抵达的回执。
            frame = io.frame()
            polls += 1
        if frame.stage not in (None, stage):
            trace("changed")
            raise ViewChanged("关闭角色详情前节点已变化")
        # 只核对仍是原节点的详情面板（名字 OCR 单帧抖动不影响固定空白点关闭），点击前仍需通过 _blank 校验
        still_panel = (detail_page(frame) in PANELS and frame.stage in (None, stage)
                       and (not resume or frame.stage == stage))
        if still_panel:
            if not _blank(frame, point):
                continue
            attempts += 1
            trace("click")
            io.inspect(point)
        else:
            retry = False
            observe()
        for _ in range(6):
            sleep(0.16)
            frame = io.frame()
            polls += 1
            if observe():
                trace("verified")
                return frame
            if detail_page(frame) not in PANELS or (resume and frame.stage != stage):
                retry = False
            if frame.stage not in (None, stage) or frame.page not in (*BOARDS, *PANELS, ui.Page.UNKNOWN):
                retry = False
                break
    if previous:
        frame = io.frame()
        polls += 1
        if observe():
            trace("verified")
            return frame
    trace("unconfirmed")
    raise AdvisorError(f"角色详情关闭未确认（{slot or '续接'}，{stage}，最后页面 {frame.page.name}，"
                       f"点击 {attempts} 次，观察 {polls} 帧）。请核对面板和原节点后再续跑")
