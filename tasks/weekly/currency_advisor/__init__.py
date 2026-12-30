"""货币战争 V4。包入口不初始化游戏、配置、连接或数据库。"""


class AdvisorError(RuntimeError):
    """只携带可展示的本地原因，不拼接远端原文。"""


class InvalidPlan(AdvisorError):
    """仅这类错误允许一次字段纠错。"""

    def __init__(self, field: str, reason: str, operation=None):
        self.operation = operation
        self.field = field
        self.reason = reason
        super().__init__(f"{field} {reason}")


class PlacementRejected(InvalidPlan):
    """备战决策的部署纠错耗尽，尚未进入执行器。"""


class StalePlan(AdvisorError):
    """观察值或控制权已变化，不能重发。"""


class ViewChanged(StalePlan):
    """新画面已使本轮计划失效，尚未派发本轮业务动作。"""


class BoardRewardsPending(ViewChanged):
    """收起商店后发现待收晶矿。尚未扫描或请求顾问，交回整局调度。"""


class UnstableFrame(AdvisorError):
    """操作后短暂转场，允许在同一回执窗口内重新取帧。"""

    def __init__(self, *args, diagnosis="unclassified"):
        super().__init__(*args)
        self.diagnosis = diagnosis


class LeaseTimeout(AdvisorError):
    """单步租约已到截止时间。"""


class AdvisorTimeout(AdvisorError):
    """顾问请求已发出但未在期限内返回决策；本计划尚未派发任何游戏动作。"""


class DispatchTimeout(AdvisorError):
    """已派发输入后的阶段等待超时，可交由有界只读回执核对，证据不足时仍保留交易锁。"""

    def __init__(self, message: str, *, stage: str, diagnostic: str = "", details: dict | None = None):
        self.stage = stage
        self.diagnostic = diagnostic
        self.details = dict(details) if details else {}
        super().__init__(message)
