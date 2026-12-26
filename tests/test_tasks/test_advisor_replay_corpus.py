"""V4 感知识别与执行可靠性专项重构单元测试与 R9 离线回放验证。"""

from dataclasses import replace
from types import SimpleNamespace

import pytest

from tasks.weekly.currency_advisor import backend, edge_events
from tasks.weekly.currency_advisor.executor import Wait, _observe
from tasks.weekly.currency_advisor.observation import (
    UNKNOWN,
    PartialObservation,
    ShopSlotState,
    known,
    receipt_projection,
    unknown,
)
from tasks.weekly.currency_advisor.protocol import Op
from tasks.weekly.currency_advisor.receipt_reader import verify_scoped_shop_receipt
from tasks.weekly.currency_advisor.snapshot import Card, Piece, Snapshot


def test_field_value_distinguishes_unknown_from_empty():
    u = unknown("ocr_conflict")
    e = known(())
    z = known(0)
    assert u.is_unknown and not u.is_known and u.value is UNKNOWN and not u.value
    assert e.is_known and e.value == ()
    assert z.is_known and z.value == 0


def test_impact_scope_projection_ignores_unrelated_flicker():
    # xp 回执忽略 hp / traits / enemy_affixes / 无关角色装备抖动。
    op_xp = Op("xp", 8)
    s1 = Snapshot("2-4", 35, 81, 7, (44, 52), (7, 7), (), None, None, traits=("欢愉",), enemy_affixes=("词缀A",), page="BOARD", xp_cost=4)
    s2 = replace(s1, hp=None, traits=("守护",), enemy_affixes=())
    assert receipt_projection(op_xp, {}, s1) == receipt_projection(op_xp, {}, s2)
    # 关键字段（gold / exp）变化必须改变投影。
    assert receipt_projection(op_xp, {}, s1) != receipt_projection(op_xp, {}, replace(s1, gold=31))

    # eq 回执仅关注目标角色与背包，忽略其他槽位和血量。
    p_f1 = Piece("F1", "托帕&账账", 3, 2, "FR", portrait="aa" * 32)
    p_f4 = Piece("F4", "砂金", 1, 0, "FR", portrait="bb" * 32)
    eq1 = replace(s1, inventory=("轮滑鞋",), pieces=(p_f1, p_f4))
    eq2 = replace(eq1, hp=None, pieces=(p_f1, replace(p_f4, gear=None)))
    assert receipt_projection(Op("eq", ("轮滑鞋", "F1")), {}, eq1) == receipt_projection(Op("eq", ("轮滑鞋", "F1")), {}, eq2)
    assert receipt_projection(Op("eq", ("轮滑鞋", "F1")), {}, eq1) != receipt_projection(
        Op("eq", ("轮滑鞋", "F1")), {}, replace(eq1, pieces=(replace(p_f1, gear=3), p_f4))
    )


def test_scoped_shop_buy_and_refresh_tolerate_unrelated_unknown_col():
    before_b = {
        "page": "SHOP",
        "stage": "2-5",
        "gold": 31,
        "level": 8,
        "exp": [9, 72],
        "shop": [
            {"column": 2, "name": "乱破", "cost": 3, "stars": 1},
            {"column": 3, "name": "符玄", "cost": 3, "stars": 1},
            {"column": 4, "name": "符玄", "cost": 3, "stars": 1},
            {"column": 5, "name": "知更鸟", "cost": 2, "stars": 1},
        ],
        "sold_out": [1],
        "empty": ["B8", "B9"],
    }
    snap_ok = Snapshot(
        "2-5", 28, None, 8, (9, 72), None, None,
        (Card(4, "符玄", 3, 1), Card(5, "知更鸟", 2, 1)), 2,
        empty=("B8", "B9"), page="SHOP", sold_out=(1, 3), allowed=(),
    )
    slots_col2_unknown = (
        ShopSlotState(1, "empty"),
        ShopSlotState(2, "unknown", None, "price_ocr_conflict"),
        ShopSlotState(3, "empty"),
        ShopSlotState(4, "card", Card(4, "符玄", 3, 1)),
        ShopSlotState(5, "card", Card(5, "知更鸟", 2, 1)),
    )
    obs_ok = PartialObservation(snap_ok, frozenset({"hp", "shop_col:2"}), slots_col2_unknown, tier=1)
    assert verify_scoped_shop_receipt(Op("b", 3), before_b, obs_ok) == "verified"

    # 目标列 unknown 必须拒绝。
    slots_target_unknown = tuple(ShopSlotState(3, "unknown") if s.column == 3 else s for s in slots_col2_unknown)
    assert verify_scoped_shop_receipt(
        Op("b", 3), before_b, replace(obs_ok, shop_slots=slots_target_unknown, unknown_fields=frozenset({"shop_col:3"}))
    ) == "unknown"

    # 金额不符必须拒绝。
    assert verify_scoped_shop_receipt(
        Op("b", 3), before_b, replace(obs_ok, snapshot=replace(snap_ok, gold=29))
    ) == "unknown"

    # 非目标原商品变空（可能误买）必须拒绝。
    slots_col4_empty = tuple(ShopSlotState(4, "empty") if s.column == 4 else s for s in slots_col2_unknown)
    assert verify_scoped_shop_receipt(
        Op("b", 3), before_b, replace(obs_ok, shop_slots=slots_col4_empty)
    ) == "unknown"

    # 刷新：1 列 unknown，其余 4 列可读且变化 + 扣费 2 金币 -> verified。
    before_rf = {
        "page": "SHOP",
        "stage": "2-7",
        "gold": 43,
        "refresh_cost": 2,
        "free_refreshes": 0,
        "shop": [
            {"column": 1, "name": "大黑塔", "cost": 2, "stars": 1},
            {"column": 2, "name": "镜流", "cost": 3, "stars": 1},
            {"column": 3, "name": "知更鸟", "cost": 2, "stars": 1},
            {"column": 4, "name": "乱破", "cost": 3, "stars": 1},
            {"column": 5, "name": "刻律德菈", "cost": 1, "stars": 1},
        ],
        "sold_out": [],
    }
    snap_rf = Snapshot(
        "2-7", 41, None, 8, (17, 72), None, None,
        (Card(1, "万敌", 2, 1), Card(2, "花火", 2, 1), Card(3, "真珠", 1, 1), Card(4, "爻光", 3, 1)), 2,
        page="SHOP", allowed=(),
    )
    slots_rf = (
        ShopSlotState(1, "card", Card(1, "万敌", 2, 1)),
        ShopSlotState(2, "card", Card(2, "花火", 2, 1)),
        ShopSlotState(3, "card", Card(3, "真珠", 1, 1)),
        ShopSlotState(4, "card", Card(4, "爻光", 3, 1)),
        ShopSlotState(5, "unknown", None, "offer_unreadable"),
    )
    obs_rf = PartialObservation(snap_rf, frozenset({"shop_col:5"}), slots_rf, tier=1)
    assert verify_scoped_shop_receipt(Op("rf", (7,)), before_rf, obs_rf) == "verified"
    assert verify_scoped_shop_receipt(
        Op("rf", (7,)), before_rf, replace(obs_rf, snapshot=replace(snap_rf, gold=43))
    ) == "unknown"


