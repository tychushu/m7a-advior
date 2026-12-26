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


def test_r9t_craft_dispatch_timeout_auto_reconciles_no_effect_and_preserves_lock_on_ambiguity(tmp_path):
    from tasks.weekly.currency_advisor import AdvisorError, DispatchTimeout
    from tasks.weekly.currency_advisor.executor import Executor
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.ports import Record
    from tasks.weekly.currency_advisor.snapshot import Piece as _Piece

    before_snap = Snapshot(
        "3-1", 32, 35, 8, (35, 72), (8, 8),
        (("front", 2, 1, 2), ("back", 2, 1, 0)), None, None,
        pieces=(
            _Piece("F2", "银狼LV.999", 1, 2, "FR", portrait="aa" * 32),
            _Piece("R2", "砂金", 1, 0, "R", portrait="bb" * 32),
        ),
        inventory=("折叠小刀", "光能电池", "未知成品", "未知成品", "未知成品", "冶金炉"),
        tools=(("冶金炉", 3),),
        recipes=(("光能电池", "折叠小刀", "战场进化手册"),),
        bag_space=7, page="BOARD", allowed=("craft", "eq", "fight"),
    )
    op = Op("craft", ("光能电池", "折叠小刀", "F2"))

    # Case 1: drag prompt times out with unchanged board -> auto-reconciles to no_effect, no lock!
    with Ledger(tmp_path / "l1", "scope") as db:
        events = []

        class UnchangedGame:
            def read(self):
                return before_snap

            def dispatch(self, _op, _before, _check):
                raise DispatchTimeout("未确认预期页面", stage="craft_drag_prompt", diagnostic="popup_absent")

            def verify(self, _op, _before, _after):
                return "unknown"

        ex = Executor(UnchangedGame(), db, "m1", lambda: None, wait=Wait(0, 0, 5),
                      emit=lambda ev, **kw: events.append((ev, kw)))
        res = ex._step(op, before_snap, 199, 0, 0)
        assert res.status == "no_effect"
        assert db.pending() is None
        rec = db.history("m1", "3-1")[-1]
        assert rec.status == "no_effect"
        assert rec.reason == "craft_drag_prompt:popup_absent"
        assert any(ev == "dispatch_timeout" and kw.get("substage") == "craft_drag_prompt" for ev, kw in events)

    # Case 2: confirm_produce timeout when bag already has product -> partial, no lock!
    partial_snap = replace(
        before_snap,
        inventory=("战场进化手册", "未知成品", "未知成品", "未知成品", "冶金炉"),
        bag_space=8,
    )
    with Ledger(tmp_path / "l2", "scope") as db:
        from tasks.weekly.currency_advisor import edge_items

        class PartialGame:
            def __init__(self):
                self.sent = False

            def read(self):
                return partial_snap if self.sent else before_snap

            def dispatch(self, _op, _before, _check):
                self.sent = True
                raise DispatchTimeout("未确认预期页面", stage="craft_confirm_produce", diagnostic="produce_timeout")

            def verify(self, _op, _before, _after):
                return edge_items.receipt(_op, _before, _after)

        ex = Executor(PartialGame(), db, "m1", lambda: None, wait=Wait(0, 0, 5))
        res = ex._step(op, before_snap, 200, 0, 0)
        assert res.status == "partial"
        assert db.pending() is None

    # Case 3 (NEGATIVE): gold changed / ambiguous state -> MUST stay unknown and preserve lock!
    ambiguous_snap = replace(before_snap, gold=31)
    with Ledger(tmp_path / "l3", "scope") as db:
        class AmbiguousGame:
            def __init__(self):
                self.sent = False

            def read(self):
                return ambiguous_snap if self.sent else before_snap

            def dispatch(self, _op, _before, _check):
                self.sent = True
                raise DispatchTimeout("未确认预期页面", stage="craft_drag_prompt", diagnostic="popup_unreadable")

            def verify(self, _op, _before, _after):
                return "unknown"

        ex = Executor(AmbiguousGame(), db, "m1", lambda: None, wait=Wait(0, 0, 5))
        with pytest.raises(AdvisorError):
            ex._step(op, before_snap, 201, 0, 0)
        pending = db.pending()
        assert pending is not None and pending.status == "unknown"
        assert pending.reason == "dispatch:craft_drag_prompt:popup_unreadable"

    # Case 4: _recover_one preserves dispatch substage in recover reason
    with Ledger(tmp_path / "l4", "scope") as db:
        from tasks.weekly.currency_advisor.executor import _recover_one

        tx = db.plan("m1", "3-1", 202, op.wire(), before_snap.facts())
        db.transition(tx, "attempted")
        db.transition(tx, "unknown", reason="dispatch:craft_drag_prompt:recipe_mismatch")

        class RecoverGame:
            def read(self):
                return before_snap

            def verify(self, _op, _before, _after):
                return "unknown"

        status = _recover_one(RecoverGame(), db, "m1", lambda: None, wait=Wait(0, 0, 5))
        assert status == "no_effect"
        assert db.history("m1", "3-1")[-1].reason == "recover:craft_drag_prompt:recipe_mismatch"


