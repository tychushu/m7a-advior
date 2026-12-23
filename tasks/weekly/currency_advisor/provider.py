"""给二次开发者的进程内顾问接口，无需实现 Socket、分帧或控制消息。"""

from dataclasses import dataclass, field
from typing import Callable

from .ports import Check
from .snapshot import Snapshot


@dataclass(frozen=True)
class Query:
    snapshot: Snapshot
    scene: str
    turn: int
    correction: str
    context: dict
    receipts: tuple
    deadline: float
    check: Check
    knowledge: dict[str, str] = field(default_factory=dict)


class LocalAdvisor:
    """同步策略由调用方注入。长任务应在等待期间调用 query.check() 并遵守 deadline。"""

    def __init__(self, choose: Callable[[Query], dict]):
        self.choose = choose

    def decide(self, query: Query) -> dict:
        query.check()
        value = self.choose(query)
        query.check()
        return value
