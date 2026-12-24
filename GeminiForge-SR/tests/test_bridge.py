import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bridge as g
from PIL import Image


class Protocol(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=g.RAM)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        home_patch = patch.object(g, "HOME", self.home)
        sock_patch = patch.object(g, "ADVISOR_SOCKET", self.home / "advisor.sock")
        home_patch.start()
        sock_patch.start()
        self.addCleanup(home_patch.stop)
        self.addCleanup(sock_patch.stop)
        self.s=g.Session()
        self.n=0

    def call(self, tool, **a):
        self.n+=1
        return self.s.dispatch(dict(seq=self.n,tool=tool,args=a))

    def test_reject_non_game(self):
        for name in ("run","open","screenshot","read_file","write_file","sr_restart","sr_sell","sr_js"):
            self.assertFalse(self.call(name)["ok"])
        for name,a in (("sr_guide",{"name":"../../etc/passwd"}),("sr_observe",{"path":"x"}),
                       ("sr_click",{"x":1280,"y":10}),("sr_click",{"x":False,"y":30}),
                       ("sr_move",{"x":12,"y":-1}),("sr_key",{"key":"command"}),
                       ("sr_drag",{"x":1,"y":2,"to_x":8,"to_y":9,"hold":float("nan")}),
                       ("sr_wait",{"seconds":21}),("sr_lookup",{"kind":"sync","query":"t"})):
            with self.assertRaises(g.Refused):g.validate(name,a)

    def test_docs_and_sequence(self):
        for name in g.DOCS:
            self.assertTrue(self.call("sr_guide",name=name)["data"])
        self.assertFalse(self.s.dispatch(dict(seq=self.n,tool="sr_observe",args={}))["ok"])

    def test_native_framing(self):
        a=json.dumps(dict(seq=1,tool="sr_lookup",args=dict(kind="role",query="刃"))).encode()
        out=io.BytesIO()
        with patch.object(g.Session,"release") as release:
            g.serve(io.BytesIO(struct.pack("=I",len(a))+a),out)
            release.assert_called_once()
        raw=out.getvalue()
        self.assertEqual(struct.unpack("=I",raw[:4])[0],len(raw)-4)
        self.assertEqual(json.loads(raw[4:])["data"][0]["name"],"刃")

    def test_frame_mask(self):
        b=io.BytesIO()
        Image.new("RGB",(1920,1080),"white").save(b,format="PNG")
        im=Image.open(io.BytesIO(g.prepare(b.getvalue())))
        self.assertEqual(im.size,(1280,720))
        self.assertLess(max(im.getpixel((30,710))),10)
        self.assertGreater(min(im.getpixel((640,360))),240)

    def test_action_requires_evidence(self):
        state=dict(phase="prep_shop_open",shop_known=True,shop_open=True,node="1-2",gold=20,
                   cards=[{"name":"云璃"}]*5)
        arg=dict(action="buy",slot=2,name="云璃")
        self.assertEqual(g.action_point(arg,state),g.cw_play.slot_coord("s2",shop_open=True))
        with self.assertRaises(g.Refused):g.action_point(dict(arg,name="刃"),state)
        with self.assertRaises(g.Refused):g.action_point(arg,dict(state,gold=None))

    def test_inactive_video(self):
        dev=Mock()
        for result in [None,False,[1024,768,20]]:
            dev.call.return_value={"result":{"result":{"value":result}}}
            with self.assertRaises(g.Refused):g.stream(dev)

    def test_leases_and_no_replay(self):
        with tempfile.TemporaryDirectory(dir=g.RAM) as temp, patch.multiple(g.cd,
                LOCK_PATH=Path(temp)/"lock",GUARD_PATH=Path(temp)/"guard"), \
                patch.object(g,"GameDriver"),patch.object(g,"stream",return_value=4), \
                patch.object(g,"prepare",return_value=b"jpg"), \
                patch.object(g,"inspect_frame",return_value={}),patch.object(g,"send_input") as send:
            frame=self.call("sr_observe")["frame"]
            self.assertEqual(g.cd._read_lease()[0],self.s.owner)
            other=g.Session()
            self.assertFalse(other.dispatch(dict(seq=1,tool="sr_observe",args={}))["ok"])
            other.release()
            self.assertEqual(g.cd._read_lease()[0],self.s.owner)
            send.side_effect=TimeoutError
            click=dict(frame=frame,x=4,y=5)
            self.assertEqual(self.call("sr_click",**click)["status"],"unknown")
            self.assertEqual(self.call("sr_click",**click)["status"],"refused")
            send.assert_called_once()
            frame=self.call("sr_observe")["frame"]
            self.s.stamp-=61
            self.assertFalse(self.call("sr_key",key="f",frame=frame)["ok"])
            self.s.release()
            self.assertIsNone(g.cd._read_lease())

    def test_synthetic_no_access(self):
        with patch.object(g, "GameDriver", side_effect=AssertionError), \
                patch.object(g, "guide", side_effect=AssertionError), \
                patch.object(g.cd, "_operation", side_effect=AssertionError):
            result = self.call("sr_test")
            self.assertEqual(result["status"], "synthetic")
            image = Image.open(io.BytesIO(g.base64.b64decode(result["image"])))
            self.assertEqual(image.size, g.SIZE)
            self.assertEqual(set(result), {"status", "ok", "image"})
            self.assertFalse(self.call("sr_test", path="unexpected")["ok"])

    def test_bridge_log_safe_metadata(self):
        with tempfile.TemporaryDirectory(dir=g.RAM) as temp, patch.object(g, "HOME", Path(temp)):
            g._log_call("gfsr-test", 2, "sr_observe", 42, {
                "ok": True,
                "status": "observed",
                "frame": "abc123",
                "image": "SECRET_BASE64_PAYLOAD",
                "data": "SECRET_GUIDE_TEXT",
            })
            log_file = Path(temp) / "bridge.log"
            self.assertTrue(log_file.is_file())
            raw = log_file.read_text(encoding="utf-8")
            self.assertNotIn("SECRET_BASE64_PAYLOAD", raw)
            self.assertNotIn("SECRET_GUIDE_TEXT", raw)
            self.assertNotIn("abc123", raw)
            row = json.loads(raw.strip())
            self.assertEqual(row["tool"], "sr_observe")
            self.assertEqual(row["seq"], 2)
            self.assertEqual(row["ms"], 42)
            self.assertTrue(row["ok"])
            self.assertTrue(row["has_frame"])
            self.assertTrue(row["has_image"])

    def test_unarmed_session_release_keeps_foreign_advisor_socket(self):
        g.ADVISOR_SOCKET.write_text("live-foreign-socket", encoding="utf-8")
        other = g.Session()
        res = other.dispatch(dict(seq=1, tool="sr_lookup", args=dict(kind="role", query="刃")))
        self.assertTrue(res["ok"])
        other.release()
        self.assertTrue(g.ADVISOR_SOCKET.exists(),
                        "unarmed session release must never unlink another bridge's advisor.sock")

    def test_advisor_stop_only_unlinks_own_socket(self):
        adv = g.Adviser(lambda msg: None, lambda *a, **k: None)
        adv.start()
        self.assertTrue(g.ADVISOR_SOCKET.exists())
        # Replace the socket file with a new inode (simulating a newer bridge).
        g.ADVISOR_SOCKET.unlink()
        g.ADVISOR_SOCKET.write_text("newer-bridge-socket", encoding="utf-8")
        adv.stop()
        self.assertTrue(g.ADVISOR_SOCKET.exists(),
                        "older Advisor.stop() must not unlink a newer bridge's socket")
        # Own socket IS unlinked on stop().
        adv.start()
        self.assertTrue(g.ADVISOR_SOCKET.exists())
        adv.stop()
        self.assertFalse(g.ADVISOR_SOCKET.exists())

    def test_cancel_forwards_only_matching_request_with_original_epoch(self):
        sent = []
        adv = g.Adviser(sent.append, lambda *a: None)
        adv.armed = True
        adv.pending["r"] = {"reply": None, "session_epoch": 9}
        self.assertFalse(adv.cancel("r", 8))
        self.assertFalse(adv.cancel("other", 9))
        self.assertEqual(sent, [])
        self.assertTrue(adv.cancel("r"))
        self.assertFalse(adv.cancel("r", 9))
        self.assertEqual(sent, [{"kind": "cancel", "req_id": "r", "session_epoch": 9}])

    def test_same_connection_cancel_must_match_request_and_epoch(self):
        sent = []
        adv = g.Adviser(sent.append, lambda *a: None)
        adv.armed = True
        frames = [
            {"kind": "cancel", "req_id": "other", "session_epoch": 1},
            {"kind": "cancel", "req_id": "current", "session_epoch": True},
            {"kind": "cancel", "req_id": "current", "session_epoch": 1},
        ]
        with patch.object(g.select, "select", return_value=([1], [], [])), \
                patch.object(adv, "_read_frame", side_effect=frames) as read:
            result = adv.advise({"req_id": "current", "scene": "prep_plan", "prompt": "test",
                                 "session_epoch": 1, "timeout_sec": 1}, conn=Mock())
        self.assertEqual(read.call_count, 3)
        self.assertEqual(result["error"], "advisor_cancelled")
        self.assertEqual(sent[-1], frames[-1])

    def test_v4_advise_ignores_legacy_rotation_and_preserves_turn(self):
        sent = []
        adv = g.Adviser(sent.append, lambda *a: None)
        adv.start()
        self.addCleanup(adv.stop)
        out = {}
        import threading
        t = threading.Thread(
            target=lambda: out.update(
                adv.advise({
                    "kind": "advise",
                    "req_id": "v4req001",
                    "scene": "prep_plan",
                    "prompt": "[P4] n=2-1",
                    "protocol": "v4",
                    "rotate_session": True,
                    "turn": 3,
                    "timeout_sec": 5,
                })
            )
        )
        t.start()
        deadline = g.time.monotonic() + 3
        while g.time.monotonic() < deadline and not sent:
            g.time.sleep(0.01)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["protocol"], "v4")
        self.assertNotIn("rotate_session", sent[0])
        self.assertEqual(sent[0]["turn"], 3)
        adv.resolve({"req_id": "v4req001", "decision": {"v": 4, "t": 3, "ops": ["go"], "r": "开战"}})
        t.join(5)
        self.assertTrue(out["ok"])
        self.assertEqual(out["decision"]["v"], 4)

