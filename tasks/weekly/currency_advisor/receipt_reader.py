"""动作回执专用单帧读取路径与商店局部容错核验。

与决策快照读取路径（EdgeReader 3 帧全量严格模式）解耦：
- 回执轮询仅抓单帧，避免 3× 冗余整屏 OCR；
- 商店回执允许无关商品列处于 unknown（但绝不将其视为空列或用于决策）；
- 所有关键证据（同节点、精确扣费、目标列变化、其余列未被误买/变化）仍严格核验。
"""

from collections import Counter
from hashlib import blake2s

from .. import currency_wars_ui as ui
from . import UnstableFrame
from .observation import PartialObservation, ShopSlotState
from .ports import Outcome
from .protocol import Op
from .snapshot import Card, Snapshot
from .perception import normalize_name


def _frame_digest(frame) -> str:
    image = getattr(frame, "image", None)
    if image is None or not hasattr(image, "tobytes"):
        return ""
    return blake2s(image.tobytes(), digest_size=12).hexdigest()


def inspect_shop_slots(frame) -> tuple[ShopSlotState, ...]:
    """逐列独立读取 5 个商店槽位，明确区分 card / empty / unknown。"""
    offers_by_col = {o.column + 1: o for o in frame.offers}
    slots = []
    for idx in range(5):
        col = idx + 1
        offer = offers_by_col.get(col)
        if offer is not None:
            card = Card(col, normalize_name(offer.name), offer.cost, offer.stars)
            slots.append(ShopSlotState(col, "card", card))
        elif frame.shop_slot_empty(idx):
            slots.append(ShopSlotState(col, "empty", None))
        else:
            slots.append(ShopSlotState(col, "unknown", None, reason="offer_unreadable"))
    return tuple(slots)


def _unknown_fields_for(state: Snapshot, shop_slots: tuple[ShopSlotState, ...] = ()) -> frozenset[str]:
    unknowns: set[str] = set()
    if state.hp is None:
        unknowns.add("hp")
    if state.page == "SHOP":
        for slot in shop_slots:
            if slot.status == "unknown":
                unknowns.add(f"shop_col:{slot.column}")
    for piece in state.pieces:
        if piece.gear is None:
            unknowns.add(f"slot:{piece.slot}:gear")
    return frozenset(unknowns)


def _build_partial_shop_snapshot(frame, before: dict, shop_slots: tuple[ShopSlotState, ...]) -> Snapshot:
    """在 SHOP 回执读取遇到单列 OCR 异常时构造只读局部快照（allowed 始终为空）。"""
    import re

    cards = tuple(slot.card for slot in shop_slots if slot.status == "card" and slot.card is not None)
    sold = tuple(slot.column for slot in shop_slots if slot.status == "empty")
    empty = tuple(
        f"B{s.index + 1}"
        for s in frame.bench_slots()
        if not s.occupied and not s.blocked and s.point not in getattr(frame, "locked_bench_slots", ())
    )
    counts = {
        int(m[1])
        for label in frame.texts(ui.SHOP_REFRESH)
        if (m := re.fullmatch(r"免费刷新[（(]?(\d{1,2})次?[)）]?", label.text))
    }
    refresh_cost = frame.shop_refresh_price
    free = getattr(frame, "shop_free_refreshes", next(iter(counts)) if len(counts) == 1 else None)
    if free is None and refresh_cost and refresh_cost > 0:
        free = 0
    return Snapshot(
        stage=frame.stage,
        gold=frame.gold,
        hp=None,  # 商店遮挡棋盘生命值，与完整快照一致。
        level=frame.level,
        exp=frame.experience,
        capacity=frame.capacity,
        occupied=None,
        shop=cards,
        refresh_cost=refresh_cost,
        pieces=(),
        empty=empty,
        traits=getattr(frame, "board_traits", ()),
        free_refreshes=free,
        page="SHOP",
        shop_version="",
        allowed=(),
        sold_out=sold,
    )


