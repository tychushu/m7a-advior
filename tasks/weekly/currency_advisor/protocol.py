"""跨宿主的 V4 数据契约。这里只解析封闭的动作集合，不持有游戏对象。"""

from dataclasses import dataclass
import json
import re
from uuid import uuid4

from ..currency_wars_equipment import BASIC, FULL_LOADOUT_ITEMS
from . import AdvisorError, InvalidPlan, StalePlan
from .snapshot import Snapshot

SCENES = ("opening_goal", "prep_plan", "shop_decision", "choice_pick", "roster_adjust")
PHASE = {"s": 0, "b": 1, "xp": 2, "mv": 3, "swap": 3, "use": 4, "eq": 4,
         "craft": 4, "rf": 5, "pick": 5, "reroll": 5, "fight": 5, "skip": 5}
TOOLS = ("拆装扳手", "精密拆装扳手", "冶金炉", "投影仪")


@dataclass(frozen=True)
class Op:
    code: str
    arg: int | str | tuple | bool

    def wire(self) -> dict:
        return {self.code: list(self.arg) if isinstance(self.arg, tuple) else self.arg}


@dataclass(frozen=True)
class Advice:
    spend_limit: int
    reserve: int
    ops: tuple[Op, ...]

    @property
    def columns(self) -> tuple[int, ...]:
        return tuple(op.arg for op in self.ops if op.code == "b")


def scene_for(snapshot: Snapshot, scene: str | None) -> str:
    selected = scene or ("choice_pick" if snapshot.choices else
                         "shop_decision" if snapshot.shop is not None else "prep_plan")
    if selected not in SCENES:
        raise AdvisorError("未知决策场景")
    return selected


def placement_hint(snapshot: Snapshot) -> str:
    if not snapshot.capacity:
        return ""
    used, limit = snapshot.capacity
    if used < limit:
        return f"部署{used}/{limit}，mv只到empty且须符合roles，逐步更新占位。"
    hint = f"已满编{used}/{limit}，空格不增加人口。"
    if "swap" in snapshot.allowed and any(s.startswith("B") for s in snapshot.empty):
        hint += "换人用swap，目标为在场角色且须留空备席。"
    elif not any(s.startswith("B") for s in snapshot.empty):
        hint += "备席未确认空位，换人须先合法腾位。"
    if "xp" in snapshot.allowed:
        hint += "增员可先单独规划xp，升级后按新盘面部署。"
    return hint


