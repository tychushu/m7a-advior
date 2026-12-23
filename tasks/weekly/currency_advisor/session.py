"""一局的对话。只依赖消息交换、回合分配和可选的知识/视觉能力。"""

from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass, field, replace
import json
from time import monotonic
from typing import Callable

from . import AdvisorError, InvalidPlan, StalePlan
from . import affixes
from .control import as_control
from .knowledge import KnowledgeSource, retrieve
from .perception import VisionGate, choice_annotations
from .ports import Advisor, Control
from .protocol import Advice, parse_decision, request, scene_for
from .provider import LocalAdvisor, Query
from .snapshot import Snapshot
from .telemetry import Stats
from .transport import ERRORS


@dataclass(frozen=True)
class Lease:
    control: Control
    generation: int
    deadline: float
    active: Callable[[], bool] = lambda: True

    @classmethod
    def acquire(cls, control, seconds):
        control = as_control(control)
        control.checkpoint()
        return cls(control, control.control_epoch, monotonic() + seconds)

    def check(self):
        self.control.check_stop()
        if not self.active() or self.control.is_paused() or self.control.control_epoch != self.generation:
            raise StalePlan("控制状态已变化，请重新分析当前盘面")
        if monotonic() >= self.deadline:
            raise AdvisorError("等待顾问或动作回执超时")


