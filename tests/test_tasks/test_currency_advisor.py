"""V4 只读入口和 Unix Socket 往返，无需浏览器、真实宿主或游戏。"""

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import socket
import struct
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tasks.weekly import currency_wars as task
from tasks.weekly.currency_advisor import AdvisorError, adapter, controller, protocol, transport
from tasks.weekly.currency_advisor.snapshot import Snapshot
from tasks.weekly.currency_wars_strategy import Offer, Slot
from tasks.weekly.currency_wars_ui import Page
from utils.pause import PauseController, RunStopRequested


def shop(**kwargs):
    values = dict(page=Page.SHOP, stage="1-3", gold=9, squad_health=75, level=3, capacity=(2, 3),
                  experience=(0, 4), shop_auto_refreshing=False, shop_refresh_price=2,
                  offers=(Offer("三月七", 3, (1000, 194), 2), Offer("白露", 2, (400, 194), 0)),
                  image=b"private", labels=("UID",))
    return SimpleNamespace(**(values | kwargs))


def reply(turn, **kwargs):
    return dict(t=turn, ms=4, rg=5, ops=[{"b": 3}]) | kwargs


READY = dict(ok=True, model_guard="neon_medium", ready=True, pending=False, reason="", retry_after_ms=0)


def encode(data):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    return struct.pack("<I", len(body)) + body


@contextmanager
def bridge(monkeypatch, *handlers):
    if not hasattr(socket, "AF_UNIX") or not hasattr(os, "getuid"):
        pytest.skip("宿主要求 Unix Socket 所有者和权限")
    # macOS 的 pytest 临时目录可能超出 sockaddr_un 路径上限。
    with tempfile.TemporaryDirectory(dir="/tmp") as directory, socket.socket(socket.AF_UNIX) as server:
        path = str(Path(directory) / "advisor.sock")
        server.bind(path)
        os.chmod(path, 0o600)
        server.listen()
        server.settimeout(3)
        monkeypatch.setenv("M7A_ADVISOR_SOCKET", path)
        received = []

        def run():
            for handler in handlers:
                conn, _ = server.accept()
                with conn, conn.makefile("rb") as reader:
                    conn.settimeout(2)
                    size, = struct.unpack("<I", reader.read(4))
                    message = json.loads(reader.read(size).decode("utf-8"))
                    received.append(message)
                    response = handler(message)
                    if response is not None:
                        conn.sendall(response[:2])
                        conn.sendall(response[2:])

        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(run)
            yield received
            future.result(timeout=5)


@pytest.fixture
def readonly(monkeypatch):
    monkeypatch.setenv("M7A_GEMINI_ADVISOR", "1")
    monkeypatch.setattr(task, "cfg", SimpleNamespace(browser_type="edge", control_backend="cloud",
                                                     ui_profile="pc_1080"))
    monkeypatch.setattr(task, "pause_ctl", PauseController())
    monkeypatch.setattr(task, "auto", Mock(spec=[]))
    monkeypatch.setattr(task, "log", Mock())
    war = task.CurrencyWars()
    monkeypatch.setattr(adapter, "capture", Mock(side_effect=shop))
    war._observe = Mock(side_effect=AssertionError("只读模式不允许恢复或导航"))
    return war


def test_readonly_round_trip(monkeypatch, readonly):
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda req: encode(dict(ok=True, model="neon_medium", decision=reply(req["turn"])))) as messages:
        assert readonly.start(resume=True) is True
    health, req = messages
    assert health == {"kind": "advisor_health"}
    assert req["protocol"] == "v4" and req["kind"] == "advise" and req["scene"] == "shop_decision"
    assert req["image_b64"] is None and req["session_epoch"] == 0 and req["rotate_session"] is False
    assert 0 < req["timeout_sec"] <= 45 and 1 <= len(req["req_id"]) <= 64
    assert "private" not in str(req) and "UID" not in str(req)
    assert 1 <= len(req["prompt"]) <= 4000
    state = json.loads(req["prompt"].split("\n")[-1])
    assert [card["column"] for card in state["shop"]] == [1, 3]
    assert "建议购买列：3" in task.log.info.call_args.args[0]
    assert adapter.capture.call_count == 2
    readonly._observe.assert_not_called()
    assert readonly.result is None and not task.auto.mock_calls


