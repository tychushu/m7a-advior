"""借助原版 PauseController 的输入释放通知使短暂停前的计划失效。"""

from threading import Lock


class PauseControl:
    def __init__(self, pause):
        self._lock = Lock()
        self._generation = 0
        self.checkpoint = pause.checkpoint
        self.check_stop = pause.check_stop
        self.is_paused = pause.is_paused
        # 原版只保存弱引用。任务持有本对象，结束后无需改动全局控制器。
        pause.register_input(self)

    def release_all(self):
        # 暂停、停止和进入暂停卡点都可能调用。代次只比较是否相等。
        with self._lock:
            self._generation += 1

    @property
    def control_epoch(self):
        with self._lock:
            return self._generation


def as_control(control):
    return control if hasattr(control, "control_epoch") else PauseControl(control)
