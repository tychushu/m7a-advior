"""一局的对话。只依赖消息交换、回合分配和可选的知识/视觉能力。"""

from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass, field, replace
import json
from time import monotonic
from typing import Callable

from . import AdvisorError, AdvisorTimeout, InvalidPlan, LeaseTimeout, PlacementRejected, StalePlan
from . import affixes, economy
from .control import as_control
from .context import board_summary
from .knowledge import KnowledgeSource, retrieve
from .perception import VisionGate, choice_annotations
from .ports import Advisor, Control
from .protocol import Advice, format_error, parse_decision, placement_hint, request, scene_for
from .provider import LocalAdvisor, Query
from .snapshot import Snapshot
from .telemetry import Stats
from .transport import ERRORS, SocketAdvisor


@dataclass(frozen=True)
class Lease:
    control: Control
    generation: int
    deadline: float
    active: Callable[[], bool] = lambda: True
    timeout_message: str = "等待顾问或动作回执超时"

    @classmethod
    def acquire(cls, control, seconds):
        control = as_control(control)
        control.checkpoint()
        return cls(control, control.control_epoch, monotonic() + seconds)

    def remaining(self) -> float:
        return self.deadline - monotonic()

    def check(self):
        self.control.check_stop()
        if not self.active() or self.control.is_paused() or self.control.control_epoch != self.generation:
            raise StalePlan("控制状态已变化，请重新分析当前盘面")
        if monotonic() >= self.deadline:
            raise LeaseTimeout(self.timeout_message)


