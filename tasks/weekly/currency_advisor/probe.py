"""实机只读探针。只需要抓帧能力，不创建输入设备、账本或顾问连接。"""

from dataclasses import dataclass

from ..currency_wars_ui import Page
from . import AdvisorError, UnstableFrame
from .adapter import EdgeReader, read_visible
from .edge_choices import read_choice
from .knowledge import retrieve
from .session import Lease
from .snapshot import Snapshot


@dataclass(frozen=True)
class ProbeReport:
    page: str
    stage: str | None
    choices: int
    offers: int
    allowed: tuple[str, ...]
    hits: int
    missing_choices: bool
    enemy_affixes: int = 0

    def summary(self):
        stage = self.stage if self.stage and not self.stage.startswith("choice/") else "未显示"
        return (f"只读联调通过，页面 {self.page}，节点 {stage}，选项 {self.choices}，商品 {self.offers}，"
                f"具名敌方词缀 {self.enemy_affixes}，可见动作 {', '.join(self.allowed) or '无'}，知识命中 {self.hits} 条"
                + ("，存在未匹配选项" if self.missing_choices else ""))


def _decode(frame):
    if frame.image.size != (1920, 1080):
        raise AdvisorError("实机联调需要 1920×1080 的游戏画面")
    if frame.page in (Page.UNKNOWN, Page.CONFLICT, Page.DISCONNECTED):
        raise UnstableFrame("游戏连接或页面无法确认")
    if frame.page in (Page.BOARD, Page.SHOP, Page.BENCH_FULL):
        return read_visible(frame)
    state = read_choice(frame)
    if state is not None:
        # 被动观察光环无法核实目标身份。
        if frame.page == Page.HALO:
            return read_visible(frame)
        return state
    return Snapshot(frame.stage, None, None, None, None, None, None, None, None,
                    page=frame.page.name, allowed=(), enemy_affixes=getattr(frame, "enemy_affixes", ()))


def probe(capture, control, *, kb=None, timeout=15):
    lease = Lease.acquire(control, timeout)

    def observe():
        lease.check()
        frame = capture()
        lease.check()
        return frame

    reader = EdgeReader(observe, _decode)
    for attempt in range(3):
        try:
            state = reader()
            break
        except UnstableFrame:
            if attempt == 2:
                raise
    knowledge, missing = retrieve(kb, state)
    lease.check()
    return ProbeReport(state.page, state.stage, len(state.choices), len(state.shop or ()),
                       state.allowed, len(knowledge), missing, len(state.enemy_affixes))
