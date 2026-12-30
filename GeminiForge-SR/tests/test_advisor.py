"""Advisor-mode tests for the native host (plan §5 M1.4).

These run without a browser, without Gemini and without the game: the bridge is
driven through the same framed JSON the extension would send, and the socket is
exercised by a stub M7A client. What is under test is the guarantee that nothing
in the advisor path can hang M7A or leak a screenshot (plan §3.4/§6.2).
"""
import base64
import io
import json
import os
from pathlib import Path
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge as g
from PIL import Image


def jpeg(size=(1280, 720), color="white"):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def frame(obj):
    data = json.dumps(obj).encode()
    return struct.pack("=I", len(data)) + data


class AdvisorHost(unittest.TestCase):
    """Shared fixture: an Adviser wired to a captured send queue."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=g.RAM)
        self.sock = Path(self.tmp.name) / "advisor.sock"
        self.sent = []
        self.logged = []
        env = patch.dict(os.environ, {"M7A_ADVISOR_SOCKET": str(self.sock)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self.tmp.cleanup)
        sock_patch = patch.object(g, "ADVISOR_SOCKET", self.sock)
        sock_patch.start()
        self.addCleanup(sock_patch.stop)
        self.adv = g.Adviser(self.sent.append, lambda *a: self.logged.append(a))
        self.addCleanup(self.adv.stop)

    def ask(self, **over):
        """Call advise() in a thread so the test can answer it like a page."""
        req = {"kind": "advise", "req_id": "req00001", "scene": "shop_decision",
               "prompt": "question", "state": {"node": "1-2"},
               "image_b64": base64.b64encode(jpeg()).decode(), "timeout_sec": 5}
        req.update(over)
        out = {}
        thread = threading.Thread(target=lambda: out.update(self.adv.advise(req)))
        thread.start()
        return out, thread

    def wait_sent(self, count=1, timeout=5.0):
        end = time.monotonic() + timeout
        while len(self.sent) < count and time.monotonic() < end:
            time.sleep(0.01)
        return self.sent[-1] if self.sent else None

    # ------------------------------------------------------------------ arming
    def test_model_guard_requires_verified_neon_on_each_reply(self):
        self.adv.model_guard = "neon_medium"
        self.adv.start()
        self.assertEqual(self._health_with_page_reply(True, "ok")["model_guard"], "neon_medium")
        for n, model in enumerate((None, "helium", "neon_medium", "neon_medium_restored"), 1):
            out, thread = self.ask(req_id=f"test{n}", image_b64=None)
            msg = self.wait_sent(n+1)
            self.assertTrue(self.adv.resolve({"req_id": msg["req_id"], "decision": {"t": n}, "model": model}))
            thread.join(3)
            if n <= 2:
                self.assertEqual(out["error"], "advisor_model_changed")
                self.assertNotIn("decision", out)
            else:
                self.assertEqual(out["model"], model)

    def test_diagnostic_is_not_a_decision_and_requires_model_guard(self):
        self.adv.model_guard = "neon_medium"
        self.adv.start()
        for n, model in enumerate(("neon_medium", "helium"), 1):
            out, thread = self.ask(req_id=f"bad{n}", image_b64=None, session_epoch=3)
            msg = self.wait_sent(n)
            self.assertTrue(self.adv.resolve(dict(req_id=msg["req_id"], session_epoch=3,
                                                  error="advisor_format:craft_target:0", model=model)))
            thread.join(3)
            self.assertNotIn("decision", out)
            if n == 1:
                self.assertEqual(out["format_issue"], "craft_target:0")
            else:
                self.assertEqual(out["error"], "advisor_model_changed")

    def test_arm_opens_0600_socket_and_disarm_closes_it(self):
        self.adv.start()
        self.assertTrue(self.sock.exists())
        self.assertEqual(self.sock.stat().st_mode & 0o777, 0o600)
        self.adv.stop()
        self.assertFalse(self.sock.exists())

    def test_not_armed_reports_not_connected_and_touches_nothing(self):
        out, thread = self.ask()
        thread.join(5)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_not_connected")
        self.assertEqual(self.sent, [])

    def test_seat_must_be_armed_before_any_forwarding(self):
        # No socket at all is the state a silent browser leaves behind.
        self.assertFalse(self.sock.exists())
        self.assertFalse(self.adv.armed)

    # -------------------------------------------------------------- forwarding
    def test_request_is_forwarded_with_a_prepared_image(self):
        self.adv.start()
        out, thread = self.ask()
        msg = self.wait_sent()
        self.assertEqual(msg["kind"], "advise")
        self.assertEqual(msg["req_id"], "req00001")
        self.assertEqual(msg["prompt"], "question")
        # The screenshot must arrive re-encoded by prepare(): 1280x720, UID
        # corners blacked out. A raw pass-through would fail this.
        sent_image = g.base64.b64decode(msg["image"])
        self.assertNotEqual(sent_image, jpeg(), "image must be re-encoded, not passed through")
        with Image.open(io.BytesIO(sent_image)) as im:
            self.assertEqual(im.size, g.SIZE)
            self.assertLess(max(im.getpixel((30, 710))), 10)
        self.adv.resolve({"req_id": "req00001",
                          "decision": {"decision": "shop_decision", "buy_slots": [1]}})
        thread.join(5)
        self.assertTrue(out["ok"])
        self.assertEqual(out["decision"]["buy_slots"], [1])

    def test_unprepared_image_is_refused(self):
        self.adv.start()
        # A 1024x768 frame is the wrong aspect ratio: prepare() must reject it,
        # and nothing may be forwarded to the page.
        out, thread = self.ask(image_b64=base64.b64encode(jpeg((1024, 768))).decode())
        thread.join(5)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_image_rejected")
        self.assertEqual(self.sent, [])

    def test_non_image_payload_is_refused(self):
        self.adv.start()
        out, thread = self.ask(image_b64=base64.b64encode(b"not an image").decode())
        thread.join(5)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_image_rejected")

    def test_bad_prompt_is_refused(self):
        self.adv.start()
        for prompt in ("", "x" * 4001, None, 5):
            with self.subTest(prompt=type(prompt).__name__):
                out, thread = self.ask(prompt=prompt)
                thread.join(5)
                self.assertTrue(out["fallback"])
                self.assertEqual(out["error"], "advisor_bad_prompt")
        self.assertEqual(self.sent, [])

    def test_bad_req_id_is_refused(self):
        self.adv.start()
        for req_id in ("", "x" * 65, None, 7):
            with self.subTest(req_id=req_id):
                out, thread = self.ask(req_id=req_id)
                thread.join(5)
                self.assertTrue(out["fallback"])
                self.assertEqual(out["error"], "advisor_bad_request")

    # ------------------------------------------------------------------ timeout
    def test_timeout_returns_fallback_and_forgets_the_request(self):
        self.adv.start()
        started = time.monotonic()
        out, thread = self.ask(timeout_sec=1)
        thread.join(10)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_timeout")
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(self.adv.pending, {})
        # A late answer must be reported as stale, not delivered to a dead slot.
        self.assertFalse(self.adv.resolve({"req_id": "req00001",
                                           "decision": {"decision": "shop_decision"}}))

    def test_timeout_is_capped_by_the_hard_ceiling(self):
        self.assertEqual(g.ADVISOR_TIMEOUT, 45.0)
        self.assertEqual(g.ADVISOR_TIMEOUT_MAX, 180.0)
        # An over-large budget clamps down; junk/negative/NaN values fall back
        # to the default instead of being passed through to the wait loop.
        self.assertEqual(g.advisor_budget(99999), 180.0)
        self.assertEqual(g.advisor_budget(0), 1.0)
        self.assertEqual(g.advisor_budget(-5), 1.0)
        self.assertEqual(g.advisor_budget(None), 45.0)
        self.assertEqual(g.advisor_budget(True), 45.0)
        self.assertEqual(g.advisor_budget("30"), 45.0)
        self.assertEqual(g.advisor_budget(12.5), 12.5)

    def test_default_timeout_applies_when_the_field_is_missing(self):
        self.adv.start()
        seen = {}
        real = g.time.monotonic
        calls = {"n": 0}

        def tick():
            calls["n"] += 1
            seen["n"] = calls["n"]
            # Jump past any plausible deadline on the second read.
            return 0.0 if calls["n"] == 1 else 1e6

        req = {"kind": "advise", "req_id": "default1", "scene": "choice_pick",
               "prompt": "p", "image_b64": None}
        with patch.object(g.time, "monotonic", side_effect=tick):
            out = self.adv.advise(req)
        self.assertEqual(out["error"], "advisor_timeout")
        self.assertTrue(out["fallback"])

    def test_disarm_fails_pending_requests(self):
        self.adv.start()
        out, thread = self.ask(timeout_sec=30)
        self.wait_sent()
        self.adv.stop("advisor_stopped")
        thread.join(5)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_stopped")

    # ------------------------------------------------------------------ replies
    def test_page_prose_reply_becomes_a_fallback(self):
        self.adv.start()
        out, thread = self.ask()
        self.wait_sent()
        self.adv.resolve({"req_id": "req00001", "error": "advisor_not_json"})
        thread.join(5)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_not_json")

    def test_empty_decision_becomes_a_fallback(self):
        self.adv.start()
        out, thread = self.ask()
        self.wait_sent()
        self.adv.resolve({"req_id": "req00001", "decision": {}})
        thread.join(5)
        self.assertTrue(out["fallback"])

    def test_json_string_decision_is_parsed(self):
        self.adv.start()
        out, thread = self.ask()
        self.wait_sent()
        self.adv.resolve({"req_id": "req00001",
                          "decision": json.dumps({"decision": "choice_pick", "index": 2})})
        thread.join(5)
        self.assertTrue(out["ok"])
        self.assertEqual(out["decision"]["index"], 2)

    def test_unknown_req_id_is_ignored(self):
        self.adv.start()
        self.assertFalse(self.adv.resolve({"req_id": "nobody", "decision": {"a": 1}}))

    def test_pending_limit_refuses_instead_of_queueing(self):
        self.adv.start()
        # Fill the queue directly: this is about the admission policy, not about
        # how fast threads start, so waiting on send() would be racy.
        with self.adv.state:
            for index in range(g.Adviser.MAX_PENDING):
                self.adv.pending[f"hold{index:05d}"] = {"reply": None}
        out, thread = self.ask(req_id="overflow01", timeout_sec=20)
        thread.join(5)
        self.assertTrue(out["fallback"])
        self.assertEqual(out["error"], "advisor_busy")
        # The refused request must not have reached the page.
        self.assertEqual([m for m in self.sent if m["req_id"] == "overflow01"], [])

    def test_pending_slot_is_released_after_a_reply(self):
        self.adv.start()
        with self.adv.state:
            for index in range(g.Adviser.MAX_PENDING):
                self.adv.pending[f"hold{index:05d}"] = {"reply": None}
        self.assertEqual(self.adv.advise({"kind": "advise", "req_id": "full0001",
                                          "scene": "choice_pick", "prompt": "p",
                                          "image_b64": None})["error"], "advisor_busy")
        with self.adv.state:
            self.adv.pending.clear()
        out, thread = self.ask(req_id="afterfree", timeout_sec=5)
        self.assertIsNotNone(self.wait_sent(), "capacity must be usable again")
        self.adv.resolve({"req_id": "afterfree", "decision": {"decision": "choice_pick",
                                                              "index": 1}})
        thread.join(5)
        self.assertTrue(out["ok"])

    def test_two_socket_clients_both_get_their_own_answer(self):
        """The accept loop serves inline, so a second client must queue, not corrupt."""
        self.adv.start()
        results = {}

        def ask(rid, index):
            results[rid] = self._client_call(
                {"kind": "advise", "req_id": rid, "scene": "choice_pick",
                 "prompt": "pick", "image_b64": None, "timeout_sec": 10}, index)

        threads = [threading.Thread(target=ask, args=(rid, idx), daemon=True)
                   for rid, idx in (("first001", 1), ("second02", 2))]
        for t in threads:
            t.start()
        # Answer each pushed frame as it arrives, in arrival order.
        for _ in range(2):
            end = time.monotonic() + 10
            while time.monotonic() < end:
                with self.adv.lock:
                    waiting = list(self.adv.pending)
                if waiting:
                    break
                time.sleep(0.01)
            self.assertTrue(waiting, "no request reached the page")
            rid = waiting[0]
            self.adv.resolve({"req_id": rid,
                              "decision": {"decision": "choice_pick",
                                           "index": 1 if rid == "first001" else 2}})
        for t in threads:
            t.join(12)
        self.assertEqual(set(results), {"first001", "second02"})
        # Each caller must get the answer for *its* request, never the other's.
        self.assertEqual(results["first001"]["decision"]["index"], 1)
        self.assertEqual(results["second02"]["decision"]["index"], 2)

    # -------------------------------------------------------------------- socket
    def test_duplicate_id_cannot_replace_an_inflight_request(self):
        self.adv.start()
        out, thread = self.ask(image_b64=None, session_epoch=7)
        self.wait_sent()
        req = {"kind": "advise", "req_id": "req00001", "scene": "shop_decision",
               "prompt": "duplicate", "session_epoch": 8, "timeout_sec": 1}
        self.assertEqual(self._client_call(req)["error"], "advisor_busy")
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.adv.resolve({"req_id": "req00001", "session_epoch": 7,
                                          "decision": {"t": 1}}))
        thread.join(2)
        self.assertTrue(out["ok"])

    def test_disconnect_releases_pending_request_without_waiting_for_timeout(self):
        self.adv.start()
        req = {"kind": "advise", "req_id": "aborted", "scene": "prep_plan",
               "prompt": "prep", "session_epoch": 7, "timeout_sec": 3}
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.connect(str(self.sock))
            conn.sendall(frame(req))
            self.assertEqual(self.wait_sent()["kind"], "advise")
            health = self._client_call({"kind": "advisor_health"})
        cancel = self.wait_sent(2, timeout=1)
        self.assertEqual(cancel, {"kind": "cancel", "req_id": "aborted", "session_epoch": 7})
        self.assertTrue(health["pending"])
        self.assertFalse(health["ready"])
        self.assertFalse(any(m.get("kind") == "health_probe" for m in self.sent))
        self.assertFalse(self.adv.resolve({"req_id": "aborted", "decision": {"t": 1}}))
        self.assertTrue(self._health_with_page_reply(True, "ok")["ready"])
        result = {}
        client = threading.Thread(target=lambda: result.update(
            self._client_call(dict(req, req_id="next", turn=2))))
        client.start()
        end = time.monotonic() + 3
        while not any(m.get("req_id") == "next" for m in self.sent) and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(any(m.get("req_id") == "next" for m in self.sent))
        decision = {"t": 2, "ms": 0, "rg": 0, "ops": [{"fight": True}]}
        self.assertTrue(self.adv.resolve({"req_id": "next", "session_epoch": 7, "decision": decision}))
        client.join(4)
        self.assertEqual(result, {"ok": True, "decision": decision})

    def _health_with_page_reply(self, page_ready, reason):
        def reply_once():
            end = time.monotonic() + 3
            while time.monotonic() < end:
                for m in reversed(self.sent):
                    if m.get("kind") == "health_probe":
                        if self.adv.resolve_health(m["probe_id"], page_ready, reason):
                            return
                        break
                time.sleep(0.01)
        t = threading.Thread(target=reply_once)
        t.start()
        try:
            return self._client_call({"kind": "advisor_health"})
        finally:
            t.join(3)

    def test_advisor_health_checks_page_editor_and_probe_timeout(self):
        self.adv.model_guard = "neon_medium"
        self.adv.start()
        busy = self._health_with_page_reply(False, "draft_setup")
        self.assertTrue(busy["ok"])
        self.assertFalse(busy["ready"])
        self.assertFalse(busy["pending"])
        self.assertEqual(busy["reason"], "draft_setup")
        self.assertEqual(busy["model_guard"], "neon_medium")

        ready = self._health_with_page_reply(True, "ok")
        self.assertTrue(ready["ready"])
        self.assertEqual(ready["reason"], "ok")

        with patch.object(self.adv, "probe_health", return_value=None):
            unknown = self._client_call({"kind": "advisor_health"})
        self.assertFalse(unknown["ready"])
        self.assertEqual(unknown["reason"], "page_status_unknown")

    def test_page_health_tool_validates_and_resolves_only_active_probe(self):
        self.adv.start()
        out = {}
        t = threading.Thread(target=lambda: out.update(self.adv.probe_health(timeout=2.0)))
        t.start()
        sent = self.wait_sent(1)
        self.assertEqual(sent["kind"], "health_probe")
        with self.assertRaises(Exception):
            g.Session(self.adv).handle({"seq": 1, "tool": "page_health",
                                        "args": {"probe_id": sent["probe_id"], "page_ready": True, "reason": "bogus"}})
        from bridge import Session
        sess = Session(self.adv)
        stale = sess.handle({"seq": 1, "tool": "page_health",
                             "args": {"probe_id": sent["probe_id"] + "x", "page_ready": True, "reason": "ok"}})
        self.assertEqual(stale["status"], "stale")
        ok = self.adv.resolve_health(sent["probe_id"], False, "draft")
        self.assertTrue(ok)
        t.join(2)
        self.assertEqual(out, {"page_ready": False, "reason": "draft"})

    def test_socket_round_trip_over_the_real_transport(self):
        self.adv.start()
        req = {"kind": "advise", "req_id": "sock0001", "scene": "choice_pick",
               "prompt": "pick one", "image_b64": None, "timeout_sec": 5}
        result = {}
        client = threading.Thread(target=lambda: result.update(
            self._client_call(req)))
        client.start()
        self.wait_sent()
        self.adv.resolve({"req_id": "sock0001",
                          "decision": {"decision": "choice_pick", "index": 3}})
        client.join(10)
        self.assertTrue(result["ok"])
        self.assertEqual(result["decision"]["index"], 3)

    def _client_call(self, req, _index=None):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(10)
            conn.connect(str(self.sock))
            conn.sendall(frame(req))
            header = conn.recv(4)
            size, = struct.unpack("=I", header)
            return json.loads(conn.recv(size).decode())

    def test_socket_rejects_non_advise_frames(self):
        self.adv.start()
        reply = self._client_call({"kind": "run", "cmd": "rm -rf /"})
        self.assertTrue(reply["fallback"])
        self.assertEqual(reply["error"], "advisor_protocol")
        self.assertEqual(self.sent, [])


class AdvisorSession(unittest.TestCase):
    """The three advisor tools as the extension drives them over stdin/stdout."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=g.RAM)
        self.sock = Path(self.tmp.name) / "advisor.sock"
        patches = [patch.dict(os.environ, {"M7A_ADVISOR_SOCKET": str(self.sock)}),
                   patch.object(g, "ADVISOR_SOCKET", self.sock)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        sent = []
        self.adv = g.Adviser(sent.append, lambda *a: None)
        self.addCleanup(self.adv.stop)
        self.session = g.Session(self.adv)
        self.n = 0
        self.sent = sent

    def call(self, tool, **a):
        self.n += 1
        return self.session.dispatch(dict(seq=self.n, tool=tool, args=a))

    def test_arm_creates_the_socket_and_disarm_removes_it(self):
        self.assertFalse(self.sock.exists())
        self.assertEqual(self.call("advise_arm")["status"], "armed")
        self.assertTrue(self.sock.exists())
        self.assertEqual(self.sock.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.call("advise_stop")["status"], "disarmed")
        self.assertFalse(self.sock.exists())

    def test_arm_clears_any_pull_mode_frame_code(self):
        self.session.token, self.session.previous = "abcdef", {"node": "1-2"}
        self.call("advise_arm")
        # An advisor session must never inherit a usable screenshot token.
        self.assertIsNone(self.session.token)

    def test_arm_needs_no_game_and_takes_no_lease(self):
        with patch.object(g.cd, "_operation", side_effect=AssertionError), \
                patch.object(g, "GameDriver", side_effect=AssertionError):
            self.assertEqual(self.call("advise_arm")["status"], "armed")
            self.assertEqual(self.call("advise_stop")["status"], "disarmed")

    def test_advise_args_are_validated(self):
        self.call("advise_arm")
        for bad in ({"req_id": ""}, {"req_id": 5}, {"decision": {"a": 1}},
                    {"req_id": "x", "extra": 1}):
            with self.subTest(bad=bad):
                self.assertFalse(self.call("advise_result", **bad)["ok"])
        self.assertTrue(self.call("advise_result", req_id="x")["ok"])

    def test_stale_result_is_ok_not_fatal(self):
        self.call("advise_arm")
        out = self.call("advise_result", req_id="neverasked",
                        decision={"decision": "choice_pick", "index": 1})
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"], "stale")

    def test_without_an_adviser_the_tools_refuse_cleanly(self):
        plain = g.Session()
        plain.seq = 1
        out = plain.dispatch(dict(seq=2, tool="advise_arm", args={}))
        self.assertFalse(out["ok"])
        self.assertTrue(out["fallback"])
        self.assertEqual(out["status"], "advisor")

    def test_release_closes_the_socket(self):
        self.call("advise_arm")
        self.assertTrue(self.sock.exists())
        with patch.object(g.cd, "_read_lease", return_value=None), \
                patch.object(g.cd, "_batch_guard"):
            self.session.release()
        self.assertFalse(self.sock.exists())


class FrameRecorder(io.RawIOBase):
    """Thread-safe append-only sink that also lets a test read whole frames.

    `io.BytesIO` keeps a single shared cursor, so a writer thread and a reader
    thread silently steal each other's position. This records what `serve()`
    writes and hands out parsed frames by index instead.
    """

    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.buf = bytearray()

    def writable(self):
        return True

    def write(self, data):
        with self.lock:
            self.buf.extend(data)
            return len(data)

    def flush(self):
        return None

    def frames(self):
        """Parse every complete frame recorded so far."""
        out, pos = [], 0
        with self.lock:
            raw = bytes(self.buf)
        while len(raw) - pos >= 4:
            size, = struct.unpack("=I", raw[pos:pos + 4])
            if len(raw) - pos - 4 < size:
                break
            out.append(json.loads(raw[pos + 4:pos + 4 + size].decode()))
            pos += 4 + size
        return out

    def next_frame(self, index, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            frames = self.frames()
            if len(frames) > index:
                return frames[index]
            time.sleep(0.02)
        return None


class ServeIntegration(unittest.TestCase):
    """Full stdin/stdout loop: arm over the pipe, then one real socket request.

    This is the only test that exercises `serve()` itself, so it is what proves
    the advisor thread and the main loop can write to the same stdout without
    interleaving two frames.
    """

    def test_advise_frame_reaches_stdout_and_result_returns_over_the_socket(self):
        with tempfile.TemporaryDirectory(dir=g.RAM) as tmp:
            sock = Path(tmp) / "advisor.sock"
            with patch.object(g, "ADVISOR_SOCKET", sock), \
                    patch.dict(os.environ, {"M7A_ADVISOR_SOCKET": str(sock)}), \
                    patch.object(g.Session, "release"), \
                    patch.object(g, "_log_call"):
                read_fd, write_fd = os.pipe()
                stdin = os.fdopen(read_fd, "rb")
                stdout = FrameRecorder()
                thread = threading.Thread(target=g.serve, args=(stdin, stdout), daemon=True)
                thread.start()

                def push(msg):
                    os.write(write_fd, frame(msg))

                try:
                    push(dict(seq=1, tool="advise_arm", args={}))
                    self.assertIsNotNone(stdout.next_frame(0), "arm reply missing")
                    self.assertEqual(stdout.frames()[0]["status"], "armed")
                    end = time.monotonic() + 5
                    while not sock.exists() and time.monotonic() < end:
                        time.sleep(0.01)
                    self.assertTrue(sock.exists(), "arm must create the socket")

                    # M7A asks a question over the socket.
                    result = {}

                    def client():
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
                            conn.settimeout(10)
                            conn.connect(str(sock))
                            conn.sendall(frame({"kind": "advise", "req_id": "integ001",
                                                "scene": "choice_pick", "prompt": "pick",
                                                "image_b64": None, "timeout_sec": 8}))
                            header = conn.recv(4)
                            size, = struct.unpack("=I", header)
                            result.update(json.loads(conn.recv(size).decode()))

                    asker = threading.Thread(target=client, daemon=True)
                    asker.start()

                    # The pushed advise frame must reach the extension's pipe.
                    pushed = stdout.next_frame(1, timeout=6)
                    self.assertIsNotNone(pushed, "advise frame never reached the extension")
                    self.assertEqual(pushed["kind"], "advise")
                    self.assertEqual(pushed["req_id"], "integ001")

                    # The extension answers; the socket caller receives it.
                    push(dict(seq=2, tool="advise_result", args={
                        "req_id": "integ001",
                        "decision": {"decision": "choice_pick", "index": 2}}))
                    asker.join(8)
                    self.assertTrue(result.get("ok"), result)
                    self.assertEqual(result["decision"]["index"], 2)
                finally:
                    os.close(write_fd)
                    thread.join(5)
                    stdin.close()


if __name__ == "__main__":
    unittest.main()
