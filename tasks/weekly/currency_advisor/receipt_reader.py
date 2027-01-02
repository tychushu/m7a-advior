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
        free_label=refresh_cost == 0 and free is None and getattr(frame, "free_label", False) is True,
        page="SHOP",
        shop_version="",
        allowed=(),
        sold_out=sold,
    )


def reward_notice(frame, op):
    # 仅记录同帧提示，不将原始 OCR 或孤立的金额当成奖励。
    if op.code not in ("xp", "rf"):
        return ""
    labels = {label.text for label in getattr(frame, "labels", ())}
    if op.code == "xp" and "节节高升" in labels:
        return "level_bonus"
    if op.code == "rf" and {"二手市场", "30"} <= labels:
        return "" if "委托已完成" in labels else "secondhand_market"
    if op.code == "rf" and {"不死狼", "委托已完成", "12"} <= labels:
        return "refresh_commission"
    return ""


def _reward_bench_matches(before, obs):
    state = obs.snapshot
    if tuple(before["empty"]) != state.empty or obs.reward_bench is None:
        return False
    expected = {p["slot"]: p for p in before["pieces"]}
    bench = {s for s in expected if s.startswith("B")}
    # 刷新不操作角色。漏识姓名时也须直接核实每个备席的占用，不能由未读到空格反推。
    if set(obs.reward_bench) != bench or bench.intersection(state.empty):
        return False
    for p in state.pieces:
        old = expected.get(p.slot)
        if not old or (p.name, p.stars, p.gear) != (old["name"], old["stars"], old["gear"]):
            return False
    return True


def verify_reward_receipt(op, before, obs):
    """仅对明确的额外收入复核。依据见 tools/currency_advisor/README.md 的伴随奖励回执。"""
    state = obs.snapshot
    if (not obs.reward_notice or not before.get("stage") or state.stage != before["stage"]
            or state.page != before["page"] or state.gold is None or before.get("gold") is None
            or not state.level or not before.get("level") or not state.exp or not before.get("exp")):
        return False
    spent = before["gold"] - state.gold
    if op.code == "xp" and state.page == "BOARD" and obs.reward_notice == "level_bonus":
        cap = before.get("capacity")
        return bool(cap and before.get("xp_cost") and 0 < spent == before["xp_cost"] - 1
                    and state.xp_cost == before["xp_cost"] and state.level == before["level"] + 1
                    and state.level <= op.arg and state.capacity == (cap[0], cap[1] + 1)
                    and 0 <= state.exp[0] < before["exp"][0] < before["exp"][1] and state.exp[1] > 0)
    reward = {"refresh_commission": 12, "secondhand_market": 30}.get(obs.reward_notice)
    if op.code != "rf" or state.page != "SHOP" or reward is None:
        return False
    old = {c["column"]: c["name"] for c in before.get("shop") or ()}
    new = {c.column: c.name for c in state.shop or ()}
    # 只接受五列全部换名、报价未变、备席空格和可见角色一致的付费刷新。缺失卡面不补写。
    return bool(state.refresh_cost and state.refresh_cost > 0 and state.refresh_cost == before.get("refresh_cost")
                and before["gold"] >= state.refresh_cost and spent == state.refresh_cost - reward and before.get("free_refreshes") == state.free_refreshes == 0
                and before["level"] == state.level and tuple(before["exp"]) == state.exp
                and not obs.has_unknown_shop_columns() and not state.sold_out and not before.get("sold_out")
                and old.keys() == new.keys() == set(range(1, 6)) and all(new[i] and new[i] != old[i] for i in old)
                and _reward_bench_matches(before, obs))


def _visible_bench(frame):
    slots = frame.bench_slots()
    if (slots and not any(s.blocked or s.point in getattr(frame, "locked_bench_slots", ()) for s in slots)):
        return tuple(f"B{s.index + 1}" for s in slots if s.occupied)
    return None


