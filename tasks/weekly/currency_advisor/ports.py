"""替换实现只需满足这些结构接口，无需继承 M7A 的类。"""

from collections.abc import Callable
from typing import Protocol, Literal, runtime_checkable
from dataclasses import dataclass

from .protocol import Op
from .snapshot import Snapshot

Check = Callable[[], None]
Outcome = Literal["verified", "no_effect", "unknown", "partial"]


@dataclass(frozen=True)
class Selection:
    """派发期间连续观察到的选中证据，只供这一笔的回执使用。"""
    stage: str
    kind: str
    choices: tuple[str, ...]
    index: int


@dataclass
class EquipAttempt:
    """仅在拖拽前没有残留提示时跟踪本笔穿戴拒绝。"""
    refused: bool = False


class Control(Protocol):
    @property
    def control_epoch(self) -> int: ...
    def checkpoint(self) -> None: ...
    def check_stop(self) -> None: ...
    def is_paused(self) -> bool: ...


class Advisor(Protocol):
    def exchange(self, message: dict, *, deadline: float, check: Check) -> dict: ...


@runtime_checkable
class Preparation(Protocol):
    def prepare(self, check: Check) -> None:
        """仅执行模式可用。允许有界的详情查看，不得改变游戏资源。"""
        ...


@runtime_checkable
class Continuation(Protocol):
    def advance(self, before: Snapshot, after: Snapshot, check: Check) -> bool:
        """多计划模式下进入同节点的下一个决策页面。不得代替顾问决定业务动作。"""
        ...


@runtime_checkable
class Restoration(Protocol):
    def restore(self, facts: dict) -> None:
        """恢复本地身份核对依据，不得产生游戏输入。"""
        ...


@runtime_checkable
class RailRestoration(Protocol):
    def restore_rail(self, facts: dict) -> None:
        """仅供开拓商店叠层核对首步撤下的后台角色，不得产生游戏输入。"""
        ...


@runtime_checkable
class InvestmentCheck(Protocol):
    def read_investment_check(self) -> Snapshot:
        """只读已打开的投资信息面板，其他页面沿用普通观察。"""
        ...


@runtime_checkable
class EquipmentCheck(Protocol):
    def read_equipment_check(self, before: dict, source: str, target: str) -> Snapshot:
        """人工穿戴对账时，按上一笔已确认的备席上场校正肖像。"""
        ...


@runtime_checkable
class ItemReceiptCheck(Protocol):
    def inspect_item_receipt(self, op: Op, before: dict, check: Check) -> Snapshot | None:
        """仅在线执行模式下，背包已核实扣料但被动装备角标不可读时，只读查看一次详情面板核对真实件数。"""
        ...


@runtime_checkable
class MoveReceiptCheck(Protocol):
    def inspect_move_receipt(self, op: Op, before: dict, check: Check) -> Snapshot | None:
        """仅在线执行模式下，原位已空、目标位已占且容量/星级/装备吻合但肖像被动未匹配时，只读查看一次目标详情核对姓名。"""
        ...


@runtime_checkable
class ReceiptReader(Protocol):
    def read_receipt(self, op: Op, before: dict):
        """动作回执专用单帧局部读取路径，容忍影响范围外的字段未知，不向顾问暴露。"""
        ...


@runtime_checkable
class ReceiptVLM(Protocol):
    def corroborate_receipt(self, op: Op, before: dict, obs) -> dict | None:
        """可选只读 VLM 辅助核验接口（第 4 级），不可绕过硬性资源/背包/节点不变量，不可直接清锁。"""
        ...


@runtime_checkable
class GardenRestoration(Protocol):
    def restore_garden(self, target: str) -> None:
        """仅在奇兽花园已经收起时观察被遮挡的上场位置，不产生输入。"""
        ...


class Backend(Protocol):
    def read(self) -> Snapshot:
        """只读，必须返回新观察。空缺值不得用过期缓存补齐。"""
        ...

    def dispatch(self, op: Op, before: Snapshot, check: Check) -> Selection | EquipAttempt | None:
        """只派发一次，最后输入边界必须再次调用 check()。返回不代表成功。"""
        ...

    def verify(self, op: Op, before: dict, after: Snapshot) -> Outcome:
        """纯判定。无明确证据返回 unknown，不能把旧帧当作失败。"""
        ...


@dataclass(frozen=True)
class Record:
    id: int
    match: str
    stage: str
    turn: int
    action: dict
    before: dict
    status: str
    after: dict | None
    reason: str


@runtime_checkable
class Inspection(Protocol):
    def configure_inspection(self, emit: Callable, cache: dict, save: Callable | None) -> None: ...


@runtime_checkable
class ScanStore(Protocol):
    def load_scan(self, match: str) -> dict: ...
    def save_scan(self, match: str, data: dict) -> None: ...


class Journal(Protocol):
    def next_turn(self) -> int: ...
    def next_epoch(self) -> int: ...
    def pending(self) -> Record | None: ...
    def interrupted_swap(self) -> dict | None: ...
    def begin_swap(self, data: dict) -> None: ...
    def end_swap(self) -> None: ...
    def plan(self, match: str, stage: str, turn: int, action: dict, before: dict) -> int: ...
    def transition(self, id: int, status: str, *, after: dict | None = None, reason: str = "") -> None: ...
    def history(self, match: str, stage: str, *, all_stages: bool = False) -> list[Record]: ...
    def load_context(self, match: str) -> dict: ...
    def save_context(self, match: str, data: dict) -> None: ...


@runtime_checkable
class MultiView(Protocol):
    """组合页面仅供规划。执行和账本只使用当时真正可见的页面。"""

    def planning_view(self, current: Snapshot) -> Snapshot: ...
    def focus(self, op: Op, current: Snapshot, check: Check) -> Snapshot: ...