def test_board_only_uses_visible_slots(monkeypatch, readonly):
    frame = shop(page=Page.BOARD, shop_open=False, slots=lambda: (Slot("front", 1, (1, 1), True),),
                 card_stars=lambda _: 2, card_equipment=lambda _: 1,
                 slot_mark=lambda _: b"portrait", slot_portrait_matches=lambda *_: True)
    adapter.capture.side_effect = lambda: frame
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda req: encode(dict(ok=True, model="neon_medium", decision=reply(req["turn"], ops=[])))) as messages:
        assert readonly.start(resume=True)
    assert messages[1]["scene"] == "prep_plan"
    data = json.loads(messages[1]["prompt"].split("\n")[-1])
    assert "shop" not in data and data["occupied"] == [["front", 2, 2, 1]]
    assert "portrait" not in str(messages)
    frame.slot_portrait_matches = lambda *_: False
    assert not Snapshot.from_frame(frame).same_positions(frame, frame)


def test_rejects_changed_shop(monkeypatch, readonly):
    adapter.capture.side_effect = [shop(), shop(gold=8)]
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda req: encode(dict(ok=True, model="neon_medium", decision=reply(req["turn"])))):
        with pytest.raises(task.CurrencyWarsUnavailable, match="盘面已变化"):
            readonly.start(resume=True)
    task.log.info.assert_not_called()


@pytest.mark.parametrize("interrupt", ["pause", "stop"])
def test_inflight_request_cancelled(monkeypatch, readonly, interrupt):
    from tasks.weekly.currency_advisor.control import as_control

    pause = task.pause_ctl
    observer = as_control(pause)
    pause.start_in_memory()

    def interrupt_request(_):
        if interrupt == "stop":
            pause.request_stop()
        else:
            pause.request_pause()
            pause.request_resume()

    try:
        with bridge(monkeypatch, lambda _: encode(READY), interrupt_request,
                    lambda _: encode({"ok": True, "status": "cancelled"})) as messages:
            with pytest.raises(RunStopRequested if interrupt == "stop" else task.CurrencyWarsUnavailable):
                readonly.start(resume=True)
        assert messages[2] == dict(kind="cancel", req_id=messages[1]["req_id"], session_epoch=0)
        assert observer.control_epoch > 0
    finally:
        pause.stop_in_memory()


@pytest.mark.parametrize("kwargs", [{"pending": True}, {"ready": False}, {"ok": False}])
def test_unavailable_never_captures_or_plays(monkeypatch, readonly, kwargs):
    with bridge(monkeypatch, lambda _: encode(READY | kwargs)):
        with pytest.raises(task.CurrencyWarsUnavailable):
            readonly.start(resume=True)
    adapter.capture.assert_not_called()


@pytest.mark.parametrize("kwargs", [{}, {"loop": True}, {"weekly": True}])
def test_readonly_cannot_run_regular_game(readonly, kwargs):
    if kwargs.get("weekly"):
        assert readonly.start(**kwargs) is False
    else:
        with pytest.raises(task.CurrencyWarsUnavailable):
            readonly.start(**kwargs)
    adapter.capture.assert_not_called()


@pytest.mark.parametrize("flag", [None, "0", "true", "01"])
def test_disabled_does_not_enter_advisor(monkeypatch, readonly, flag):
    if flag is None:
        monkeypatch.delenv("M7A_GEMINI_ADVISOR")
    else:
        monkeypatch.setenv("M7A_GEMINI_ADVISOR", flag)
    readonly._run_advisor = Mock(side_effect=AssertionError)
    task.cfg.get_value = Mock(return_value="invalid-strategy")
    with pytest.raises(task.CurrencyWarsError, match="策略配置无效"):
        readonly.start(resume=True)
    readonly._run_advisor.assert_not_called()


@pytest.mark.parametrize("fields", [
    {"t": 6}, {"t": True}, {"ms": False}, {"ms": 2}, {"rg": 7}, {"rg": -1}, {"ms": 4.0},
    {"ops": [{"b": 2}]}, {"ops": [{"b": True}]}, {"ops": [{"b": 3}, {"b": 3}]},
    {"ops": [{"s": 1}]}, {"ops": [{"b": 3, "s": 1}]}, {"ops": [{"b": 1}, {"b": 3}]},
    {"extra": "invalid"}, {"ops": None},
])
def test_invalid_advice_rejected(fields):
    with pytest.raises(AdvisorError):
        protocol.parse_decision(reply(7, **fields), Snapshot.from_frame(shop()), 7)


@pytest.mark.parametrize("fields", [{"page": Page.UNKNOWN}, {"shop_auto_refreshing": True},
                                     {"gold": None}, {"offers": ()}])
def test_missing_evidence_no_request(fields):
    with pytest.raises(AdvisorError):
        Snapshot.from_frame(shop(**fields))


