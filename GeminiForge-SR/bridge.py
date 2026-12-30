"""GeminiForge SR native host. No command interpreter, file API or HTTP listener."""
import base64
from contextlib import suppress
import io
import json
import os
from pathlib import Path
import re
import secrets
import select
import socket
import struct
import sys
import tempfile
import threading
import time

from PIL import Image, ImageDraw
from install import HOME, ROOT, ORIGIN

GAME = ROOT.parent
sys.path.insert(1, str(GAME))
import cloud_drive as cd
import cw_lookup
import cw_play
import dc_input

RAM = Path("/Users/tycushu/ramdisk")
SIZE = (1280, 720)
# Advisor transport (plan §3.1/§3.4). Unix socket only: no TCP, no HTTP.
ADVISOR_SOCKET = HOME / "advisor.sock"
ADVISOR_TIMEOUT = 45.0
ADVISOR_TIMEOUT_MAX = 120.0
ADVISOR_MAX_FRAME = 2 * 1024 * 1024
ADVISOR_TOOLS = {"advise_arm", "advise_stop", "advise_result", "page_health"}
HEALTH_REASONS = ("ok", "draft_setup", "draft", "attachments", "generating", "no_editor", "page_changed")
DOCS = {"rules": "AGENTS.md", "workflow": "agent_workflow.md", "goals": "play_journal.md",
        "currency": "AGENT_PLAYBOOK.md", "strategy": "strategy_memory.md", "universe": "差分宇宙_速查.md"}
LOOKUPS = {"role": cw_lookup.lookup_role, "recipe": cw_lookup.lookup_recipe,
           "trait": cw_lookup.lookup_trait, "rules": cw_lookup.read_rules}
FIELDS = {"sr_test": (), "sr_observe": (), "sr_lookup": ("kind","query"), "sr_guide": ("name",),
          "sr_wait": ("seconds",), "sr_battle": ("seconds",), "sr_action": ("action",), "sr_click": ("x","y"), "sr_move": ("x","y"),
          "sr_drag": ("x","y","to_x","to_y"), "sr_key": ("key",)}
INPUTS = {"sr_action","sr_click","sr_move","sr_drag","sr_key"}


class Refused(Exception):
    pass


def require(ok, msg="参数不符合工具定义"):
    if not ok:
        raise Refused(msg)


def validate(tool, a):
    require(type(tool) is str and tool in FIELDS and type(a) is dict)
    fields = set(FIELDS[tool])
    optional = {"hold"} if tool in {"sr_click","sr_key","sr_drag"} else set()
    if tool=="sr_action":
        require(a.get("action") in ("buy","roll","xp","shop_open","shop_close"))
        if a["action"]=="buy":
            fields = {"action","slot","name"}
            require(type(a.get("slot")) is int and 1<=a["slot"]<=5)
            require(type(a.get("name")) is str and 0<len(a["name"])<=32)
    require(fields <= a.keys() <= fields | optional)
    for k in fields & {"x","y","to_x","to_y"}:
        require(type(a[k]) is int and 0 <= a[k] < (1280 if k.endswith("x") else 720))
    if "hold" in a:
        require(type(a["hold"]) in (float,int) and 0.05 <= a["hold"] <= 3)
    if tool == "sr_key":
        require(type(a["key"]) is str)
        keys = a["key"].lower().split("+")
        require(len(keys) <= 2 and all(k in dc_input.VK for k in keys))
        require(len(keys) == 1 or (set(keys) <= set("wasd") and len(set(keys)) == 2))
    if tool in ("sr_wait","sr_battle"):
        require(type(a["seconds"]) is int and 1 <= a["seconds"] <= 20)
    if tool == "sr_guide":
        require(type(a["name"]) is str and a["name"] in DOCS)
    if tool == "sr_lookup":
        require(type(a["kind"]) is str and a["kind"] in LOOKUPS)
        require(type(a["query"]) is str and 1 <= len(a["query"].strip()) <= 48 and a["query"].isprintable())