@dataclass
class Session:
    advisor: Advisor | LocalAdvisor
    next_turn: Callable[[], int]
    epoch: int
    limit: int = 128
    memo: str = ""
    emit: Callable = field(default_factory=Stats)
    kb: KnowledgeSource | None = None
    vision: Callable[[str, Snapshot], str] | None = None
    redacted_image: Callable[[], str] | None = None
    context: dict = field(default_factory=dict)
    save_effects: Callable[[dict], None] | None = None
    receipts: list = field(default_factory=list)
    gate: VisionGate = field(default_factory=VisionGate)
    objectives: dict | None = None
    rotate_on_plane: bool = False
    single_step: bool = False
    _plane: str = field(default="", init=False)
    _refresh: bool = field(default=False, init=False)
    _previous: dict | None = field(default=None, init=False)
    _rounds: int = field(default=0, init=False)
    _previous_scene: str = field(default="", init=False)

    def reset(self):
        self._previous = None
        self._rounds = 0
        self._plane = ""

    def refresh(self):
        self._refresh = True

    def _context(self, snapshot):
        context = deepcopy(self.context)
        if self.objectives:
            context.setdefault("objectives", deepcopy(self.objectives))
        if "objectives" in context and snapshot.hp is not None and snapshot.hp <= 40:
            context["objectives"] = {"priority": "victory"}
            if "investments" in context:
                context["investments"] = [choice_annotations(s, snapshot.hp) for s in context["investments"]]
        if self.memo:
            context["memo"] = self.memo
        if self.single_step:
            context["single_step"] = True
        return context

    def health(self, lease):
        if isinstance(self.advisor, LocalAdvisor):
            lease.check()
            return
        health = self.advisor.exchange({"kind": "advisor_health"},
                                       deadline=min(lease.deadline, monotonic() + 3), check=lease.check)
        lease.check()
        if not isinstance(health, dict) or health.get("ok") is not True or health.get("ready") is not True or health.get("pending") is not False:
            raise AdvisorError("顾问尚未就绪或仍在处理其他请求")

    def _send(self, message, deadline, lease):
        start = monotonic()
        request_epoch = message["session_epoch"]
        self.emit("request", scene=message["scene"], turn=message["turn"])
        try:
            response = self.advisor.exchange(message, deadline=deadline, check=lease.check)
            lease.check()
            if monotonic() >= deadline:
                raise AdvisorError("顾问回复迟到")
            if not isinstance(response, dict) or response.get("ok") is not True or response.get("fallback"):
                raise AdvisorError("顾问未给出有效决策")
        except BaseException as error:
            cancel = dict(kind="cancel", req_id=message["req_id"], session_epoch=request_epoch)
            with suppress(Exception):
                self.advisor.exchange(cancel, deadline=monotonic() + 0.3, check=lambda: None)
            code = getattr(error, "code", None)
            self.emit("failure", error=code if isinstance(code, str) and code in ERRORS else "exchange")
            lease.check()
            raise
        sent = json.dumps(message, ensure_ascii=False)
        received = json.dumps(response, ensure_ascii=False)
        self.emit("response", elapsed_ms=round((monotonic() - start) * 1000),
                  sent=len(sent), received=len(received), bytes_out=len(sent.encode()), bytes_in=len(received.encode()))
        return response.get("decision")

    def _image(self, plane, stage):
        try:
            image = self.redacted_image()
            if isinstance(image, str) and image:
                return image
        except StalePlan:
            raise
        except Exception:
            pass
        self.gate.image_failed(plane, stage)
        self.emit("image_failed")
        return None

    def _store_effects(self, effects, facts):
        if self.save_effects:
            self.save_effects(effects)
        self.context["effects"] = effects
        facts.setdefault("context", {})["effects"] = deepcopy(effects)

    def _compose(self, snapshot, reason, scene):
        facts = snapshot.public_facts()
        if (snapshot.hp or 0) <= 40:
            facts.pop("uncollected_columns", None)
        stage = snapshot.stage or ""
        plane = stage.partition("-")[0]
        prev = self._previous
        numeric = plane.isdecimal() and stage.partition("-")[2].isdecimal()
        crossed = numeric and bool(self._plane) and self._plane != plane
        if numeric:
            self._plane = plane
        rotate = not prev or self._rounds >= self.limit or (self.rotate_on_plane and crossed)
        if self.redacted_image and self.gate.image_available(plane, stage):
            facts["allowed"].append("image")
        facts["choices"] = [choice_annotations(s, snapshot.hp or 0) for s in snapshot.choices]
        if self.receipts:
            facts["receipts"] = self.receipts
        if context := self._context(snapshot):
            facts["context"] = context
        excerpts, missing = retrieve(self.kb, snapshot)
        if excerpts:
            facts["knowledge"] = excerpts
        if missing:
            reason = reason or "unknown_choice"
        if "未知成品" in snapshot.inventory:
            reason = reason or "unknown_item"
        if snapshot.choice_kind == "遭遇节点" and not excerpts:
            reason = reason or "encounter_preview"
        effects = affixes.observed_effects(self.context.get("effects"), stage, snapshot.enemy_affixes, "screen")
        affixes_missing = affixes.missing(effects) and effects.get("checked_plane") != plane
        if (scene == "prep_plan" and snapshot.page in ("BOARD", "SHOP") and stage.endswith("-1")
                and affixes_missing):
            reason = reason or "missing_enemy_affix"
        image = None
        if reason == "missing_enemy_affix" and not affixes_missing:
            reason = ""
        if self.vision and self.gate.allow(reason, plane, stage, first_node=stage.endswith("-1")):
            if reason == "missing_enemy_affix":
                effects.update(plane=plane, checked_plane=plane)
                self._store_effects(effects, facts)
            self.emit("vision", trigger=reason)
            try:
                result = self.vision(reason, snapshot)
                if not isinstance(result, str) or not result.strip():
                    raise ValueError("未收到识别结果")
                facts["visual"] = choice_annotations(result[:400], snapshot.hp or 0)
            except StalePlan:
                raise
            except Exception:
                self.emit("vision_failure", trigger=reason)
                if self.redacted_image and self.gate.request_image(plane, stage, vlm_failed=True, reason=reason):
                    image = self._image(plane, stage)
                    facts["allowed"].remove("image")
            else:
                if reason == "missing_enemy_affix":
                    names = affixes.parse_affixes(result[:400].splitlines())
                    if names:
                        self._store_effects(affixes.observed_effects(effects, stage, names, "vision"), facts)
        else:
            skip = "disabled" if not self.vision else "not_requested" if not reason else (
                "limited" if reason in self.gate.REASONS else "not_allowed")
            self.emit("vision_skip", trigger=skip)
        if (not rotate and not self._refresh and stage and prev["stage"] == stage
                and self._previous_scene == scene):
            data = {key: facts.get(key) for key in sorted(facts.keys() | prev.keys())
                    if key in ("shop", "allowed") or facts.get(key) != prev.get(key)}
            data["delta"] = True
            self.emit("delta")
        else:
            data = dict(facts)
            self.emit("full")
        return facts, data, rotate, image

    def decide(self, snapshot: Snapshot, lease: Lease, *, scene=None, reason="", validate=None,
               timeout=45.0) -> tuple[int, Advice]:
        lease.check()
        deadline = min(lease.deadline, monotonic() + min(60, timeout))
        lease = replace(lease, deadline=deadline)
        scene = scene_for(snapshot, scene)
        local = isinstance(self.advisor, LocalAdvisor)
        if local:
            choices = tuple(choice_annotations(c, snapshot.hp or 0) for c in snapshot.choices)
            visible = replace(snapshot, choices=choices, bench_marks=(), investment_results=(),
                              uncollected_columns=snapshot.uncollected_columns if (snapshot.hp or 0) > 40 else ())
            excerpts, _ = retrieve(self.kb, snapshot)
            facts, image = None, None
        else:
            facts, data, rotate, image = self._compose(snapshot, reason, scene)
        # 未确认对话是否已前进时，下一轮必须重建完整上下文。
        self._previous = None
        correction = ""
        corrected = False
        stage = snapshot.stage or ""
        plane = stage.partition("-")[0]
        for _ in range(4):  # 首次 + 显式核图 + 图片失败降级 + 字段纠错
            lease.check()
            turn = self.next_turn()
            if local:
                context = self._context(snapshot)
                query = Query(visible, scene, turn, correction, context,
                              tuple(deepcopy(self.receipts)), deadline, lease.check, dict(excerpts))
                self.emit("request", scene=scene, turn=turn)
                value = self.advisor.decide(query)
            else:
                message = request(snapshot, turn=turn, epoch=self.epoch, timeout=deadline - monotonic(),
                                  scene=scene, state=data, rotate=rotate, correction=correction, image_b64=image)
                if rotate:
                    self._rounds = 0
                    self.emit("rotate", scene=scene, turn=turn)
                self._rounds += 1
                try:
                    value = self._send(message, deadline, lease)
                except StalePlan:
                    raise
                except AdvisorError:
                    if not image:
                        raise
                    self.gate.image_failed(plane, stage)
                    self.emit("image_failed")
                    facts["allowed"] = [a for a in facts["allowed"] if a != "image"]
                    image, rotate, data = None, True, dict(facts)
                    correction = ""
                    continue
                rotate = False
                if isinstance(value, dict) and value.keys() == {"t", "image"} and value["image"] is True:
                    if type(value["t"]) is not int or value["t"] != turn:
                        raise StalePlan("已丢弃过期核图请求")
                    if not self.redacted_image or not self.gate.request_image(plane, stage, explicit=True):
                        raise AdvisorError("当前没有可用的脱敏图片")
                    image = self._image(plane, stage)
                    facts["allowed"] = [a for a in facts["allowed"] if a != "image"]
                    data = dict(facts)
                    correction = ""
                    continue
            image = None
            try:
                plan = parse_decision(value, snapshot, turn)
                if validate:
                    validate(plan, turn)
            except InvalidPlan as error:
                if corrected:
                    self.emit("failure", error="invalid_plan")
                    raise
                corrected = True
                correction = str(error)
                self.emit("correction")
                continue
            lease.check()
            self._refresh = False
            self._previous_scene = scene
            self._previous = facts
            self.emit("valid", turn=turn)
            return turn, plan
        raise AdvisorError("本轮纠错和核图次数已用尽")