def free_label_receipt(before, obs):
    """无次数可递减时，要求独立的商店变化证据，完整和局部帧共用。"""
    if not obs or not obs.frame_digest or obs.reward_bench is None:
        return False
    state = obs.snapshot
    if (before.get("page") != "SHOP" or not before.get("stage") or state.page != "SHOP"
            or state.stage != before["stage"] or before.get("refresh_cost") != 0
            or before.get("free_refreshes") is not None or not before.get("free_label")
            or state.gold is None or state.gold != before.get("gold")
            or not state.level or state.level != before.get("level")
            or state.refresh_cost is None or state.refresh_cost < 0):
        return False
    if state.refresh_cost == 0:
        if not state.free_label and not (state.free_refreshes and state.free_refreshes > 0):
            return False
    elif state.free_refreshes != 0 or state.free_label:
        return False
    vacant = {s for s in before["empty"] if s.startswith("B")}
    if set(state.empty) != vacant or set(obs.reward_bench) != {f"B{i}" for i in range(1, 10)} - vacant:
        return False
    known = {p["slot"]: p for p in before.get("pieces", ())}
    for piece in state.pieces:
        old_piece = known.get(piece.slot)
        if old_piece and (piece.name, piece.stars) != (old_piece["name"], old_piece["stars"]):
            return False
    old = {c["column"]: c["name"] for c in before.get("shop") or ()}
    sold = set(before.get("sold_out", ()))
    if sold & old.keys() or sold | old.keys() != set(range(1, 6)):
        return False
    new = {c.column: c.name for c in state.shop or () if c.name}
    # 同名同列不算变化。旧售空列须重新上货，不能凭单列购买或 OCR 抖动确认。
    return (not state.sold_out and sold <= new.keys()
            and sum(old.get(i) != name for i, name in new.items() if 1 <= i <= 5) >= 3)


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
                    reward_bench=_visible_bench(frame) if op.code == "rf" else None,
                    unknown_fields=_unknown_fields_for(partial, shop_slots),
                    shop_slots=shop_slots,
                    frame_digest=digest,
                    tier=1,
                )
        raise

    shop_slots = inspect_shop_slots(frame) if frame.page == ui.Page.SHOP else ()
    notice = reward_notice(frame, op)
    bench = None
    if op.code == "rf" and state.page == "SHOP":
        bench = _visible_bench(frame)
    return PartialObservation(
        snapshot=state,
        unknown_fields=_unknown_fields_for(state, shop_slots),
        reward_notice=notice, reward_bench=bench,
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


def unchanged_paid_refresh(before, obs):
    """仅用于既有 unknown 刷新的独立恢复窗口。五列、余额、报价及备席均须重新核实。"""
    s = obs.snapshot
    if (not obs.frame_digest or obs.reward_notice or obs.reward_bench is None
            or s.page != "SHOP" or not s.stage or s.stage != before.get("stage")
            or not s.shop_version or not s.level or not s.exp or s.gold is None
            or not s.refresh_cost or not 0 < s.refresh_cost <= s.gold or s.free_refreshes != 0
            or s.sold_out or "rf" not in s.allowed or not s.shop or len(s.shop) != 5
            or [c.column for c in s.shop] != [1, 2, 3, 4, 5]
            or any(not c.name or not c.cost or not c.stars for c in s.shop)
            or len(obs.shop_slots) != 5 or any(slot.status != "card" or slot.card != c
                                              for slot, c in zip(obs.shop_slots, s.shop))):
        return False
    occupied = set(obs.reward_bench)
    if occupied & set(s.empty) or occupied | set(s.empty) != {f"B{i}" for i in range(1, 10)}:
        return False
    facts = s.facts()
    # 商店遮挡部分肖像，禁止据此新增/删除可见交易证据。重连后可见姓名不能冲突。
    old = {p["slot"]: p for p in before["pieces"]}
    for p in facts["pieces"]:
        if p["slot"] not in occupied:
            return False
        prior = old.get(p["slot"])
        if prior and any(prior[k] != p[k] for k in ("name", "stars", "gear")):
            return False
    return all(facts[k] == before.get(k) for k in (
        "page", "gold", "level", "exp", "shop", "shop_version", "sold_out", "empty",
        "refresh_cost", "free_refreshes"))