@dataclass
class Session:
    advisor: Advisor | LocalAdvisor
    next_turn: Callable[[], int]
    epoch: int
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
    single_step: bool = False
    plans_left: int | None = None
    blocked_orb_stage: str | None = None
    shop_only: bool = False
    economy: dict = field(default_factory=dict)
    terminal_reviewed: list | None = field(default=None, init=False)
    _reviewed_refresh: str | None = field(default=None, init=False)
    _refresh: bool = field(default=False, init=False)
    _previous: dict | None = field(default=None, init=False)
    _previous_turn: int = field(default=0, init=False)
    _previous_scene: str = field(default="", init=False)

    def reset(self):
        self._previous = None

    def refresh(self):
        self._refresh = True

    def _victory_hp_cutoff(self, snapshot) -> int:
        rank = ((self.context.get("effects") or {}).get("rank") or {}).get("enemy_rank")
        if isinstance(rank, int) and rank >= 70:
            stage = snapshot.stage or ""
            return 75 if stage.startswith(("2-", "3-")) else 65
        return 40

    def _context(self, snapshot):
        context = deepcopy({k: v for k, v in self.context.items() if not k.startswith("_")})
        if self.economy:
            context["eco"] = dict(self.economy)
        if self.plans_left is not None and (snapshot.stage == "3-7" or (
                snapshot.page in ("SHOP", "BOARD") and snapshot.occupied is not None)):
            context["plans_left"] = self.plans_left
        if (context.get("replan") or {}).get("stage") != snapshot.stage:
            context.pop("replan", None)
        if self.shop_only:
            context["shop_only"] = True
        if snapshot.stage and snapshot.stage == self.blocked_orb_stage:
            context["pending_orbs"] = "满席时观察到未收晶矿，评估合法腾位后重查，未确认收益"
        if self.objectives:
            context.setdefault("objectives", deepcopy(self.objectives))
        if "objectives" in context and snapshot.hp is not None and snapshot.hp <= self._victory_hp_cutoff(snapshot):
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
            reason = health.get("reason") if isinstance(health, dict) else ""
            detail = f"（{reason}）" if isinstance(reason, str) and 0 < len(reason) <= 32 and reason.replace("_", "").isalnum() else ""
            raise AdvisorError("顾问尚未就绪或仍在处理其他请求" + detail)

    def _send(self, message, deadline, lease, stage):
        start = monotonic()
        request_epoch = message["session_epoch"]
        self.emit("request", scene=message["scene"], turn=message["turn"], stage=stage,
                  input_chars=len(message["prompt"]), timeout_ms=round(message["timeout_sec"] * 1000))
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
            # 必须在 lease.check() 之前识别请求超时，否则会被到期的 lease 覆盖成 LeaseTimeout。
            if code in ("advisor_stale_reset", "advisor_send_failed"):
                # 与超时共享一次空闲复核和新回合预算，保留传输错误分类。
                self.emit("failure", error=code)
                retry = AdvisorTimeout(str(error))
                retry.code = code
                raise retry from error
            if code == "advisor_timeout" or isinstance(error, AdvisorTimeout) or monotonic() >= deadline:
                self.emit("failure", error="advisor_timeout")
                if isinstance(error, AdvisorTimeout) and getattr(error, "code", None) == "advisor_timeout":
                    raise
                timeout_err = AdvisorTimeout(str(error))
                timeout_err.code = "advisor_timeout"
                raise timeout_err from error
            self.emit("failure", error=code if isinstance(code, str) and code in ERRORS else "exchange")
            lease.check()
            raise
        if response.get("model") in ("neon_medium", "neon_medium_restored", "neon_medium_submit_only"):
            self.emit("advisor_model", turn=message["turn"], stage=stage, status=response["model"])
        sent = json.dumps(message, ensure_ascii=False)
        received = json.dumps(response, ensure_ascii=False)
        self.emit("response", elapsed_ms=round((monotonic() - start) * 1000),
                  sent=len(sent), received=len(received), bytes_out=len(sent.encode()), bytes_in=len(received.encode()))
        if "format_issue" in response:
            if "decision" in response:
                raise AdvisorError("纠错消息不能同时携带决策")
            return format_error(response["format_issue"])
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
        if (snapshot.hp or 0) <= self._victory_hp_cutoff(snapshot):
            facts.pop("uncollected_columns", None)
        stage = snapshot.stage or ""
        plane = stage.partition("-")[0]
        prev = self._previous
        if self.redacted_image and self.gate.image_available(plane, stage):
            facts["allowed"].append("image")
        if snapshot.choices:
            facts["choices"] = [choice_annotations(s, snapshot.hp or 0) for s in snapshot.choices]
        if self.receipts:
            facts["receipts"] = self.receipts
        context = self._context(snapshot)
        if context.get("hp_history") and context["hp_history"][-1] == context.get("hp_delta"):
            context["hp_history"].pop()
            if not context["hp_history"]:
                del context["hp_history"]
        if "summary" in context and (self.shop_only or context["summary"] == board_summary(snapshot)):
            del context["summary"]
        if context:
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
        if (prev and not self._refresh and stage and prev.get("stage") == stage
                and self._previous_scene == scene):
            data = {key: facts.get(key) for key in sorted(facts.keys() | prev.keys())
                    if key == "allowed" or facts.get(key) != prev.get(key)}
            # 回执是事件，连续决策只发送上次计划以来的记录，不重发历史窗口。
            if "receipts" in data:
                data["receipts"] = [r for r in self.receipts if r[0] >= self._previous_turn]
            # 只在同一场景的已确认基线上发补丁。facts 始终保留完整快照。
            if data.get("context") and prev.get("context"):
                old, new = prev["context"], data["context"]
                patch = {k: new.get(k) for k in sorted(old.keys() | new.keys())
                         if k not in old or k not in new or new[k] != old[k]}
                if len(patch) < len(new):
                    del data["context"]
                    data["context_patch"] = patch
            if "pieces" in data and prev.get("pieces") and facts.get("pieces"):
                prior = {p["slot"]: p for p in prev["pieces"]}
                now = {p["slot"]: p for p in facts["pieces"]}
                changes = {k: now.get(k) for k in sorted(prior.keys() | now.keys())
                           if now.get(k) != prior.get(k)}
                if (len(now) == len(facts["pieces"]) and len(prior) == len(prev["pieces"])
                        and len(changes) * 2 < len(now)):
                    del data["pieces"]
                    if changes:
                        data["piece_patch"] = changes
            data["delta"] = True
            self.emit("delta")
        else:
            data = dict(facts)
            self.emit("full")
        return facts, data, image

    def decide(self, snapshot: Snapshot, lease: Lease, *, scene=None, reason="", validate=None,
               timeout=45.0) -> tuple[int, Advice]:
        lease.check()
        deadline = min(lease.deadline, monotonic() + min(180, timeout))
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
            facts, data, image = self._compose(snapshot, reason, scene)
        # 未确认对话是否已前进时，下一轮必须重建完整上下文。
        self._previous = None
        correction = ""
        corrected = False
        reviewed = False
        stage = snapshot.stage or ""
        plane = stage.partition("-")[0]
        for attempt in range(5):  # 首次 + 显式核图 + 图片失败降级 + 字段纠错 + 终战复核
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
                                  scene=scene, state=data, correction=correction, image_b64=image)
                try:
                    value = self._send(message, deadline, lease, stage)
                except StalePlan:
                    raise
                except AdvisorError as error:
                    # 仅图片传输失败可退回文本。断线、页面忙或模型已作答时不重复提问。
                    if isinstance(error, AdvisorTimeout):
                        raise
                    code = getattr(error, "code", None)
                    image_error = code in ("advisor_image_rejected", "advisor_upload_failed", "advisor_upload_consent")
                    # 兼容不返回错误码的自定义顾问。Socket 读写中断时无法确认请求是否已送达。
                    legacy_error = code is None and not isinstance(self.advisor, SocketAdvisor)
                    if not image or not (image_error or legacy_error):
                        raise
                    self.gate.image_failed(plane, stage)
                    self.emit("image_failed")
                    facts["allowed"] = [a for a in facts["allowed"] if a != "image"]
                    image, data = None, dict(facts)
                    correction = ""
                    continue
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
                if isinstance(value, InvalidPlan):
                    raise value
                plan = parse_decision(value, snapshot, turn)
                if validate:
                    validate(plan, turn)
            except InvalidPlan as error:
                if corrected:
                    self.emit("failure", error="invalid_plan")
                    if (scene == "prep_plan" and error.operation and error.operation.code in ("mv", "swap")
                            and error.reason in ("illegal_move", "target_occupied", "部署人数超过已确认上限")):
                        raise PlacementRejected(error.field, error.reason, error.operation) from error
                    raise
                corrected = True
                correction = str(error)
                op = error.operation
                if op and op.code in ("mv", "swap"):
                    src, dst = op.arg
                    piece = next((p for p in snapshot.pieces if p.slot == src), None)
                    roles = piece.roles if piece else "未知"
                    correction += (f"。冲突步骤 {op.code} {src}→{dst}。原盘{src}的roles={roles}，"
                                   f"原始空格={','.join(snapshot.empty)}。按顺序更新位置，不能重复占位。"
                                   + placement_hint(snapshot) + "不确定落点就停在变化处。")
                self.emit("correction", turn=turn, stage=stage,
                          trigger="protocol" if isinstance(value, InvalidPlan) else "validation")
                continue
            if (self.economy and not local and not self.single_step and not reviewed and attempt < 4
                    and stage and self._reviewed_refresh != stage and self.context.get("_economic_review") != stage):
                note = economy.review(plan, snapshot, self.economy, self.context.get("_budget"))
                if (not note and stage != "3-7" and plan.ops and plan.ops[-1].code == "fight"
                        and self.economy.get("rf") in ("free_once", "free")
                        and not self.economy.get("free_used") and self.economy.get("targets")):
                    note = ("当前商店可免费刷新，上一计划未执行。先核对现货，比较已有对子和目标缺张。"
                            "无值得保留的现货时可先免费搜牌；次数未标明只能独立单刷。无收益可确认出战。")
                if (not note and stage != "3-7" and plan.ops and plan.ops[-1].code == "fight"
                        and self.economy.get("rf") == "paid" and not self.economy.get("rolls")
                        and not any(o.code in ("b", "xp") for o in plan.ops)
                        and (self.context.get("hp_delta") or {}).get("delta", 0) < 0
                        and any(need == 1 and cap for _, need, _, cap in self.economy.get("targets", ()))):
                    note = ("近期净掉血且有差一张升星的目标。复核现货、保留购卡钱后的有界搜牌与升级资金。"
                            "不要为搜牌牺牲更确定的提升，可确认原计划。")
                if (not note and self.economy.get("add") and self.economy.get("gap") == 0
                        and plan.ops and plan.ops[-1].code == "fight" and len(plan.ops) == 1
                        and stage != "3-7"):
                    note = (f"现有余额可按常态花{self.economy['cost']}金升级，候补{self.economy['add']}。"
                            "比较上场收益、损失利息和下一节点计划，若不值得可确认出战。")
                if (not note and self.economy.get("project") and self.economy.get("contract")
                        and plan.ops and plan.ops[-1].code == "fight"
                        and not any(o.code == "use" and o.arg[0] == "投影仪" for o in plan.ops)):
                    note = "临时工合约投影仪本节点可能失效，复核能否立即升星，不能兑现可确认出战。"
                if note:
                    self._reviewed_refresh = stage
                    reviewed = True
                    correction = note
                    self.emit("review", stage=stage, turn=turn, trigger="economy")
                    continue
            if (not local and not self.single_step and not reviewed and attempt < 4 and stage
                    and self.context.get("_economic_review") != stage and self._reviewed_refresh != stage and len(plan.ops) == 1 and plan.ops[0].code == "rf"
                    and snapshot.refresh_cost and snapshot.gold is not None and not snapshot.free_refreshes):
                count, *targets = plan.ops[0].arg
                cap = min(plan.spend_limit, snapshot.gold - plan.reserve) // snapshot.refresh_cost
                previous = self.context.get("replan") or {}
                repeated = (not targets and count == 1 and previous.get("stage") == stage
                            and previous.get("op") == {"rf": [1]} and previous.get("spent", 0) > 0)
                if count > cap or (repeated and snapshot.gold >= 2 * snapshot.refresh_cost):
                    self._reviewed_refresh = stage
                    reviewed = True
                    correction = (f"尚未执行。当前预算可刷{cap}次。若想继续搜牌请一次给目标名单、最大次数及对应"
                                  "ms和rg，命中或可升星会提前停。仅打算单刷可原样确认，不得超预算。")
                    self.emit("review", stage=stage, turn=turn, trigger="refresh_budget")
                    continue
            # 终局同一等级只复核一次，包含调位、装备、换人等出战前缀。
            terminal_key = [stage, snapshot.level]
            fighting = bool(plan.ops and plan.ops[-1].code == "fight")
            funds = economy._funds(plan, snapshot) if fighting and snapshot.gold is not None else None
            if (not reviewed and not local and not self.single_step and scene == "prep_plan"
                    and stage == "3-7" and fighting and funds and funds[0] > 0
                    and not any(o.code == "xp" for o in plan.ops)
                    and terminal_key != self.terminal_reviewed and terminal_key != self.context.get("_terminal_review")
                    and {"b", "rf", "s", "xp", "eq", "craft", "use"}.intersection(snapshot.allowed)
                    and lease.remaining() > 0 and attempt < 4):
                reviewed = True
                self.terminal_reviewed = terminal_key
                correction = (f"终战尚余{funds[0]}金（按买卖估算），上一计划未执行。复核升星、腾位收矿、"
                              "补人及装备，不为利息留金。若允许rf，先比较现货和免费刷新，按缺张留够购卡钱。"
                              "次数不明的免费刷新只可单独发rf一次。若无可兑现提升可确认含前缀的完整出战计划。")
                self.emit("review", stage=stage, turn=turn, trigger="terminal_gold")
                continue
            lease.check()
            self._refresh = False
            self._previous_scene = scene
            self._previous_turn = turn
            self._previous = facts
            self.emit("valid", turn=turn, stage=stage, ms=plan.spend_limit, rg=plan.reserve,
                      op_count=len(plan.ops), op=plan.ops[-1].code if plan.ops else "none")
            if plan.ops and plan.ops[-1].code == "rf":
                self.emit("roll_plan", stage=stage, turn=turn, rolls=plan.ops[-1].arg[0],
                          targets=len(plan.ops[-1].arg)-1, ms=plan.spend_limit, rg=plan.reserve)
            return turn, plan
        raise AdvisorError("本轮纠错和核图次数已用尽")