def test_r9s_special_crate_inplace_replacement_receipt():
    before = {
        "page": "SHOP",
        "stage": "2-7",
        "gold": 42,
        "level": 8,
        "exp": [20, 72],
        "shop": [
            {"column": 1, "name": "万敌", "cost": 2, "stars": 1},
            {"column": 2, "name": "花火", "cost": 2, "stars": 1},
            {"column": 3, "name": "真珠", "cost": 1, "stars": 1},
            {"column": 5, "name": "阿哈·简易武装箱", "cost": 6, "stars": 1},
        ],
        "sold_out": [4],
        "empty": ["B4", "B8", "B9"],
    }
    after = Snapshot(
        "2-7", 36, None, 8, (20, 72), None, None,
        (Card(1, "万敌", 2, 1), Card(2, "花火", 2, 1), Card(3, "真珠", 1, 1), Card(5, "知更鸟", 2, 1)), 2,
        empty=("B8", "B9"), page="SHOP", sold_out=(4,),
    )
    assert backend.economic_receipt(Op("b", 5), before, after) == "verified"
    # 负样本：金额错误、备席空位未减 1、第 5 列未变化、普通角色均须返回 unknown。
    assert backend.economic_receipt(Op("b", 5), before, replace(after, gold=37)) == "unknown"
    assert backend.economic_receipt(Op("b", 5), before, replace(after, empty=("B4", "B8", "B9"))) == "unknown"
    assert backend.economic_receipt(
        Op("b", 5), before, replace(after, shop=(*after.shop[:3], Card(5, "阿哈·简易武装箱", 6, 1)))
    ) == "unknown"
    regular_before = {**before, "shop": [*before["shop"][:3], {"column": 5, "name": "飞霄", "cost": 6, "stars": 1}]}
    assert backend.economic_receipt(Op("b", 5), regular_before, after) == "unknown"


def test_observe_converges_via_receipt_reader_despite_unrelated_hp_flicker():
    before = {
        "page": "BOARD",
        "stage": "2-4",
        "gold": 39,
        "level": 7,
        "exp": [40, 52],
        "xp_cost": 4,
    }
    f1 = Snapshot("2-4", 35, 81, 7, (44, 52), (7, 7), (), None, None, page="BOARD", xp_cost=4)
    f2 = replace(f1, hp=None)

    class ScopedGame:
        def __init__(self):
            self.idx = 0

        def read(self):
            raise AssertionError("ReceiptReader path should bypass 3-frame read()")

        def read_receipt(self, op, obs_before):
            self.idx += 1
            snap = f1 if self.idx == 1 else f2
            return PartialObservation(snap, frozenset({"hp"}) if snap.hp is None else frozenset(), tier=1)

        def verify(self, op, obs_before, obs_after):
            return backend.economic_receipt(op, obs_before, obs_after)

    events = []
    status, _ = _observe(
        ScopedGame(),
        Op("xp", 8),
        before,
        lambda: None,
        Wait(0, 0, 4),
        emit=lambda ev, **kw: events.append((ev, kw)),
    )
    assert status == "verified"
    assert any(ev == "receipt" and kw.get("tier") == 2 for ev, kw in events)