def test_r9t_cross_process_craft_suppression_and_negative_cases(tmp_path):
    from tasks.weekly.currency_advisor import InvalidPlan
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.planner import History, validate
    from tasks.weekly.currency_advisor.protocol import Advice

    f2 = Piece("F2", "银狼LV.999", 1, 2, "FR", portrait="aa" * 32)
    r2 = Piece("R2", "砂金", 1, 0, "R", portrait="bb" * 32)
    snap = Snapshot(
        "3-1", 32, 35, 8, (35, 72), (8, 8),
        (("front", 2, 1, 2), ("back", 2, 1, 0)), None, None,
        pieces=(f2, r2),
        inventory=("折叠小刀", "光能电池", "未知成品", "未知成品", "未知成品", "冶金炉"),
        tools=(("冶金炉", 3),),
        recipes=(("光能电池", "折叠小刀", "战场进化手册"),),
        bag_space=7, page="BOARD", allowed=("craft", "eq", "fight"),
    )
    ledger_dir = tmp_path / "ledger"
    with Ledger(ledger_dir, "scope") as db:
        tx = db.plan("m1", "3-1", 199, {"craft": ["光能电池", "折叠小刀", "F2"]}, snap.facts())
        db.transition(tx, "attempted")
        db.transition(tx, "no_effect", after=snap.facts(), reason="recover")  # legacy tx416 shape

    # Reopen Ledger to simulate a fresh process.
    with Ledger(ledger_dir, "scope") as db2:
        history = History.read(db2.history("m1", "3-1"))
        # Switching target slot F2 -> R2 MUST NOT bypass suppression!
        with pytest.raises(InvalidPlan) as exc_info:
            validate(Advice(0, 0, (Op("craft", ("光能电池", "折叠小刀", "R2")),)), snap, history)
        assert "craft_drag_prompt" in str(exc_info.value)

        # Negative 1: bag inventory changed (item added/reordered) -> suppression clears!
        reordered = replace(snap, inventory=("光能电池", "折叠小刀", "未知成品", "未知成品", "未知成品", "冶金炉"))
        assert validate(Advice(0, 0, (Op("craft", ("光能电池", "折叠小刀", "R2")),)), reordered, history)

        # Negative 2: earlier eq in same multi-op plan modifies bag -> craft NOT falsely blocked!
        with_extra = replace(
            snap,
            inventory=("折叠小刀", "光能电池", "轮滑鞋", "未知成品", "未知成品", "未知成品", "冶金炉"),
        )
        history_extra = History.read([
            replace(db2.history("m1", "3-1")[0], before=with_extra.facts(), after=with_extra.facts())
        ])
        assert validate(
            Advice(0, 0, (Op("eq", ("轮滑鞋", "R2")), Op("craft", ("光能电池", "折叠小刀", "R2")))),
            with_extra,
            history_extra,
        )

        # Negative 3: stage advances (3-1 -> 3-2) -> suppression clears!
        history_next_stage = History.read(db2.history("m1", "3-2"))
        assert validate(Advice(0, 0, (Op("craft", ("光能电池", "折叠小刀", "R2")),)), replace(snap, stage="3-2"), history_next_stage)

        # Negative 4: different recipe pair in same bag -> NOT suppressed!
        other_snap = replace(
            snap,
            inventory=("折叠小刀", "光能电池", "幸运星", "冶金炉"),
            recipes=(("光能电池", "折叠小刀", "战场进化手册"), ("光能电池", "幸运星", "冷笑话引擎")),
        )
        history_other = History.read([
            replace(db2.history("m1", "3-1")[0], before=other_snap.facts(), after=other_snap.facts())
        ])
        assert validate(Advice(0, 0, (Op("craft", ("光能电池", "幸运星", "R2")),)), other_snap, history_other)