def request(snapshot: Snapshot, *, turn: int, epoch: int, timeout: float, scene: str | None = None,
            state: dict | None = None, correction: str = "",
            image_b64: str | None = None) -> dict:
    scene = scene_for(snapshot, scene)
    if not 0 < timeout <= 180:
        raise AdvisorError("场景或超时参数无效")
    if correction:
        prompt = (f"V4 t={turn}。上一份计划未执行。{correction}。依据上次观测重新决策，"
                  f"只用 allowed={','.join(snapshot.allowed)}，只回含 t,ms,rg,ops 的完整 JSON，t 必须为 {turn}。"
                  "不猜格位，无法确认的动作请省略。")
    else:
        fields = dict(snapshot.public_facts() if state is None else state)

        def encode():
            return json.dumps(fields, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

        data = encode()
        rule = "只用 allowed。"
        if scene == "opening_goal":
            rule = "按目标给出预算，ops 为空。"
        elif scene == "prep_plan" and "fight" in fields.get("allowed", ()):
            rule = '只用 allowed，一次排完确定动作，准备就绪则末尾显式 fight 用{"fight":true}。'
        scope = "增量，null 清除" if fields.get("delta") else "全量，清空旧观测"
        if "context_patch" in fields:
            scope += "，context_patch 仅覆盖 context 同名子项"
        if "piece_patch" in fields:
            scope += "，piece_patch 按格位替换 pieces，null 移除该角色，不推定空位"
        if scene == "prep_plan":
            # 单条请求也说明游戏任务与输出格式，线上 scene 字段保持不变。
            prefix = f"V4货币战争备战 t={turn}。{rule}仅回JSON：t,ms,rg,ops。"
        else:
            prefix = f"V4 {scene} t={turn}。{rule}返回 t,ms,rg,ops。"
        observation = f"观测（{scope}）\n"
        if fields.get("pieces") and (len(fields["pieces"]) >= 2 or len((prefix + observation + data).encode("utf-16-le")) > 8000):
            # 大阵容只省略重复的列名，保留顺序、报价、未知值和完整装备。
            columns = list(fields["pieces"][0])
            fields["piece_fields"] = columns
            fields["pieces"] = [[piece[key] for key in columns] for piece in fields["pieces"]]
            data = encode()
        if fields.get("knowledge") and len((prefix + observation + data).encode("utf-16-le")) > 8000:
            fields["knowledge"] = None
            data = encode()
        if len((prefix + observation + data).encode("utf-16-le")) > 8000:
            for key in ("context", "context_patch"):
                if (fields.get(key) or {}).get("eco"):
                    fields[key] = dict(fields[key], eco=None)
                    data = encode()
        # 旧 Notebook 对话仍沿用原始设定。只在本条列出材料且存在混穿风险时提示。
        if "eq" in snapshot.allowed and fields.get("inventory") and any(p.gear in (1, 2) for p in snapshot.pieces):
            materials = sorted((BASIC | FULL_LOADOUT_ITEMS).intersection(snapshot.inventory))
            if materials:
                hint = f"{'、'.join(materials)} 只能 eq 给 gear=0 的角色。"
                # 扩展用 JS String.length 计数，非 BMP 字符占两个 UTF-16 单元。
                if len((prefix + hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                    prefix += hint
        if ("未知成品" in (fields.get("inventory") or ())
                and any(code in snapshot.allowed for code in ("eq", "craft", "use"))):
            unknown_hint = "未知成品不可用于 eq/craft/use。"
            if len((prefix + unknown_hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                prefix += unknown_hint
        if any(len(r) >= 4 and r[3] == "eq_condition_refused" for r in fields.get("receipts") or ()):
            hint = "eq_condition_refused 表示游戏提示当前装备不符合穿戴条件。同目标状态未变勿重试，多名目标被拒时优先保留该装备。"
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                prefix += hint
        if snapshot.shop is not None and "rf" in fields.get("allowed", ()):
            hint = ('免费次数未标明，只能单独授权一刷，如{"t":' + str(turn) +
                    ',"ms":0,"rg":' + str(snapshot.gold) + ',"ops":[{"rf":[1,"目标名"]}]}。先比较现货，勿放弃可升星卡。'
                    if snapshot.free_label else
                    '明确免费的次数单独算，转付费停下重报预算。' if snapshot.free_refreshes else
                    'rf 为最多次数，命中目标或可合成即停，ms/rg 须覆盖预算。'
                    if fields.get("delta") else
                    '搜牌按目标批量授权，如37金每刷2金且愿花10金时 ms=10,rg=27,ops=[{"rf":[5,"目标甲","目标乙"]}]。'
                    '每刷核价，目标或可合成出现立即停。仅确需单刷才用{"rf":[1]}。')
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                prefix += hint
        if any(len(r) >= 3 and r[2] == "no_effect" and "eq" in r[1] for r in fields.get("receipts") or ()):
            hint = "穿戴未生效，先核对物品、适配与落点。没有新证据不要逐人试穿，也勿重放原动作。"
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 8000:
                prefix += hint
        suppressed_pairs = []
        for entry in fields.get("receipts") or ():
            if (isinstance(entry, (list, tuple)) and len(entry) >= 4
                    and isinstance(entry[1], dict) and "craft" in entry[1]
                    and entry[2] == "no_effect"
                    and isinstance(entry[3], str)
                    and ("suppressed_same_bag" in entry[3] or "craft_drag_prompt" in entry[3])):
                parts = entry[1]["craft"][:2]
                if len(parts) == 2:
                    label = "+".join(sorted(str(p) for p in parts))
                    if label not in suppressed_pairs:
                        suppressed_pairs.append(label)
        if suppressed_pairs:
            suppressed_hint = f"暂禁配方：{'、'.join(suppressed_pairs)}（拖拽阶段未生效，背包变化前勿重复派发）。"
            if len((prefix + suppressed_hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                prefix += suppressed_hint
        context = fields.get("context") or fields.get("context_patch") or {}
        if (snapshot.page == "SHOP" and set(snapshot.allowed) <= {"b", "rf"} and snapshot.occupied is not None):
            hint = "商店快查，阵容仅供参考。选有目标刷新或单笔购买，需核盘或整备返回空 ops。"
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 8000:
                prefix += hint
        if context.get("eco"):
            hint = ("eco.targets为[角色,还缺一星卡数,补二星购卡总价,留够购卡钱后最多付费刷数]，null未知或不足。"
                    "split是卖出会拆对的格位。先比现货、补人、搜牌，优先兑现对子。"
                    + ("已满级，无需保留升级金。" if snapshot.level == 10 else "升一级按每次4经验估算。")
                    + "预算跨轮累计，止血可调整。")
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 8000:
                prefix += hint
        remaining = context.get("plans_left")
        if not fields.get("delta") and scene in ("prep_plan", "shop_decision") and type(remaining) is int:
            hint = f"本节点含本轮剩{remaining}份计划，搜牌用带目标的有界刷新，预留整备与出战计划。"
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                prefix += hint
        if scene == "choice_pick" and snapshot.choice_kind == "遭遇节点":
            hint = "按可见难度、最近血量变化和阵容评估风险，勿把遭遇编号或选择序号当成已核实的难度。"
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 8000:
                prefix += hint
        if scene == "choice_pick" and snapshot.choice_kind in ("请选择投资策略", "投资策略"):
            hint = ("限时工具须核对可复制费用、空备席、剩余次数及本轮能否兑现；未确认时比较直接增益。"
                    "summary.field列为位置、角色、星级、装备数。按最近确认的在场角色和装备核对各项触发条件。"
                    "专属效果须有受益者或可行转型，"
                    "缺少证据时勿当作即时战力。比较全队收益、可用装备与当前生存风险。")
            if len((prefix + hint + observation + data).encode("utf-16-le")) <= 8000:
                prefix += hint
        if scene == "prep_plan":
            extra_hints = []
            full = not fields.get("delta")
            lineup_changed = full or bool({"pieces", "piece_patch", "capacity", "empty"} & fields.keys())
            if full and snapshot.stage in ("1-9", "2-7", "3-7"):
                extra_hints.append("当前为首领战，务必满编出战并优先合成可用装备。")
            if (lineup_changed and "fight" in fields.get("allowed", ())
                    and snapshot.capacity and snapshot.capacity[0] < snapshot.capacity[1]
                    and any(p.slot.startswith("B") for p in snapshot.pieces)):
                extra_hints.append(
                    f"当前上场人数未满({snapshot.capacity[0]}/{snapshot.capacity[1]})，备席有角色，勿缺编出战。"
                )
            if (full and "mv" in snapshot.allowed and snapshot.capacity
                    and any(p.slot.startswith("B") for p in snapshot.pieces)):
                extra_hints.append(placement_hint(snapshot))
            if context.get("replan"):
                extra_hints.append("replan 为上轮中断信息，结合新盘面延续目标，不重放旧输入。")
            if snapshot.stage == "3-7" and (full or context.get("replan")):
                extra_hints.append("终战不为利息留金。先比较现货、升星、补人、装备与有目标搜牌；若允许rf，评估免费刷新并留足补齐缺张的钱。")
            hp_delta = context.get("hp_delta")
            if ((isinstance(hp_delta, dict) and isinstance(hp_delta.get("delta"), int) and hp_delta["delta"] <= -20)
                    or ("hp" in fields and isinstance(snapshot.hp, int) and snapshot.hp <= 40)):
                extra_hints.append("近期掉血较重或生命偏低，优先止血，避免继续囤金。")
            if lineup_changed and "s" in snapshot.allowed and any(p.slot.startswith("B") and p.sale for p in snapshot.pieces):
                extra_hints.append("卖卡前比较该卡能否补下一档羁绊或提供续航，核算卖后能兑现的提升。")
                extra_hints.append('s的值为备席编号整数，如{"s":4}，不要写成数组或槽名。')
            if ((full or "exp" in fields) and context and "xp" in snapshot.allowed and snapshot.exp and snapshot.xp_cost
                    and 0 <= snapshot.exp[0] < snapshot.exp[1]):
                extra_hints.append(f"距升级差{snapshot.exp[1] - snapshot.exp[0]}经验，每次报价{snapshot.xp_cost}金，按实际经验收益核算。")
            if full and "fight" in snapshot.allowed and (context or snapshot.hp is not None and snapshot.hp <= 40):
                extra_hints.append(
                    f"本轮生命{snapshot.hp if snapshot.hp is not None else '未知'}，余额{snapshot.gold if snapshot.gold is not None else '未知'}。"
                    "出战前结合近期净掉血复核上一阵容，算清本轮能否升人口并补人，比较搜牌合星、补羁绊、换人及装备收益。"
                    "满编不代表战力足够。生命紧张时先评估本战可兑现的提升，再定留金。"
                )
            for hint in extra_hints:
                if len((prefix + hint + observation + data).encode("utf-16-le")) <= 2 * 4000:
                    prefix += hint
        prompt = prefix + observation + data
    if len(prompt.encode("utf-16-le")) > 8000:
        raise AdvisorError("盘面超出提示长度限制")
    return dict(kind="advise", protocol="v4", req_id=uuid4().hex, scene=scene, turn=turn,
                session_epoch=epoch, timeout_sec=timeout, rotate_session=False,
                prompt=prompt, image_b64=image_b64,
                state={"allowed": (state or {}).get("allowed", list(snapshot.allowed))})


def _number(n, high, low=1):
    return type(n) is int and low <= n <= high


def _slot(s):
    return isinstance(s, str) and bool(re.fullmatch(r"[FRB](?:[1-9]|1[0-9])", s))


def _name(s):
    return isinstance(s, str) and 0 < len(s) <= 48 and s.isprintable()


def valid_arg(code, arg):
    if code in ("fight", "skip"):
        return arg is True
    if code in ("s", "b", "xp", "pick"):
        return _number(arg, {"s": 19, "b": 5, "xp": 10, "pick": 16}[code])
    if code == "reroll":
        return arg in ("left", "right", "all")
    if not isinstance(arg, list):
        return False
    if code in ("mv", "swap"):
        return len(arg) == 2 and all(map(_slot, arg)) and arg[0] != arg[1]
    if code == "rf":
        return 1 <= len(arg) <= 17 and _number(arg[0], 30) and all(map(_name, arg[1:]))
    if code in ("eq", "craft", "use"):
        if code == "use" and len(arg) == 2 and arg[0] == "冶金炉":
            return _name(arg[1]) and not _slot(arg[1]) and arg[1] not in TOOLS
        return (len(arg) == (3 if code == "craft" else 2) and _slot(arg[-1])
                and all(map(_name, arg[:-1])) and (code != "use" or arg[0] in TOOLS))
    return False


FORMAT_REASONS = {
    "json": "无法解析为单个 JSON 对象，请检查双引号、括号和逗号，勿附说明",
    "turn": "t 必须为本轮整数编号", "fields": "顶层必须且只能有 t,ms,rg,ops",
    "ms": "ms 必须是 0 到 999 的整数", "rg": "rg 必须是 0 到 999 的整数",
    "ops": "ops 必须为至多 32 项的数组", "entry": "每项必须是只含一个动作的对象",
    "unavailable": "动作不在 allowed 内", "duplicate": "买卖列或升级动作重复",
    "terminal": "刷新与出战只能选一个且只写一次", "exclusive": "选取、重选或跳过必须单独下发",
    "craft_target": "craft 缺少第3项目标格位。必须写成 [材料甲,材料乙,目标格位]，先买再合成，刷新或出战置尾",
    "craft": "craft 须为 [材料甲,材料乙,目标格位]，材料名和格位均为字符串",
    "eq": "eq 须为 [装备名,目标格位]", "use": "use 须为 [工具名,目标格位]，冶金炉指定唯一物品名",
    "mv": "mv 须为两个不同格位组成的数组", "swap": "swap 须为两个不同格位组成的数组",
    "b": "b 须为商店原列号整数 1 到 5", "s": "s 须为备席编号整数，不要用数组或槽名",
    "xp": "xp 须为目标等级整数 1 到 10", "rf": "rf 须为数组，首项为 1 到 30 的整数，后接至多 16 个目标名",
    "fight": "fight 的值须为 true", "skip": "skip 的值须为 true",
    "pick": "pick 须为选项序号整数 1 到 16", "reroll": "reroll 仅允许 left、right 或 all",
}


def format_error(issue):
    # Only local wording enters the correction prompt.
    if not isinstance(issue, str) or not re.fullmatch(r"[a-z_]{1,20}(?::[0-9]{1,2})?", issue):
        raise AdvisorError("无效的协议错误标记")
    code, _, index = issue.partition(":")
    if code not in FORMAT_REASONS or (index and int(index) >= 32):
        raise AdvisorError("未知协议错误或动作序号越界")
    return InvalidPlan(f"ops[{index}]" if index else "decision", FORMAT_REASONS[code])


def parse_decision(value: object, snapshot: Snapshot, turn: int) -> Advice:
    if not isinstance(value, dict) or value.keys() != {"t", "ms", "rg", "ops"}:
        raise InvalidPlan("decision", "必须只含 t,ms,rg,ops")
    if type(value["t"]) is not int or value["t"] != turn:
        raise StalePlan("已丢弃回合不匹配的建议")
    ms, rg, raw = value["ms"], value["rg"], value["ops"]
    for field, n in (("ms", ms), ("rg", rg)):
        if not _number(n, 999, 0):
            raise InvalidPlan(field, "须为 0 到 999 的整数")
    if not isinstance(raw, list) or len(raw) > 32:
        raise InvalidPlan("ops", "须为至多 32 项的数组")
    ops = []
    for index, entry in enumerate(raw):
        field = f"ops[{index}]"
        if not isinstance(entry, dict) or len(entry) != 1:
            raise InvalidPlan(field, "每项须为单一动作")
        code, arg = next(iter(entry.items()))
        if code == "s" and code in snapshot.allowed and not valid_arg(code, arg):
            raise InvalidPlan(field, 's 须为整数备席编号，如{"s":4}，不要使用数组或槽名')
        if code not in snapshot.allowed:
            raise InvalidPlan(field, FORMAT_REASONS["unavailable"])
        if not valid_arg(code, arg):
            key = "craft_target" if code == "craft" and isinstance(arg, list) and len(arg) == 2 else code
            raise InvalidPlan(field, FORMAT_REASONS.get(key, "参数错误"))
        op = Op(code, tuple(arg) if isinstance(arg, list) else arg)
        if code == "pick" and arg > len(snapshot.choices):
            raise InvalidPlan(field, "选项不存在")
        if code == "reroll" and arg not in snapshot.rerolls:
            raise InvalidPlan(field, "该方向不能免费重选")
        if op in ops and code in ("b", "s"):
            raise InvalidPlan(field, "重复槽位")
        ops.append(op)
    if sum(PHASE[o.code] == 5 for o in ops) > 1 or sum(o.code == "xp" for o in ops) > 1:
        raise InvalidPlan("ops", "只能有一个终结动作和一个升级目标")
    if len(ops) > 1 and any(o.code in ("pick", "reroll", "skip") for o in ops):
        raise InvalidPlan("ops", "选项、重选或跳过必须单独下发")
    ops.sort(key=lambda o: (PHASE[o.code], -o.arg if o.code == "s" else 0))
    plan = Advice(ms, rg, tuple(ops))
    prices = {card.column: card.cost for card in snapshot.shop or ()}
    if any(c not in prices for c in plan.columns):
        raise InvalidPlan("b", "商品列不可见")
    cost = sum(prices[c] for c in plan.columns)
    if cost > ms or (not any(o.code == "s" for o in ops) and cost
                     and (snapshot.gold is None or snapshot.gold - cost < rg)):
        raise InvalidPlan("ms/rg", "买牌超出支出上限或保留金币不足")
    return plan