@pytest.mark.parametrize("data", [
    b"\x01", struct.pack("<I", 2**21 + 1), struct.pack("<I", 0),
    struct.pack("<I", 1) + b"\xff", struct.pack("<I", 5) + b"{}",
    struct.pack("<I", 22) + b'{"ok":true,"ok":false}',
    encode({"ok": False, "error": "secret"}), encode({"ok": 1}),
])
def test_strict_socket_frames(monkeypatch, data):
    with bridge(monkeypatch, lambda _: data):
        with pytest.raises(AdvisorError) as exc:
            transport.exchange(os.environ["M7A_ADVISOR_SOCKET"], {"kind": "advisor_health"},
                               deadline=time.monotonic() + 2, check=lambda: None)
    assert "secret" not in str(exc.value)


def test_insecure_socket_path(tmp_path):
    if not hasattr(os, "getuid"):
        pytest.skip("仅 Unix 宿主")
    path = tmp_path / "fake"
    path.touch(mode=0o600)
    with pytest.raises(AdvisorError, match="0600"):
        transport.exchange(str(path), {}, deadline=time.monotonic() + 2, check=lambda: None)


def test_capture_ignores_interruptions_that_can_stop_browser(monkeypatch):
    from PIL import Image
    from module import game, ocr

    browser = Mock(spec=["_take_browser_screenshot", "_decode_screenshot"])
    browser._take_browser_screenshot.return_value = b"raw"
    browser._decode_screenshot.return_value = Image.new("RGB", (1920, 1080))
    monkeypatch.setattr(game, "cloud_game", browser)
    monkeypatch.setattr(ocr.ocr, "recognize_multi_lines", Mock(return_value=[]))
    assert adapter.capture().labels == ()
    browser._take_browser_screenshot.assert_called_once_with()
    browser._decode_screenshot.assert_called_once_with(b"raw")


def test_deadline_is_shared_by_all_frame_fragments(monkeypatch):
    clock = iter([0.0, 0.2, 0.4])
    monkeypatch.setattr(transport, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    sock = Mock()
    sock.recv.return_value = b"x"
    with pytest.raises(AdvisorError, match="超时"):
        transport._read(sock, 4, 0.3, lambda: None)
    assert sock.recv.call_count == 2


def test_cancel_failure_does_not_hide_timeout(monkeypatch):
    exchange = Mock(side_effect=[READY, AdvisorError("等待顾问超时"), AdvisorError("取消失败")])
    monkeypatch.setattr(transport, "exchange", exchange)
    with pytest.raises(AdvisorError, match="等待顾问超时"):
        controller.analyze(shop, PauseController())
    assert exchange.call_args.args[1]["kind"] == "cancel"


def test_protocol_examples_shared_with_extension():
    cases = Path(__file__).parent / "fixtures" / "currency_advisor_v4.json"
    snapshot = Snapshot.from_frame(shop())
    for valid, decision in json.loads(cases.read_text(encoding="utf-8")):
        if valid:
            advice = protocol.parse_decision(decision, snapshot, 7)
            assert advice.columns == tuple(op["b"] for op in decision["ops"])
        else:
            with pytest.raises(AdvisorError):
                protocol.parse_decision(decision, snapshot, 7)


def test_refuses_socket_with_group_access(monkeypatch):
    with bridge(monkeypatch):
        path = os.environ["M7A_ADVISOR_SOCKET"]
        os.chmod(path, 0o660)
        with pytest.raises(AdvisorError, match="0600"):
            controller.analyze(shop, PauseController())


@pytest.mark.parametrize(("code", "message"), [
    ("advisor_not_ready", "原对话的草稿"), ("advisor_stopped", "重新连接"),
    ("advisor_bad_json", "V4 校验"), ("advisor_not_json", "初始化消息"),
    ("advisor_upload_consent", "确认授权"), ("advisor_upload_failed", "上传失败"),
    ("advisor_stale_reset", "回复超时"),
])
def test_known_page_errors_keep_reason_without_reasking(monkeypatch, readonly, code, message):
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda _: encode(dict(ok=False, fallback=True, error=code)),
                lambda _: encode({"ok": True, "status": "cancelled"})) as messages:
        with pytest.raises(task.CurrencyWarsUnavailable, match=message):
            readonly.start(resume=True)
    assert [m["kind"] for m in messages] == ["advisor_health", "advise", "cancel"]
    assert not task.auto.mock_calls


