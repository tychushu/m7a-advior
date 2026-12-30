"""字段级未知状态与动作影响范围定义。

严格区分「确认空值」与「未知/未读取」，并为每类交易提供仅包含受影响字段的回执投影，
避免无关字段（如血量、羁绊、词缀或无关商店列）抖动阻断已生效动作的双帧收敛。
"""

from dataclasses import dataclass
from typing import Any, Literal

from .protocol import Op
from .snapshot import Card, Snapshot


class _UnknownType:
    """表示字段读数未知的单例哨兵，绝不等同于 None / 0 / 空集合。"""

    def __repr__(self) -> str:
        return "UNKNOWN"

    def __bool__(self) -> bool:
        return False


UNKNOWN = _UnknownType()


@dataclass(frozen=True)
class FieldValue:
    status: Literal["known", "unknown"]
    value: Any = None
    reason: str = ""

    @property
    def is_known(self) -> bool:
        return self.status == "known"

    @property
    def is_unknown(self) -> bool:
        return self.status == "unknown"


def known(value: Any) -> FieldValue:
    return FieldValue("known", value, "")


def unknown(reason: str = "") -> FieldValue:
    return FieldValue("unknown", UNKNOWN, reason)


@dataclass(frozen=True)
class ShopSlotState:
    """商店单列状态：严格区分有卡（card）、确认售空（empty）与无法确认（unknown）。"""

    column: int
    status: Literal["card", "empty", "unknown"]
    card: Card | None = None
    reason: str = ""


@dataclass(frozen=True)
class PartialObservation:
    """回执路径专用局部观察结果；允许范围外字段处于 unknown 状态。"""

    snapshot: Snapshot
    unknown_fields: frozenset[str] = frozenset()
    shop_slots: tuple[ShopSlotState, ...] = ()
    frame_digest: str = ""
    tier: int = 1
    equipment_refused: bool = False
    reward_bench: tuple[str, ...] | None = None  # 奖励浮层出现时独立确认的备席占用
    reward_notice: str = ""  # 仅回执用，不继承至下一次操作

    def is_unknown(self, field_name: str) -> bool:
        return field_name in self.unknown_fields

    def has_unknown_shop_columns(self) -> bool:
        return any(name.startswith("shop_col:") for name in self.unknown_fields)

    def shop_slot(self, column: int) -> ShopSlotState | None:
        return next((slot for slot in self.shop_slots if slot.column == column), None)


@dataclass(frozen=True)
class ImpactScope:
    """声明单个动作回执必须核对与可安全忽略的字段集合。"""

    op_code: str
    required: tuple[str, ...]
    ignored: tuple[str, ...]


IMPACT_SCOPES: dict[str, ImpactScope] = {
    "xp": ImpactScope(
        "xp",
        required=("page", "stage", "gold", "level", "exp"),
        ignored=("hp", "traits", "pieces", "occupied", "inventory", "enemy_affixes", "empty", "shop"),
    ),
    "s": ImpactScope(
        "s",
        required=("page", "stage", "gold", "capacity", "slot_src"),
        ignored=("hp", "traits", "inventory", "enemy_affixes", "other_slots"),
    ),
    "b": ImpactScope(
        "b",
        required=("page", "stage", "gold", "shop_target", "shop_occupancy"),
        ignored=("hp", "traits", "exp", "enemy_affixes", "unrelated_shop_cols"),
    ),
    "rf": ImpactScope(
        "rf",
        required=("page", "stage", "gold", "free_refreshes", "shop_slots"),
        ignored=("hp", "traits", "pieces", "empty", "enemy_affixes"),
    ),
    "mv": ImpactScope(
        "mv",
        required=("page", "stage", "capacity", "slot_src", "slot_dst", "overlay"),
        ignored=("hp", "traits", "inventory", "enemy_affixes", "unrelated_slots"),
    ),
    "swap": ImpactScope(
        "swap",
        required=("page", "stage", "capacity", "slot_src", "slot_dst", "overlay"),
        ignored=("hp", "traits", "inventory", "enemy_affixes", "unrelated_slots"),
    ),
    "eq": ImpactScope(
        "eq",
        required=("page", "stage", "inventory", "slot_target"),
        ignored=("hp", "traits", "exp", "enemy_affixes", "other_slots"),
    ),
    "craft": ImpactScope(
        "craft",
        required=("page", "stage", "inventory", "slot_target"),
        ignored=("hp", "traits", "exp", "enemy_affixes", "other_slots"),
    ),
    "use": ImpactScope(
        "use",
        required=("page", "stage", "tools", "inventory", "slot_target"),
        ignored=("hp", "traits", "exp", "enemy_affixes", "other_slots"),
    ),
    "pick": ImpactScope(
        "pick",
        required=("page", "stage", "choices", "choice_kind", "choice_counts", "halo_target", "gold"),
        ignored=("hp", "traits", "enemy_affixes"),
    ),
    "reroll": ImpactScope(
        "reroll",
        required=("page", "stage", "choices", "choice_kind", "choice_counts", "halo_target", "gold"),
        ignored=("hp", "traits", "enemy_affixes"),
    ),
    "skip": ImpactScope(
        "skip",
        required=("page", "stage", "choices", "choice_kind", "choice_counts", "halo_target", "gold"),
        ignored=("hp", "traits", "enemy_affixes"),
    ),
    "fight": ImpactScope(
        "fight",
        required=("page", "stage", "choices", "choice_kind", "choice_counts", "halo_target", "gold"),
        ignored=("hp", "traits", "enemy_affixes"),
    ),
}


