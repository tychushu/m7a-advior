from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.weekly.currency_advisor import edge_input as cdp_input
from tasks.weekly.currency_advisor.edge_input import input_guard
from module.automation.input_base import observe_input_dispatch


@pytest.fixture
def backend(monkeypatch):
    clock = SimpleNamespace(now=0.0)

    def sleep(seconds):
        clock.now += seconds

    monkeypatch.setattr(cdp_input, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep))
    monkeypatch.setattr(cdp_input.pause_ctl, "check_stop", lambda: None)
    events = []
    game = SimpleNamespace(execute_cdp_cmd=lambda _, event: events.append(event.copy()))
    return cdp_input.CdpInput(game, Mock()), events, clock


def test_guard_runs_before_dispatch_observer_and_nests(backend):
    handler, _, _ = backend
    calls = []

    def denied():
        raise RuntimeError("paused")

    with observe_input_dispatch(lambda _: calls.append("dispatch")):
        with input_guard(lambda: calls.append("outer")):
            with input_guard(denied), pytest.raises(RuntimeError, match="paused"):
                handler._begin_dispatch()
            assert calls == ["outer"]
            assert handler._begin_dispatch()
    assert calls == ["outer", "outer", "dispatch"]


def test_timed_drag_six_stages(backend):
    handler, events, clock = backend
    timing = cdp_input.DragTiming(.04, .05, .06, .1, .07, .08)
    with cdp_input.drag_timing(timing):
        assert handler.mouse_drag(10, 20, 110, 20)
    assert clock.now == pytest.approx(sum(vars(timing).values()))
    pressed = next(i for i, e in enumerate(events) if e["type"] == "mousePressed")
    assert pressed > 1
    assert events[pressed]["x"] == 10
    assert events[-1]["type"] == "mouseReleased"
    assert events[-1]["x"] == 110
    assert any(e["x"] == 18 for e in events[pressed + 1:-1])
    assert all(e["buttons"] == 1 for e in events[pressed:-1])


def test_guard_interrupts_drag_and_releases(backend):
    handler, events, _ = backend

    def guard():
        if any(e["type"] == "mousePressed" for e in events):
            raise RuntimeError("epoch changed")

    with cdp_input.drag_timing(cdp_input.DragTiming()), input_guard(guard):
        with pytest.raises(RuntimeError, match="epoch changed"):
            handler.mouse_drag(10, 20, 110, 20)
    assert [e["type"] for e in events] == ["mouseMoved", "mousePressed", "mouseReleased"]


def test_click_denied_before_press(backend):
    handler, events, _ = backend

    def guard():
        raise RuntimeError("paused")

    with input_guard(guard), pytest.raises(RuntimeError, match="paused"):
        handler.mouse_click(10, 20)
    assert not events


def test_failed_press_still_releases(backend):
    handler, events, _ = backend

    def dispatch(_, event):
        events.append(event.copy())
        if event["type"] == "mousePressed":
            raise OSError("lost acknowledgement")

    handler.cloud_game.execute_cdp_cmd = dispatch
    with cdp_input.drag_timing(cdp_input.DragTiming()):
        with pytest.raises(OSError):
            handler.mouse_drag(10, 20, 110, 20)
    assert events[-1]["type"] == "mouseReleased"


def test_timing_restores_default_and_rejects_invalid_values(backend):
    handler, events, _ = backend
    with pytest.raises(ValueError):
        cdp_input.DragTiming(move=float("nan"))
    with cdp_input.drag_timing(cdp_input.DragTiming(move=0)):
        pass
    assert handler.mouse_drag(1, 2, 5, 6, duration=0)
    assert [e["type"] for e in events] == [
        "mouseMoved", "mousePressed", "mouseMoved", "mouseReleased"
    ]


def test_navigation_key_cannot_resume_after_focus(backend):
    handler, events, _ = backend

    def guard():
        if events:
            raise RuntimeError("changed during focus")

    with input_guard(guard), pytest.raises(RuntimeError, match="changed during focus"):
        handler.press_key("esc")
    assert [event["type"] for event in events] == ["mouseMoved"]


@pytest.mark.parametrize("interrupt", ["none", "hover", "hold"])
def test_r3_click_order_and_release(backend, monkeypatch, interrupt):
    from tasks.weekly.currency_advisor import adapter

    device, events, _ = backend
    elapsed = []
    monkeypatch.setattr(adapter, "sleep", elapsed.append)

    def check():
        if (interrupt == "hover" and elapsed) or (interrupt == "hold" and len(elapsed) >= 2):
            raise RuntimeError("paused")

    control = adapter.EdgeInput(device, click_seconds=(0.03, 0.08, 0.04))
    if interrupt == "none":
        control.click((1398, 984), check)
        assert elapsed == [0.03, 0.08, 0.04]
    else:
        with pytest.raises(RuntimeError, match="paused"):
            control.click((1398, 984), check)
    expected = [("mouseMoved", 12, 12, 0), ("mouseMoved", 1398, 984, 0)]
    if interrupt != "hover":
        expected.extend([("mousePressed", 1398, 984, 1), ("mouseReleased", 1398, 984, 0)])
    if interrupt == "none":
        expected.append(expected[0])
    assert [(e["type"], e["x"], e["y"], e["buttons"]) for e in events] == expected


@pytest.mark.parametrize("view", [{}, {"clientWidth": 1363, "clientHeight": 905}, {"scale": 2}, {"offsetX": 5}])
def test_r3_mismatched_viewport_stops_before_input(backend, view):
    from tasks.weekly.currency_advisor import adapter, AdvisorError

    device, events, _ = backend
    base = dict(clientWidth=1920, clientHeight=1080, scale=1, offsetX=0, offsetY=0)

    def dispatch(command, event):
        if command == "Page.getLayoutMetrics":
            return {"cssVisualViewport": base | view} if view else {}
        events.append(event)

    device.cloud_game.execute_cdp_cmd = dispatch
    with pytest.raises(AdvisorError, match="可视区域"):
        adapter.EdgeInput(device, viewport=device.check_viewport).click((1624, 982), lambda: None)
    assert not events


@pytest.mark.parametrize("elapsed,warned", [(0.02, False), (2.5, True)])
def test_mouse_move_logs_warning_when_slow(backend, elapsed, warned):
    handler, events, clock = backend

    def dispatch(_, event):
        events.append(event.copy())
        clock.now += elapsed

    handler.cloud_game.execute_cdp_cmd = dispatch
    assert handler.mouse_move(12, 12) is True
    assert handler.logger.warning.called is warned
    if warned:
        assert "visibilityState=hidden" in handler.logger.warning.call_args[0][0]
