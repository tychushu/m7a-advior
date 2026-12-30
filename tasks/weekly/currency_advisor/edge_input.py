"""V4 专用输入。标准 CDP 后端保持原样，只有本实例使用分段拖动和控制检查。"""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, fields
import math
import subprocess
import sys
import time
from typing import Callable

from module.automation.cdp_input import CdpInput as BaseCdpInput
from module.automation.input_base import input_deadline_reached
from utils.pause import pause_ctl

from . import AdvisorError


_input_guard = ContextVar("advisor_input_guard", default=None)


@contextmanager
def input_guard(check: Callable[[], None]):
    """在输入派发前检查当前控制许可。嵌套守卫均须通过。"""
    previous = _input_guard.get()

    def check_all():
        if previous is not None:
            previous()
        check()

    token = _input_guard.set(check_all)
    try:
        yield
    finally:
        _input_guard.reset(token)


def check_input_guard():
    if (check := _input_guard.get()) is not None:
        check()


@dataclass(frozen=True)
class DragTiming:
    """拖拽六阶段时长，单位秒。"""
    move_to_start: float = 0.0
    hold: float = 0.0
    start_drag: float = 0.0
    move: float = 0.5
    end_hold: float = 0.0
    settle: float = 0.0

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{field.name} 必须为非负有限数值")


_drag_timing = ContextVar("cdp_drag_timing", default=None)


class _DragUnavailable(Exception):
    pass


@contextmanager
def drag_timing(timing: DragTiming, *, via=None, waypoints=None):
    """在当前执行上下文中启用分段拖拽。"""
    if not isinstance(timing, DragTiming):
        raise TypeError("timing 必须为 DragTiming")
    token = _drag_timing.set((timing, via, tuple(waypoints) if waypoints else None))
    try:
        yield
    finally:
        _drag_timing.reset(token)