def _piece_key(state: Snapshot, slot: str) -> tuple | None:
    piece = next((p for p in state.pieces if p.slot == slot), None)
    if piece is None:
        return None
    return (piece.slot, piece.name, piece.stars, piece.gear, piece.portrait)


def _move_piece_key(state: Snapshot, slot: str) -> tuple | None:
    piece = next((p for p in state.pieces if p.slot == slot), None)
    if piece is None:
        return None
    return (piece.slot, piece.name, piece.stars, piece.portrait)


def _shop_slot_key(obs: PartialObservation | None, state: Snapshot, col: int) -> tuple:
    if obs is not None and obs.shop_slots:
        slot = obs.shop_slot(col)
        if slot is not None:
            card_key = (slot.card.name, slot.card.cost, slot.card.stars) if slot.card else None
            return (slot.column, slot.status, card_key)
    card = next((c for c in state.shop or () if c.column == col), None)
    if card is not None:
        return (col, "card", (card.name, card.cost, card.stars))
    if col in state.sold_out:
        return (col, "empty", None)
    return (col, "unknown", None)


def receipt_projection(op: Op, before: dict, obs: Snapshot | PartialObservation) -> tuple:
    """将观察结果投影到当前动作影响范围内的最小 hashable 证据元组。

    范围外字段（如血量、羁绊、词缀、无关槽位）发生 OCR 抖动时投影保持不变，
    不会打断双帧回执收敛；任何范围内字段变化都会立即改变投影。
    """
    partial = obs if isinstance(obs, PartialObservation) else None
    state = obs.snapshot if isinstance(obs, PartialObservation) else obs
    code = op.code
    base = (code, state.page, state.stage)

    if code == "xp":
        return (*base, state.gold, state.level, state.exp)

    if code == "s":
        src = f"B{op.arg}"
        return (*base, state.gold, state.capacity, src in state.empty, _piece_key(state, src))

    if code == "b":
        col = op.arg
        if state.page == "SHOP":
            slots_key = tuple(_shop_slot_key(partial, state, i) for i in range(1, 6))
            return (*base, state.gold, tuple(sorted(state.empty)), slots_key)
        return (*base, state.gold, state.level, state.exp, state.choice_kind, state.choices, state.allowed)

    if code == "rf":
        slots_key = tuple(_shop_slot_key(partial, state, i) for i in range(1, 6))
        return (*base, state.gold, state.refresh_cost, state.free_refreshes, slots_key)

    if code in ("eq", "craft"):
        target = op.arg[-1]
        inv = tuple(sorted(x for x in state.inventory if x not in dict(state.tools)))
        return (*base, inv, target in state.empty, _piece_key(state, target))

    if code == "use":
        args = tuple(op.arg)
        inv = tuple(sorted(x for x in state.inventory if x not in dict(state.tools)))
        tools = tuple(sorted(state.tools))
        details = tuple(sorted(state.tool_details))
        if args[0] == "冶金炉":
            return (*base, tools, details, inv)
        target = args[-1]
        bench_copies = tuple(sorted(p.slot for p in state.pieces if p.slot.startswith("B")))
        return (*base, tools, details, inv, target in state.empty, _piece_key(state, target), bench_copies)

    if code in ("mv", "swap"):
        src, dst = op.arg
        if state.page == "PREP_COLLAPSED":
            return (*base, state.gold, state.level, state.exp, state.occupied, state.empty, _piece_key(state, dst))
        if state.page == "RAIL_SHOP":
            return (*base, state.gold, state.level, state.exp, state.occupied, state.empty,
                    tuple(sorted((p.slot, p.name, p.stars, p.gear, p.cost, p.portrait) for p in state.pieces)))
        if state.choices or state.choice_kind:
            return (*base, state.gold, state.level, state.exp, state.choice_kind, state.choices,
                    state.occupied, state.empty, state.move_refused)
        # mv 装备图标计数随槽位/单帧抖动，身份由肖像、名字、星级及 empty/capacity 收敛
        return (*base, state.capacity, state.move_refused, src in state.empty, dst in state.empty,
                _move_piece_key(state, src), _move_piece_key(state, dst))

    # pick / reroll / skip / fight
    if code == "pick" and state.page == "TEA":
        return (*base, state.gold, state.choices, state.choice_counts, state.shop_version)
    return (*base, state.gold, state.choice_kind, state.choices, state.choice_counts,
            state.rerolls, state.halo_target, state.allowed, state.investment_results)