def test_socket_disconnect_after_image_does_not_resend_prompt(monkeypatch):
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda req: encode(dict(ok=True, model="neon_medium", decision={"t": req["turn"], "image": True})),
                lambda _: None, lambda _: encode({"ok": True, "status": "cancelled"})) as messages:
        with pytest.raises(AdvisorError, match="提前关闭"):
            controller.analyze(shop, PauseController(), redacted_image=lambda: "private")
    assert [m["kind"] for m in messages] == ["advisor_health", "advise", "advise", "cancel"]
    assert messages[2]["image_b64"] == "private"
    assert messages[3]["req_id"] == messages[2]["req_id"]


def test_fallback_is_not_permission_to_play(monkeypatch, readonly):
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda _: encode(dict(ok=False, fallback=True, error="advisor_bad_decision")),
                lambda _: encode({"ok": True, "status": "cancelled"})):
        with pytest.raises(task.CurrencyWarsUnavailable, match="未获得有效建议"):
            readonly.start(resume=True)
    assert adapter.capture.call_count == 1
    assert not task.auto.mock_calls


def test_full_entry_shop_transaction_and_recover(monkeypatch, tmp_path, readonly):
    """真实入口、Socket、CDP 输入类和 SQLite，只替换浏览器与截图。"""
    from module import game
    from tasks.weekly.currency_advisor.ledger import inspect

    monkeypatch.setenv("M7A_ADVISOR_MODE", "execute")
    monkeypatch.setenv("M7A_ADVISOR_SCOPE", "test-edge")
    monkeypatch.setenv("M7A_ADVISOR_MATCH", "run-1")
    monkeypatch.setenv("M7A_ADVISOR_STATE", str(tmp_path / "state"))
    events = []

    def cdp(command, event):
        if command == "Page.getLayoutMetrics":
            return {"cssVisualViewport": dict(clientWidth=1920, clientHeight=1080, scale=1, offsetX=0, offsetY=0)}
        assert command == "Input.dispatchMouseEvent"
        events.append(event.copy())

    def capture():
        bought = any(event["type"] == "mousePressed" for event in events)
        image = SimpleNamespace(size=(1920, 1080), tobytes=lambda: b"after" if bought else b"before")
        offers = shop().offers[1:] if bought else shop().offers
        return shop(image=image, offers=offers, gold=6 if bought else 9, texts=lambda _: (),
                    bench_slots=lambda: (Slot("bench", 1, (12, 12), bought),),
                    shop_slot_empty=lambda col: all(c.column != col for c in offers))

    adapter.capture.side_effect = capture
    monkeypatch.setattr(game, "cloud_game", SimpleNamespace(driver=True, execute_cdp_cmd=cdp))
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda req: encode(dict(ok=True, model="neon_medium", decision=reply(req["turn"])))):
        assert readonly.start(resume=True)
    pressed = [e for e in events if e["type"] == "mousePressed"]
    assert len(pressed) == 1 and (pressed[0]["x"], pressed[0]["y"]) == (1000, 194)
    record, = inspect(tmp_path / "state", "test-edge")
    assert record.action == {"b": 3} and record.status == "verified"
    assert record.before["gold"] == 9 and record.after["gold"] == 6
    monkeypatch.setenv("M7A_ADVISOR_MODE", "recover")
    events.clear()
    adapter.capture.reset_mock()
    assert readonly.start(resume=True)
    adapter.capture.assert_not_called()
    assert not events


@pytest.mark.parametrize("mode", ["invalid", "recover", "execute"])
def test_missing_identity_never_dispatches(monkeypatch, readonly, mode):
    monkeypatch.setenv("M7A_ADVISOR_MODE", mode)
    monkeypatch.delenv("M7A_ADVISOR_MATCH", raising=False)
    with pytest.raises(task.CurrencyWarsUnavailable):
        readonly.start(resume=True)
    adapter.capture.assert_not_called()


def test_choice_uses_only_confirmed_groups_and_hides_book(monkeypatch, readonly):
    frame = shop(page=Page.CHOICE, choice="投资策略", investment_titles=lambda: ("甲", "乙", "丙"),
                 uncollected_investment_columns={1}, investment_groups=((0,), (1, 2)), squad_health=40)
    adapter.capture.side_effect = lambda: frame
    with bridge(monkeypatch, lambda _: encode(READY),
                lambda req: encode(dict(ok=True, model="neon_medium", decision=reply(req["turn"], ops=[{"pick": 2}])))) as messages:
        assert readonly.start(resume=True)
    assert messages[1]["scene"] == "choice_pick"
    assert messages[1]["state"]["allowed"] == ["pick"]
    assert "乙 + 丙" in messages[1]["prompt"] and "图鉴" not in messages[1]["prompt"]
    task.auto.assert_not_called()