def read_partial_frame(frame, op: Op, before: dict, roster=None) -> PartialObservation:
    """单帧回执读取：优先走完整 read_visible；仅在 SHOP 局部列不可读时降级为局部观察。"""
    from .adapter import read_visible

    digest = _frame_digest(frame)
    try:
        state = read_visible(frame, roster)
    except UnstableFrame:
        if (
            op.code in ("b", "rf")
            and before.get("page") == "SHOP"
            and frame.page == ui.Page.SHOP
            and frame.stage == before.get("stage")
            and frame.gold is not None
            and not frame.shop_auto_refreshing
        ):
            shop_slots = inspect_shop_slots(frame)
            if any(slot.status == "unknown" for slot in shop_slots):
                partial = _build_partial_shop_snapshot(frame, before, shop_slots)
                return PartialObservation(
                    snapshot=partial,
                    unknown_fields=_unknown_fields_for(partial, shop_slots),
                    shop_slots=shop_slots,
                    frame_digest=digest,
                    tier=1,
                )
        raise

    shop_slots = inspect_shop_slots(frame) if frame.page == ui.Page.SHOP else ()
    return PartialObservation(
        snapshot=state,
        unknown_fields=_unknown_fields_for(state, shop_slots),
        equipment_refused=(op.code == "eq" and state.page == "BOARD"
                           and hasattr(frame, "equipment_refused") and frame.equipment_refused()),
        shop_slots=shop_slots,
        frame_digest=digest,
        tier=1,
    )


def verify_scoped_shop_receipt(op: Op, before: dict, obs: PartialObservation) -> Outcome | None:
    """在 SHOP 局部列为 unknown 时，按动作影响范围严格核验 b / rf 回执。

    非适用场景返回 None，由调用方继续使用标准 verify()。
    """
    if op.code not in ("b", "rf") or before.get("page") != "SHOP":
        return None
    if not obs.shop_slots or not obs.has_unknown_shop_columns():
        return None
    after = obs.snapshot
    if (after.stage != before.get("stage") or after.page != "SHOP"
            or after.gold is None or before.get("gold") is None):
        return "unknown"

    spent = before["gold"] - after.gold
    slots_by_col = {slot.column: slot for slot in obs.shop_slots}
    if len(slots_by_col) != 5:
        return "unknown"

    if op.code == "b":
        col = op.arg
        old_cards = {c["column"]: (c["name"], c["cost"], c["stars"]) for c in before.get("shop") or ()}
        old_sold = set(before.get("sold_out") or ())
        bought = old_cards.get(col)
        target = slots_by_col.get(col)
        if bought is None or target is None or spent != bought[1] or target.status == "unknown":
            return "unknown"

        # 所有非目标列必须满足：原售空仍为空；原商品不可变为空，且若可读则必须与原商品完全一致。
        for other_col in range(1, 6):
            if other_col == col:
                continue
            slot = slots_by_col[other_col]
            if other_col in old_sold:
                if slot.status != "empty":
                    return "unknown"
            elif other_col in old_cards:
                if slot.status == "empty":
                    return "unknown"
                if slot.status == "card":
                    if slot.card is None or (slot.card.name, slot.card.cost, slot.card.stars) != old_cards[other_col]:
                        return "unknown"

        if target.status == "empty":
            return "verified"

        # 特殊商店物品（如阿哈·简易武装箱）购买后可能原地刷新该列并占用 1 个备席空位。
        from .edge_perception import _is_shop_special_item

        if not _is_shop_special_item(bought[0]) or target.card is None:
            return "unknown"
        replaced = (target.card.name, target.card.cost, target.card.stars)
        before_empty = set(before.get("empty") or ())
        after_empty = set(after.empty)
        if (replaced != bought and before_empty
                and after_empty < before_empty
                and len(before_empty) - len(after_empty) == 1):
            return "verified"
        return "unknown"

    # op.code == "rf"
    if spent != before.get("refresh_cost"):
        return "unknown"
    if spent == 0:
        old_free = before.get("free_refreshes")
        if not old_free or after.free_refreshes is None or old_free - after.free_refreshes != 1:
            return "unknown"

    old_cards = {c["column"]: (c["name"], c["cost"], c["stars"]) for c in before.get("shop") or ()}
    old_sold = set(before.get("sold_out") or ())
    confirmed_cards = [slot for slot in obs.shop_slots if slot.status == "card" and slot.card is not None]
    if len(confirmed_cards) < 3:
        return "unknown"
    # 原先售空列在刷新后不得仍为空（若可读）。
    if any(slots_by_col[c].status == "empty" for c in old_sold if c in slots_by_col):
        return "unknown"
    changed = any(
        old_cards.get(slot.column) != (slot.card.name, slot.card.cost, slot.card.stars)
        for slot in confirmed_cards
    )
    return "verified" if changed else "unknown"