class CdpInput(BaseCdpInput):
    def _begin_dispatch(self):
        check_input_guard()
        return super()._begin_dispatch()

    def press_key(self, key, wait_time=0.2):
        check_input_guard()
        self.focus()
        payload = self._get_key_payload(key, "keyDown")
        if payload is None or not self._begin_dispatch():
            return False
        try:
            self.cloud_game.execute_cdp_cmd("Input.dispatchKeyEvent", {"type": "keyDown", **payload})
            time.sleep(wait_time)
        finally:
            self._dispatch_key_event(key, "keyUp")
        check_input_guard()
        return True

    def recover_hidden_tab(self, check):
        """慢停靠后只恢复当前游戏标签一次。恢复后重新检查页面和视口，不发送游戏输入。"""
        def visible_state():
            check()
            result = self.cloud_game.execute_cdp_cmd("Runtime.evaluate", {
                "expression": "document.visibilityState", "returnByValue": True,
            })
            check()
            return (result or {}).get("result", {}).get("value")

        state = visible_state()
        if state == "visible":
            return False
        if state != "hidden":
            raise AdvisorError("Edge 停靠缓慢且页面可见性未确认，已停止扫描")
        check()
        self.cloud_game.execute_cdp_cmd("Page.bringToFront", {})
        for _ in range(3):
            check()
            time.sleep(0.15)
            if visible_state() == "visible":
                self.check_viewport()
                check()
                return True
        if sys.platform == "darwin" and self._activate_edge_window():
            for _ in range(3):
                check()
                time.sleep(0.3)
                if visible_state() == "visible":
                    self.check_viewport()
                    check()
                    return True
        raise AdvisorError("Edge 游戏标签仍处于后台，已在扫描前停止，请恢复窗口可见")

    def _activate_edge_window(self):
        """macOS 遮挡检测下 bringToFront 不会把被完全盖住的窗口提到前台；仅做 OS 激活，不发游戏输入。"""
        # 只恢复唯一的星铁网页窗口，避免同时展开用户的其他 Edge 窗口。
        script = """
tell application "Microsoft Edge"
    set targetWindow to missing value
    repeat with win in windows
        if (URL of active tab of win) starts with "https://sr.mihoyo.com/" then
            if targetWindow is not missing value then error "ambiguous game window"
            set targetWindow to contents of win
        end if
    end repeat
    if targetWindow is missing value then error "missing game window"
    set miniaturized of targetWindow to false
    set index of targetWindow to 1
    activate
end tell
"""
        try:
            result = subprocess.run(["osascript", "-e", script], timeout=4,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            return result.returncode == 0
        except Exception:
            return False

    def check_viewport(self):
        check_input_guard()
        metrics = self.cloud_game.execute_cdp_cmd("Page.getLayoutMetrics", {})
        view = (metrics or {}).get("cssVisualViewport") or {}
        if (view.get("clientWidth"), view.get("clientHeight"), view.get("scale"),
                view.get("offsetX"), view.get("offsetY")) != (1920, 1080, 1, 0, 0):
            raise AdvisorError("当前 Edge 可视区域与 1920×1080 输入坐标不一致，已停止输入")

    def mouse_up(self):
        # 按键释放后 buttons 必须为零。即使暂停或超时，也要尝试释放。
        try:
            self.cloud_game.execute_cdp_cmd("Input.dispatchMouseEvent", {
                "type": "mouseReleased", "button": "left", "buttons": 0,
                "x": self.last_x, "y": self.last_y, "clickCount": 1, "pointerType": "mouse",
            })
            self.logger.debug(f"鼠标释放 ({self.last_x}, {self.last_y})")
            return True
        except Exception:
            return False

    def mouse_move(self, x, y):
        check_input_guard()
        started = time.monotonic()
        if not self._has_driver() or input_deadline_reached(started):
            return False
        self.cloud_game.execute_cdp_cmd("Input.dispatchMouseEvent", {
            "type": "mouseMoved", "x": x, "y": y, "pointerType": "mouse", "buttons": 0,
        })
        self.last_x, self.last_y = x, y
        elapsed = time.monotonic() - started
        self.logger.debug(f"V4 鼠标移动 ({x}, {y})，CDP 耗时 {elapsed:.3f} 秒")
        if elapsed >= 2.0:
            self.logger.warning(
                f"V4 鼠标移动 ({x}, {y}) 耗时 {elapsed:.3f} 秒，"
                "疑似 Edge 窗口被遮挡进入后台节流（visibilityState=hidden）"
            )
        return True

    def mouse_drag(self, start_x, start_y, end_x, end_y, duration=0.5, end_pause=0.0, repeats=1):
        config = _drag_timing.get()
        if config is None:
            return super().mouse_drag(start_x, start_y, end_x, end_y, duration, end_pause, repeats)

        timing, via, waypoints = config

        def dispatch(event_type, buttons):
            self.cloud_game.execute_cdp_cmd("Input.dispatchMouseEvent", {
                "type": event_type,
                "button": "left" if buttons or event_type == "mouseReleased" else "none",
                "buttons": buttons,
                "x": self.last_x, "y": self.last_y,
                "modifiers": self.active_modifiers,
                "clickCount": 1 if event_type != "mouseMoved" else 0,
                "pointerType": "mouse",
            })

        try:
            for _ in range(repeats):
                self._timed_drag(start_x, start_y, end_x, end_y, timing, dispatch, via, waypoints)
            return True
        except _DragUnavailable:
            return False

    def _timed_drag(self, start_x, start_y, end_x, end_y, timing, dispatch, via, waypoints=None):
        def check():
            pause_ctl.check_stop()
            if not self._has_driver() or input_deadline_reached(time.monotonic()):
                raise _DragUnavailable()
            check_input_guard()

        def wait(seconds):
            until = time.monotonic() + seconds
            while True:
                check()
                remaining = until - time.monotonic()
                if remaining <= 0:
                    return
                time.sleep(min(1 / 60, remaining))

        def move(x1, y1, x2, y2, seconds, buttons):
            started = time.monotonic()
            if via is not None:
                # 慢速奖励球横扫仅发送起点、球心和终点，避免每段先重复发送当前位置。
                check()
                self.last_x, self.last_y = x2, y2
                dispatch("mouseMoved", buttons)
                wait(max(0, seconds - (time.monotonic() - started)))
                return
            while True:
                check()
                elapsed = time.monotonic() - started
                progress = min(1.0, elapsed / seconds) if seconds else 1.0
                self.last_x = round(x1 + (x2 - x1) * progress)
                self.last_y = round(y1 + (y2 - y1) * progress)
                dispatch("mouseMoved", buttons)
                remaining = seconds - elapsed
                if progress >= 1 or remaining <= 1e-9:
                    return
                time.sleep(min(1 / 60, remaining))

        approach = time.monotonic()
        try:
            move(self.last_x, self.last_y, start_x, start_y, timing.move_to_start, 0)
        finally:
            elapsed = time.monotonic() - approach
            if elapsed >= 1:
                self.logger.debug(f"V4 拖动按下前移至起点阶段耗时 {elapsed:.3f} 秒")
        if not self._begin_dispatch():
            raise _DragUnavailable()
        # 即使按下请求报错，浏览器也可能已经收到，必须尝试释放。
        try:
            dispatch("mousePressed", 1)
            wait(timing.hold)
            dx, dy = end_x - start_x, end_y - start_y
            distance = math.hypot(dx, dy)
            fraction = min(1.0, 8 / distance) if distance else 1.0
            mid_x, mid_y = start_x + dx * fraction, start_y + dy * fraction
            if via is not None:
                mid_x, mid_y = via
            move(start_x, start_y, mid_x, mid_y, timing.start_drag, 1)
            if waypoints and via is None:
                # 绕开无关卡牌热区的折线路径，总拖动时长不变。
                path = [(mid_x, mid_y), *waypoints, (end_x, end_y)]
                legs = list(zip(path, path[1:]))
                lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in legs]
                total = sum(lengths) or 1.0
                for (a, b), length in zip(legs, lengths):
                    move(a[0], a[1], b[0], b[1], timing.move * length / total, 1)
            else:
                move(mid_x, mid_y, end_x, end_y, timing.move, 1)
            wait(timing.end_hold)
        finally:
            dispatch("mouseReleased", 0)
        wait(timing.settle)