def guide(name):
    p = GAME / DOCS[name]
    require(p.resolve() == p and p.is_file() and p.stat().st_size <= 24000, "文档不可用")
    return p.read_text(encoding="utf8")


def prepare(raw):
    """Strip metadata, mask the usual UID corners and never read model-supplied paths."""
    with Image.open(io.BytesIO(raw)) as im:
        require(abs(im.height - im.width*9/16) <= 2, "画面比例异常，请本地检查")
        frame = im.convert("RGB").resize(SIZE, Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(frame)
    for box in ((0,694,230,719), (1060,699,1279,719)):
        draw.rectangle(box, fill="black")
    for quality in (84, 65, 45):
        buf = io.BytesIO()
        frame.save(buf, "JPEG", quality=quality)
        data = buf.getvalue()
        if len(data) < 650000:
            return data
    raise Refused("图像过大")


def inspect_frame(data):
    with tempfile.TemporaryDirectory(dir=RAM, prefix="gfsr-") as folder:
        p = Path(folder)/"frame.jpg"
        p.write_bytes(data)
        state = cw_play.observe_frame(None, image_path=p)
    return {k: state.get(k) for k in ("phase","node","gold","hp","team","level","xp","shop_open",
            "shop_known","free_rolls","bonds","memories")} | {
            "cards": [{k:c.get(k) for k in ("slot","name","cost","trial")} for c in state["shop_cards"]]}


class GameDriver(cd.Drv):
    # Do not replay an uncertain Input.dispatchMouseEvent over the DOM fallback.
    def _mouse(self, event, x, y, *, button="none", buttons=0, count=0, **extra):
        self.call("Input.dispatchMouseEvent", dict(type=event, x=x, y=y, button=button,
                  buttons=buttons, clickCount=count, **extra), wait=cd.INPUT_TIMEOUT)


def stream(dev):
    res = dev.call("Runtime.evaluate", {"expression": """
    (()=>{const v=document.querySelector('video');
    return location.origin==='https://sr.mihoyo.com' && location.pathname.startsWith('/cloud')
        && v && v.readyState>=2 && v.videoWidth>0 && !v.paused
        && !document.querySelector('input[type=password],input[type=tel]')
        && !/验证码登录|扫码登录|连接中断|进入游戏/.test(document.body.innerText)
        && [innerWidth, innerHeight, performance.timeOrigin];})()
    ""","returnByValue":True})["result"]["result"].get("value")
    require(isinstance(res,list) and len(res)==3 and res[:2]==list(SIZE),
            "请在专用 Edge 手动进入 1280×720 云游戏；门户、登录和断线页不回传")
    return res[2]


def send_input(dev, tool, a):
    if tool == "sr_key":
        dc_input.key(dev, a["key"], a.get("hold", .1))
    elif tool == "sr_click":
        dev.click(a["x"], a["y"], hold=a.get("hold", .12))
    elif tool == "sr_move":
        dev.move(a["x"], a["y"])
    elif tool == "sr_drag":
        dev.drag(a["x"], a["y"], a["to_x"], a["to_y"], hold=a.get("hold", 1.35))
    else:
        raise Refused("未授权动作")


def action_point(a, state):
    require(state.get("phase") in ("prep","prep_shop_open") and state.get("shop_known")
            and state.get("node"), "未核实备战状态")
    action = a["action"]
    opened = state.get("shop_open")
    if action=="shop_open":
        require(opened is False, "商店状态不匹配")
        return cw_play.SHOP_OPEN
    if action=="shop_close":
        require(opened is True, "商店状态不匹配")
        return cw_play.SHOP_CLOSE
    if action=="xp":
        require(state.get("level") is not None and state.get("gold") is not None, "等级或余额未知")
        return cw_play.XP_BTN
    require(opened and state.get("gold") is not None, "商店未展开或余额未知")
    if action=="roll":
        return cw_play.ROLL_BTN
    cards = state.get("cards", [])
    require(action=="buy" and len(cards)==5 and cards[a["slot"]-1]["name"]==a["name"],
            "商店槽位、名称或识别结果不一致")
    return cw_play.slot_coord("s"+str(a["slot"]),shop_open=True)


class Adviser:
    """Broker between M7A (`advisor.sock`) and one explicitly armed Gemini tab.

    Design constraints from the plan:
      * §3.1  Unix domain socket only, 0600, never a TCP/HTTP listener.
      * §3.4  one hard deadline per request; anything else returns a fallback so
              M7A's own rules continue and a run cannot stall.
      * §7.2  the socket is only opened while an `advisor` session is armed, so
              a silent browser means no local endpoint at all.

    The native-messaging pipe is shared with the pull-mode flow, so every write
    goes through `self.send`, which serialises on a lock: two threads writing
    half-frames into the host's stdout would corrupt the protocol.
    """

    MAX_PENDING = 4

    def __init__(self, send, log):
        self.send = send
        self.log = log
        self.lock = threading.Lock()
        self.armed = False
        self.model_guard = None
        self.server = None
        self.thread = None
        self.pending: dict[str, dict] = {}
        self.state = threading.Condition(self.lock)
        self.rounds = 0
        self.health_probe: dict | None = None
        self._socket_path: Path | None = None
        self._socket_inode: int | None = None

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        """Open the socket. Called only when mode `advisor` is armed."""
        if self.armed:
            return
        path = ADVISOR_SOCKET
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        with suppress(FileNotFoundError):
            path.unlink()
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)  # 0600 on the socket itself, plan §3.1
        try:
            server.bind(str(path))
        finally:
            os.umask(old)
        os.chmod(path, 0o600)
        server.listen(4)
        server.settimeout(0.4)
        self.server, self.armed = server, True
        self._socket_path = path
        self._socket_inode = None
        with suppress(OSError):
            self._socket_inode = path.stat().st_ino
        with self.lock:
            self.rounds = 0
        self.thread = threading.Thread(target=self._accept_loop, name="advisor", daemon=True)
        self.thread.start()

    def stop(self, reason: str = "advisor_stopped") -> None:
        """Close the socket and fail every in-flight request."""
        self.armed = False
        if self.server is not None:
            with suppress(OSError):
                self.server.close()
            self.server = None
        sock_path, sock_inode = self._socket_path, self._socket_inode
        self._socket_path = None
        self._socket_inode = None
        if sock_path is not None:
            with suppress(OSError):
                if sock_inode is None or sock_path.stat().st_ino == sock_inode:
                    sock_path.unlink()
        with self.state:
            for req_id in list(self.pending):
                entry = self.pending.pop(req_id)
                entry["reply"] = {"ok": False, "fallback": True, "error": reason}
            if self.health_probe is not None:
                self.health_probe["entry"]["reply"] = {"page_ready": False, "reason": "page_status_unknown"}
            self.health_probe = None
            self.state.notify_all()

    def property_free(self) -> bool:
        return not self.pending

    # ---------------------------------------------------------------- inbound
    def _accept_loop(self) -> None:
        while self.armed and self.server is not None:
            try:
                conn, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # One connection per request; a short-lived worker lets a cancel
            # from the Python client arrive while an advise is still pending.
            threading.Thread(target=self._serve_safe, args=(conn,),
                             name="advisor-conn", daemon=True).start()

    def _serve_safe(self, conn: socket.socket) -> None:
        with suppress(Exception):
            self._serve_one(conn)

    def _serve_one(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(10.0)
            req = self._read_frame(conn)
            if not isinstance(req, dict):
                return self._write_frame(conn, {"ok": False, "fallback": True,
                                                "error": "advisor_protocol"})
            kind = req.get("kind")
            if kind == "advisor_health":
                with self.lock:
                    armed = bool(self.armed)
                    pending_count = len(self.pending)
                # 仅当宿主空闲时向页面确认草稿/生成状态，未确认页面空闲不得报 ready。
                probe = self.probe_health() if (armed and pending_count == 0) else None
                with self.lock:
                    armed = bool(self.armed)
                    pending_count = len(self.pending)
                idle_host = armed and pending_count == 0
                ready = bool(idle_host and probe and probe.get("page_ready") is True)
                if ready:
                    reason = "ok"
                elif pending_count:
                    reason = "pending"
                elif not armed:
                    reason = "advisor_not_connected"
                elif probe:
                    reason = probe.get("reason") or "page_not_ready"
                else:
                    reason = "page_status_unknown"
                self._write_frame(conn, {
                    "ok": True,
                    "ready": ready, "model_guard": self.model_guard,
                    "reason": reason,
                    "pending": pending_count > 0,
                    "retry_after_ms": 0 if ready else 2000,
                })
                return
            if kind == "cancel":
                self.cancel(req.get("req_id"), req.get("session_epoch"))
                self._write_frame(conn, {"ok": True, "status": "cancelled"})
                return
            if kind != "advise":
                return self._write_frame(conn, {"ok": False, "fallback": True,
                                                "error": "advisor_protocol"})
            self._write_frame(conn, self.advise(req, conn=conn))

    def cancel(self, req_id, session_epoch=None) -> bool:
        """Cancel one pending request and forward the cancel to the page."""
        with self.state:
            entry = self.pending.get(req_id) if isinstance(req_id, str) else None
            if entry is None:
                return False
            epoch = entry.get("session_epoch", 0)
            if session_epoch is not None and (type(session_epoch) is not int or session_epoch != epoch):
                return False
            self.pending.pop(req_id)
            if entry["reply"] is None:
                entry["reply"] = {"ok": False, "fallback": True, "error": "advisor_cancelled"}
            self.state.notify_all()
            armed = self.armed
        if armed:
            with suppress(Exception):
                self.send({"kind": "cancel", "req_id": req_id, "session_epoch": epoch})
        return True

    def advise(self, req: dict, conn: socket.socket | None = None) -> dict:
        """Forward one request to the page and wait for its answer."""
        req_id = req.get("req_id")
        scene = req.get("scene")
        if not isinstance(req_id, str) or not 0 < len(req_id) <= 64:
            return {"ok": False, "fallback": True, "error": "advisor_bad_request"}
        raw_epoch = req.get("session_epoch", 0)
        epoch = raw_epoch if (isinstance(raw_epoch, int) and
                              not isinstance(raw_epoch, bool) and raw_epoch >= 0) else 0
        timeout = advisor_budget(req.get("timeout_sec", ADVISOR_TIMEOUT))
        raw_deadline = req.get("deadline_ms")
        if isinstance(raw_deadline, (int, float)) and not isinstance(raw_deadline, bool):
            timeout = min(timeout, max(0.0, float(raw_deadline) / 1000.0))
        with self.lock:
            if not self.armed:
                return {"ok": False, "fallback": True, "error": "advisor_not_connected"}
            if len(self.pending) >= self.MAX_PENDING:
                return {"ok": False, "fallback": True, "error": "advisor_busy"}
        image = req.get("image_b64")
        prepared = None
        if isinstance(image, str) and image:
            try:
                prepared = prepare(base64.b64decode(image.encode("ascii"), validate=True))
            except Exception:
                # Unsafe or unusable frame: refuse rather than send it out.
                return {"ok": False, "fallback": True, "error": "advisor_image_rejected"}
            prepared = base64.b64encode(prepared).decode("ascii")
        prompt = req.get("prompt")
        if not isinstance(prompt, str) or not 0 < len(prompt) <= 4000:
            return {"ok": False, "fallback": True, "error": "advisor_bad_prompt"}
        if timeout <= 0:
            self.log("advise", req_id, scene, time.monotonic(), "timeout")
            return {"ok": False, "fallback": True, "error": "advisor_timeout"}
        entry = {"reply": None, "session_epoch": epoch}
        with self.state:
            # Image preparation can overlap another request or a disconnect.
            if not self.armed:
                return {"ok": False, "fallback": True, "error": "advisor_not_connected"}
            if req_id in self.pending or len(self.pending) >= self.MAX_PENDING:
                return {"ok": False, "fallback": True, "error": "advisor_busy"}
            self.pending[req_id] = entry
            self.rounds += 1
        started = time.monotonic()
        forward_deadline_ms = max(0, int(round(timeout * 1000)))
        push = {"kind": "advise", "req_id": req_id, "scene": scene,
                "prompt": prompt, "image": prepared,
                "state": req.get("state") if isinstance(req.get("state"), dict) else {},
                "deadline_ms": forward_deadline_ms,
                "session_epoch": epoch,
                "protocol": "v4"}
        for key in ("intent", "tag"):
            value = req.get(key)
            if isinstance(value, str):
                push[key] = value[:128]
        raw_turn = req.get("turn")
        if isinstance(raw_turn, int) and not isinstance(raw_turn, bool) and raw_turn >= 0:
            push["turn"] = raw_turn
        try:
            self.send(push)
        except Exception:
            with self.state:
                self.pending.pop(req_id, None)
            return {"ok": False, "fallback": True, "error": "advisor_send_failed"}
        deadline = started + timeout
        cancel_page = False
        while True:
            with self.state:
                if entry["reply"] is not None:
                    reply = entry["reply"]
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    self.pending.pop(req_id, None)
                    reply = {"ok": False, "fallback": True, "error": "advisor_timeout"}
                    cancel_page = True
                    break
                if conn is None:
                    self.state.wait(left)
                    continue
            # Never hold the shared lock while polling a client. On EOF select
            # stays readable forever, so release the page request immediately.
            try:
                readable, _, _ = select.select([conn], [], [], min(left, 0.05))
                if not readable:
                    continue
                conn.settimeout(min(left, 0.3))
                inbound = self._read_frame(conn)
            except (OSError, ValueError):
                inbound = None
            if inbound is not None:
                if not isinstance(inbound, dict) or inbound.get("kind") != "cancel":
                    continue
                cancel_epoch = inbound.get("session_epoch", epoch)
                if (inbound.get("req_id") != req_id or type(cancel_epoch) is not int
                        or cancel_epoch != epoch):
                    continue
            with self.state:
                if entry["reply"] is not None:
                    continue
                self.pending.pop(req_id, None)
                reply = {"ok": False, "fallback": True, "error": "advisor_cancelled"}
                cancel_page = True
                break
        if cancel_page:
            with suppress(Exception):
                self.send({"kind": "cancel", "req_id": req_id, "session_epoch": epoch})
        status = "ok" if reply.get("ok") else str(reply.get("error"))
        self.log("advise", req_id, scene, started, "timeout" if status == "advisor_timeout" else status)
        return reply

    def probe_health(self, timeout: float = 1.5) -> dict | None:
        """Ask the armed page (via background) for its live editor/generation state."""
        with self.state:
            if not self.armed or self.health_probe is not None:
                return None
            probe_id = secrets.token_hex(8)
            entry = {"reply": None}
            self.health_probe = {"id": probe_id, "entry": entry}
        try:
            try:
                self.send({"kind": "health_probe", "probe_id": probe_id})
            except Exception:
                return None
            deadline = time.monotonic() + timeout
            with self.state:
                while entry["reply"] is None:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return None
                    self.state.wait(left)
                return entry["reply"]
        finally:
            with self.state:
                if self.health_probe and self.health_probe["id"] == probe_id:
                    self.health_probe = None

    def resolve_health(self, probe_id: str, page_ready: bool, reason: str) -> bool:
        with self.state:
            probe = self.health_probe
            if not probe or probe["id"] != probe_id:
                return False
            probe["entry"]["reply"] = {"page_ready": page_ready is True, "reason": reason}
            self.state.notify_all()
            return True

    def resolve(self, msg: dict) -> bool:
        """Complete a pending request with the page's answer. True if matched."""
        req_id = msg.get("req_id")
        with self.state:
            entry = self.pending.get(req_id) if isinstance(req_id, str) else None
            if entry is None:
                return False
            if "session_epoch" in msg and msg.get("session_epoch") is not None:
                if msg.get("session_epoch") != entry.get("session_epoch", 0):
                    return False
            self.pending.pop(req_id, None)
            decision = msg.get("decision")
            if isinstance(decision, str):
                with suppress(Exception):
                    decision = json.loads(decision)
            issue = msg.get("error")
            invalid = (self.model_guard and decision is None and isinstance(issue, str)
                       and re.fullmatch(r"advisor_format:[a-z_]{1,20}(?::[0-9]{1,2})?", issue))
            if self.model_guard and (decision or invalid) and msg.get("model") not in ("neon_medium", "neon_medium_restored", "neon_medium_submit_only"):
                entry["reply"] = {"ok": False, "fallback": True, "error": "advisor_model_changed"}
            elif invalid:
                entry["reply"] = {"ok": True, "format_issue": issue.split(":", 1)[1], "model": msg["model"]}
            elif isinstance(decision, dict) and decision:
                ok = dict(decision)
                ok.pop("fallback", None)
                entry["reply"] = {"ok": True, "decision": ok}
                if self.model_guard:
                    entry["reply"]["model"] = msg["model"]
            else:
                entry["reply"] = {"ok": False, "fallback": True,
                                  "error": str(msg.get("error") or "advisor_bad_decision")[:120]}
            self.state.notify_all()
        return True

    # ------------------------------------------------------------------ frames
    @staticmethod
    def _read_frame(conn: socket.socket) -> dict | None:
        header = _recv(conn, 4)
        if not header:
            return None
        size, = struct.unpack("=I", header)
        if not 0 < size <= ADVISOR_MAX_FRAME:
            return None
        body = _recv(conn, size)
        if body is None:
            return None
        with suppress(Exception):
            return json.loads(body.decode("utf-8"))
        return None

    @staticmethod
    def _write_frame(conn: socket.socket, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        with suppress(OSError):
            conn.sendall(struct.pack("=I", len(data)) + data)


def advisor_budget(value) -> float:
    """Clamp a caller-supplied timeout to [1, ADVISOR_TIMEOUT_MAX] (plan §3.4)."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return ADVISOR_TIMEOUT
    return max(1.0, min(float(value), ADVISOR_TIMEOUT_MAX))


def _recv(conn: socket.socket, count: int) -> bytes | None:
    chunks, remaining = [], count
    while remaining:
        try:
            chunk = conn.recv(remaining)
        except (OSError, socket.timeout):
            return None
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


class Session:
    def __init__(self, advisor: Adviser | None = None):
        self.owner = "gfsr-"+secrets.token_hex(10)
        self.token = self.page = None
        self.stamp = 0
        self.previous = {}
        self.seq = 0
        self.attempted = False
        self.advisor = advisor

    def handle_advisor(self, tool, a):
        """The three advisor control messages. No game access of any kind.

        `advise_arm` is sent by the popup when mode `advisor` connects; while it
        is in effect the socket exists. `advise_result` carries the page's parsed
        JSON back to whichever M7A request is waiting.
        """
        require(self.advisor is not None, "顾问通道不可用")
        if tool == "advise_arm":
            require(set(a) <= {"rounds", "model_guard"} and a.get("model_guard") in (None, "neon_medium"),
                    "参数不符合工具定义")
            self.advisor.model_guard = a.get("model_guard")
            self.advisor.start()
            # Drop any session state from the pull modes: advisor traffic must
            # never inherit a stale frame code or an open game lease.
            self.token = self.page = None
            self.previous = {}
            return {"ok": True, "status": "armed", "seat": self.owner,
                    "protocols": ["v4"]}
        if tool == "page_health":
            require(set(a) == {"probe_id", "page_ready", "reason"}, "参数不符合工具定义")
            require(type(a["probe_id"]) is str and 0 < len(a["probe_id"]) <= 32, "参数不符合工具定义")
            require(type(a["page_ready"]) is bool, "参数不符合工具定义")
            require(a["reason"] in HEALTH_REASONS, "参数不符合工具定义")
            matched = self.advisor.resolve_health(a["probe_id"], a["page_ready"], a["reason"])
            return {"ok": True, "status": "resolved" if matched else "stale"}
        if tool == "advise_stop":
            self.advisor.stop()
            return {"ok": True, "status": "disarmed"}
        allowed = ({"req_id"}, {"req_id", "decision"}, {"req_id", "error"},
                   {"req_id", "session_epoch"},
                   {"req_id", "session_epoch", "decision", "model"},
                   {"req_id", "session_epoch", "error", "model"},
                   {"req_id", "session_epoch", "decision"},
                   {"req_id", "session_epoch", "error"})
        require(set(a) in allowed, "参数不符合工具定义")
        if "session_epoch" in a:
            require(type(a["session_epoch"]) is int and a["session_epoch"] >= 0,
                    "参数不符合工具定义")
        msg = {k: a[k] for k in ("req_id", "decision", "error", "session_epoch", "model") if k in a}
        require(type(msg["req_id"]) is str and 0 < len(msg["req_id"]) <= 64)
        # An unmatched req_id means M7A already timed out and moved on; that is
        # a normal race, not an error worth stopping the session for.
        return {"ok": True, "status": "resolved" if self.advisor.resolve(msg) else "stale"}

    def release(self):
        self.token = None
        if self.advisor is not None:
            # Losing the host must never leave a live socket behind.
            self.advisor.stop("advisor_stopped")
        for _ in range(10):
            try:
                with cd._batch_guard():
                    lease = cd._read_lease()
                    if lease and lease[0] == self.owner:
                        cd.LOCK_PATH.unlink()
                return
            except cd.DriverError:
                time.sleep(.1)

    def handle(self, msg):
        self.attempted = False
        require(type(msg) is dict and set(msg)=={"seq","tool","args"})
        require(type(msg["seq"]) is int and msg["seq"]==self.seq+1, "请求序号不匹配")
        self.seq += 1
        tool, a = msg["tool"], msg["args"]
        require(type(tool) is str and type(a) is dict)
        a = a.copy()
        if tool in ADVISOR_TOOLS:
            return self.handle_advisor(tool, a)
        frame = a.pop("frame", None) if tool in INPUTS else None
        validate(tool,a)
        if tool == "sr_test":
            im = Image.new("RGB", SIZE, "#11273e")
            draw = ImageDraw.Draw(im)
            for i, digit in enumerate("8426"):
                glyph = Image.new("L", (46, 56))
                ImageDraw.Draw(glyph).text((10, 8), digit, fill=255, font_size=36)
                im.paste("#ffffff", (180+i*230, 220, 410+i*230, 500), glyph.resize((230,280)))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=88)
            return {"ok": True, "status":"synthetic","image":base64.b64encode(out.getvalue()).decode()}
        if tool == "sr_lookup":
            return {"ok":True,"data":LOOKUPS[a["kind"]](a["query"].strip())}
        if tool == "sr_guide":
            return {"ok":True,"data":guide(a["name"])}
        if tool in ("sr_wait","sr_battle"):
            time.sleep(a["seconds"])
        if tool in INPUTS:
            lease = cd._read_lease()
            valid = self.token and frame == self.token and time.monotonic()-self.stamp < 60
            require(valid and lease and lease[0]==self.owner and lease[1]<cd.LEASE_SECONDS,
                    "画面码失效或租约已变，请重新观察")
        self.token = None
        with cd._operation(self.owner) as op, GameDriver(operator=op, deadline=time.monotonic()+45) as dev:
            page = stream(dev)
            if tool in INPUTS:
                require(self.page == page, "游戏页已重载，请重新观察")
                if tool=="sr_action":
                    pt = action_point(a, self.previous)
                    fresh = inspect_frame(prepare(dev.capture()))
                    require(fresh.get("node")==self.previous.get("node")
                            and fresh.get("gold")==self.previous.get("gold")
                            and fresh.get("shop_open")==self.previous.get("shop_open")
                            and action_point(a,fresh)==pt and stream(dev)==page,
                            "备战画面变化，先重新观察")
                    self.attempted = True
                    dev.click(*pt)
                else:
                    self.attempted = True
                    send_input(dev,tool,a)
                time.sleep(.8)
                require(page==stream(dev), "页面已切换")
            raw = dev.capture()
            require(page==stream(dev), "截图期间页面变化")
            image = prepare(raw)
            try:
                report = inspect_frame(image)
            except Exception:
                report = {"phase":"unknown","ocr":"unavailable"}
            if self.attempted:
                report["gold_delta"] = cw_play.gold_delta(self.previous, report) if (
                    "gold" in self.previous and "gold" in report) else None
            self.previous = report
            self.page, self.stamp, self.token = page, time.monotonic(), secrets.token_hex(5)
            return {"ok":True,"status":"attempted" if self.attempted else "observed",
                    "frame":self.token,"state":report,"image":base64.b64encode(image).decode("ascii")}

    def dispatch(self, msg):
        try:
            return self.handle(msg)
        except Exception as exc:
            self.token = None
            if isinstance(exc, Refused):
                detail = str(exc)
            elif isinstance(exc, cd.ChromeOffline):
                detail = "专用 Edge 未开启"
            elif isinstance(exc, cd.DriverError) and str(exc).startswith(("LOCK_", "BATCH_")):
                detail = "游戏操作租约或批处理正忙"
            else:
                detail = "本地执行失败，请检查游戏页和连接"
            tool = msg.get("tool") if isinstance(msg, dict) else None
            if tool in ADVISOR_TOOLS:
                # Advisor replies must be shaped like the fallback contract, so
                # the page can hand the failure straight back to M7A.
                return {"ok": False, "status": "advisor", "fallback": True, "error": detail}
            return {"ok":False,"status":"unknown" if self.attempted else "refused","error":detail}


def _log_call(owner, seq, tool, ms, res):
    """Write lightweight JSONL metadata to HOME/bridge.log without image/data payloads."""
    if not HOME.is_dir():
        return
    log_path = HOME / "bridge.log"
    backup_path = HOME / "bridge.log.1"
    entry = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()),
        "owner": owner,
        "seq": seq,
        "tool": tool,
        "ms": ms,
        "ok": bool(res.get("ok")),
        "status": res.get("status"),
        "error": res.get("error"),
        "has_frame": bool(res.get("frame")),
        "has_image": bool(res.get("image")),
    }
    with suppress(OSError):
        if log_path.exists() and log_path.stat().st_size > 262144:
            log_path.replace(backup_path)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def serve(inp, out):
    write_lock = threading.Lock()

    def send(payload):
        """Serialise host->extension writes; the advisor thread shares stdout."""
        data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode()
        if len(data) > 1000000:
            raise ValueError("response too large")
        with write_lock:
            out.write(struct.pack("=I", len(data)) + data)
            out.flush()

    def log(tool, req_id, scene, started, outcome):
        _log_call("advisor", None, tool, int((time.monotonic() - started) * 1000),
                  {"ok": outcome in ("ok", "resolved"), "status": scene,
                   "error": None if outcome == "ok" else outcome})

    advisor = Adviser(send, log)
    session = Session(advisor)
    try:
        while header := inp.read(4):
            if len(header)!=4:
                break
            n, = struct.unpack("=I", header)
            if not 0<n<=8192:
                break
            raw = inp.read(n)
            if len(raw)!=n:
                break
            msg = json.loads(raw)
            t0 = time.monotonic()
            res = session.dispatch(msg)
            ms = int((time.monotonic() - t0) * 1000)
            _log_call(session.owner, msg.get("seq") if isinstance(msg, dict) else None,
                      msg.get("tool") if isinstance(msg, dict) else None, ms, res)
            try:
                send(res)
            except ValueError:
                session.token = None
                send({"ok":False,"status":"unknown","error":"response too large"})
    finally:
        session.release()


def main():
    if sys.argv[1:2] != [ORIGIN]:
        raise SystemExit("This host requires the GeminiForge SR extension.")
    with suppress(BrokenPipeError, ValueError, EOFError):
        serve(sys.stdin.buffer, sys.stdout.buffer)