def test_r9t_craft_diagnostics_classify_absent_unreadable_and_mismatch(monkeypatch):
    from tasks.weekly.currency_advisor import DispatchTimeout
    from tasks.weekly.currency_wars_ui import Equipment
    from tasks.weekly.currency_advisor import adapter, edge_items
    from tasks.weekly.currency_advisor.telemetry import Stats
    from tasks.weekly import currency_wars_ui as ui

    monkeypatch.setattr(adapter, "sleep", lambda *_: None)
    assert edge_items.classify_craft_prompt_timeout({"popup_seen": False, "popup_readable": False, "recipe_matched": False}) == "popup_absent"
    assert edge_items.classify_craft_prompt_timeout({"popup_seen": True, "popup_readable": False, "recipe_matched": False}) == "popup_unreadable"
    assert edge_items.classify_craft_prompt_timeout({"popup_seen": True, "popup_readable": True, "recipe_matched": False}) == "recipe_mismatch"

    before = Snapshot(
        "3-1", 32, 35, 8, (35, 72), (8, 8), (("front", 2, 1, 2),), None, None,
        pieces=(Piece("F2", "银狼LV.999", 1, 2, "FR", portrait="aa" * 32),),
        inventory=("折叠小刀", "光能电池"),
        recipes=(("光能电池", "折叠小刀", "战场进化手册"),),
        bag_space=10, page="BOARD", allowed=("craft",),
    )

    def make_board_frame(page=ui.Page.BOARD, prompt=None):
        return SimpleNamespace(
            image=SimpleNamespace(size=(1920, 1080)),
            page=page,
            stage="3-1",
            a820=True,
            inventory_craft_prompt=prompt,
            _inventory_column=lambda x: ((1844, 248), (1844, 325)) if x == 1844 else (),
            _equipment_icon=lambda x, y: "折叠小刀" if y == 248 else "光能电池",
        )

    for label, polled_frame, expected_diag in (
        ("absent", make_board_frame(ui.Page.BOARD, None), "popup_absent"),
        ("unreadable", make_board_frame(ui.Page.INVENTORY_CRAFT, ((1706, 404), (1821, 403), Equipment(None, ("光能电池", None)))), "popup_unreadable"),
        ("mismatch", make_board_frame(ui.Page.INVENTORY_CRAFT, ((1706, 404), (1821, 403), Equipment("连击星徽", ("折叠小刀", "蓝钻")))), "recipe_mismatch"),
    ):
        logs = []
        stats = Stats(logs.append)
        device = SimpleNamespace(drag=lambda *a, **kw: None, click=lambda *a, **kw: None)
        io = adapter.Interaction(device, lambda: polled_frame, SimpleNamespace(), lambda: None, emit=stats, operation="craft")
        io.ensure_target = lambda f, key, b: SimpleNamespace(point=(900, 400))
        with pytest.raises(DispatchTimeout) as exc_info:
            edge_items.send(Op("craft", ("光能电池", "折叠小刀", "F2")), before, make_board_frame(), io)
        assert exc_info.value.stage == "craft_drag_prompt", label
        assert exc_info.value.diagnostic == expected_diag, label
        assert exc_info.value.details["direction"] == "same_col_down", label
        assert exc_info.value.details["source_point"] == (1844, 248), label
        assert exc_info.value.details["dest_point"] == (1844, 325), label
        import json
        parsed = [json.loads(line) for line in logs]
        assert any(
            e["event"] == "craft_diag" and e.get("diagnosis") == expected_diag
            and e.get("direction") == "same_col_down"
            and e.get("src_x") == 1844 and e.get("src_y") == 248
            and e.get("dst_x") == 1844 and e.get("dst_y") == 325
            for e in parsed
        ), label


def test_r9t_runtime_filters_suppressed_craft_and_feeds_back_to_gemini(tmp_path):
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.protocol import request
    from tasks.weekly.currency_advisor.provider import LocalAdvisor

    f2 = Piece("F2", "银狼LV.999", 1, 2, "FR", portrait="aa" * 32)
    r2 = Piece("R2", "砂金", 1, 0, "R", portrait="bb" * 32)
    snap = Snapshot(
        "3-1", 32, 35, 8, (35, 72), (8, 8),
        (("front", 2, 1, 2), ("back", 2, 1, 0)), None, None,
        pieces=(f2, r2),
        inventory=("折叠小刀", "光能电池", "冶金炉"),
        tools=(("冶金炉", 3),),
        recipes=(("光能电池", "折叠小刀", "战场进化手册"),),
        bag_space=10, page="BOARD", allowed=("craft", "eq", "fight"),
    )
    seen = {}

    class SpyAdvisor(LocalAdvisor):
        def __init__(self):
            pass

        def decide(self, query):
            seen["snapshot"] = query.snapshot
            seen["receipts"] = query.receipts
            return {"t": query.turn, "ms": 0, "rg": 0, "ops": [{"fight": True}]}

    class DummyGame:
        def __init__(self):
            self.fought = False

        def read(self):
            return replace(snap, page="BATTLE") if self.fought else snap

        def dispatch(self, op, before, check):
            if op.code == "fight":
                self.fought = True
            return None

        def verify(self, op, before, after):
            return "verified" if op.code == "fight" and after.page == "BATTLE" else "unknown"

    class DummyControl:
        control_epoch = 1
        def checkpoint(self): pass
        def check_stop(self): pass
        def is_paused(self): return False

    with Ledger(tmp_path / "l_rt", "scope") as db:
        tx = db.plan("m1", "3-1", 199, {"craft": ["光能电池", "折叠小刀", "F2"]}, snap.facts())
        db.transition(tx, "attempted")
        db.transition(tx, "no_effect", after=snap.facts(), reason="craft_drag_prompt:popup_absent")
        rt = Runtime(DummyGame(), SpyAdvisor(), DummyControl(), db, "m1", wait=Wait(0, 0, 3))
        res = rt.step(expected_view=("BOARD", "3-1"))
        assert res.status == "verified"
        assert seen["snapshot"].recipes == ()
        assert "craft" not in seen["snapshot"].allowed
        assert "fight" in seen["snapshot"].allowed
        assert any("suppressed_same_bag" in r[3] for r in seen["receipts"])
        msg = request(
            seen["snapshot"], turn=201, epoch=1, timeout=30,
            state={**seen["snapshot"].public_facts(), "receipts": list(seen["receipts"])},
        )
        assert "暂禁配方：光能电池+折叠小刀" in msg["prompt"]
