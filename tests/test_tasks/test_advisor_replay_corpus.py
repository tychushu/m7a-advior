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


def test_equipment_elsewhere_positive_and_negative_cases(tmp_path):
    from tasks.weekly.currency_advisor.executor import Executor, _equipment_elsewhere, _recover_one
    from tasks.weekly.currency_advisor.ledger import Ledger

    f1 = Piece("F1", "万敌", 1, 0, "F", portrait="11" * 32)
    f2 = Piece("F2", "火花", 1, 0, "F", portrait="22" * 32)
    f3 = Piece("F3", "海瑟音", 1, 0, "F", portrait="33" * 32)
    before = Snapshot(
        "1-3", 18, 84, 4, (0, 6), (4, 4),
        (("front", 1, 1, 0), ("front", 2, 1, 0), ("front", 3, 1, 0)), None, None,
        pieces=(f1, f2, f3),
        inventory=("红钻", "折叠小刀", "冶金炉"),
        tools=(("冶金炉", 2),),
        bag_space=9, page="BOARD", allowed=("eq",),
    )
    after = replace(
        before,
        occupied=(("front", 1, 1, 0), ("front", 2, 1, 0), ("front", 3, 1, 1)),
        pieces=(f1, f2),  # F3 temporarily unreadable due to equip glow
        inventory=("折叠小刀", "冶金炉"),
        bag_space=10,
    )
    op = Op("eq", ("红钻", "F1"))
    assert _equipment_elsewhere(op, before.facts(), after) == "F3"

    # Negatives (including exp=None crash guard!)
    assert _equipment_elsewhere(op, before.facts(), replace(after, exp=None)) == ""
    assert _equipment_elsewhere(op, before.facts(), replace(after, gold=17)) == ""
    assert _equipment_elsewhere(op, before.facts(), replace(after, bag_space=9)) == ""
    assert _equipment_elsewhere(op, before.facts(), replace(
        after, occupied=(("front", 1, 1, 1), ("front", 2, 1, 0), ("front", 3, 1, 1))
    )) == ""
    assert _equipment_elsewhere(op, before.facts(), replace(
        after, occupied=(("front", 1, 1, 0), ("front", 2, 1, 1), ("front", 3, 1, 1))
    )) == ""
    assert _equipment_elsewhere(op, before.facts(), replace(
        after, pieces=(replace(f1, portrait="99" * 32), f2)
    )) == ""
    assert _equipment_elsewhere(op, before.facts(), replace(
        after, inventory=("红钻", "折叠小刀", "冶金炉")
    )) == ""

    # Recover sets reason="recover:eq_other_slot:F3"
    with Ledger(tmp_path / "eq_rec", "scope") as db:
        tx = db.plan("m1", "1-3", 10, op.wire(), before.facts())
        db.transition(tx, "attempted")
        db.transition(tx, "unknown", reason="observation")

        class Game:
            def read(self):
                return after

            def verify(self, _op, _b, _a):
                return "unknown"

        assert _recover_one(Game(), db, "m1", lambda: None, Wait(0, 0, 5)) == "partial"
        assert db.history("m1", "1-3")[-1].reason == "recover:eq_other_slot:F3"

    # Live execution converges to partial with reason="eq_other_slot:F3"
    with Ledger(tmp_path / "eq_live", "scope") as db:
        class LiveGame:
            def __init__(self):
                self.sent = False

            def read(self):
                return after if self.sent else before

            def dispatch(self, _op, _b, _c):
                self.sent = True
                return None

            def verify(self, _op, _b, _a):
                return "unknown"

        res = Executor(LiveGame(), db, "m1", lambda: None, wait=Wait(0, 0, 5))._step(op, before, 11, 0, 0)
        assert res.status == "partial"
        assert db.history("m1", "1-3")[-1].reason == "eq_other_slot:F3"


def test_roster_identify_disambiguates_same_name_multi_copy():
    import numpy as np
    from tasks.weekly import currency_wars_ui as ui
    from tasks.weekly.currency_advisor.edge_board import Roster

    roster = Roster()
    roster.stage = "2-1"
    m_sw1 = np.full((61, 60, 3), 10, dtype=np.uint8)
    m_sw2 = np.full((61, 60, 3), 20, dtype=np.uint8)
    m_ls = np.full((61, 60, 3), 30, dtype=np.uint8)
    u_sw1 = Piece("B1", "银狼LV.999", 1, 0, "FR", cost=3, portrait="aa" * 32)
    u_sw2 = Piece("B2", "银狼LV.999", 1, 0, "FR", cost=3, portrait="bb" * 32)
    u_ls = Piece("B3", "灵砂", 1, 0, "FR", cost=3, portrait="cc" * 32)
    roster.entries = {"B1": (u_sw1, m_sw1), "B2": (u_sw2, m_sw2), "B3": (u_ls, m_ls)}

    slot = ui.Slot("front", 0, (745, 405), True)
    slot_b1 = ui.Slot("bench", 0, (420, 880), False)
    slot_b2 = ui.Slot("bench", 1, (540, 880), True)
    slot_b3 = ui.Slot("bench", 2, (660, 880), True)

    def make_frame(ls_score):
        def score_fn(_pt, mark):
            val = int(mark[0, 0, 0])
            return 0.94 if val in (10, 20) else ls_score

        return SimpleNamespace(
            stage="2-1",
            page=ui.Page.BOARD,
            shop_open=False,
            preparation_banner=False,
            locked_bench_slots=(),
            slots=lambda: (slot, slot_b1, slot_b2, slot_b3),
            field_count_matches=lambda s: True,
            card_stars=lambda s, separate_glow=True: 1,
            card_equipment=lambda s: 0,
            card_cost=lambda s: 3,
            slot_portrait_matches=lambda pt, mark: True,
            slot_portrait_score=score_fn,
        )

    # Two same-name copies scoring 0.94 vs other name 0.78 -> picks 银狼LV.999
    picked = roster.identify(make_frame(0.78), slot)
    assert picked is not None and picked.name == "银狼LV.999"
    # Negative: other name too close (0.86, gap 0.08 < 0.12) -> None
    assert roster.identify(make_frame(0.86), slot) is None


def test_matches_cross_zone_front_back_live_and_negative():
    import numpy as np
    from tasks.weekly import currency_wars_ui as ui
    from tasks.weekly.currency_advisor.edge_board import _matches

    # Non-uniform textured portrait mark (61x60x3) with distinct inner face (46x48)
    rng = np.random.default_rng(7)
    base_mark = rng.integers(30, 220, size=(61, 60, 3), dtype=np.uint8)
    # Place exact face inside a 96x92 canvas
    canvas = np.zeros((96, 92, 3), dtype=np.uint8)
    canvas[25:71, 22:70] = base_mark[1:47, 6:54]
    noise_canvas = rng.integers(0, 255, size=(96, 92, 3), dtype=np.uint8)

    unit_f4 = Piece("F4", "瓦尔特", 1, 0, "FR", cost=1, portrait="aa" * 32)
    slot_r1 = ui.Slot("back", 0, (605, 667), True)
    fr_match = SimpleNamespace(
        page=ui.Page.BOARD,
        slot_portrait_matches=lambda pt, mark: False,
        crop=lambda area: canvas,
    )
    fr_miss = SimpleNamespace(
        page=ui.Page.BOARD,
        slot_portrait_matches=lambda pt, mark: False,
        crop=lambda area: noise_canvas,
    )
    assert _matches(fr_match, slot_r1, unit_f4, base_mark) is True
    assert _matches(fr_miss, slot_r1, unit_f4, base_mark) is False


def test_equip_waypoints_and_timed_drag_preserve_duration(monkeypatch):
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor import edge_input as cdp_input
    from tasks.weekly.currency_advisor.edge_items import _equip_waypoints

    # Front & back long drags get corridor waypoints; F4 / bench / craft stay None.
    assert _equip_waypoints((1844, 248), (745, 405)) == ((1500, 240), (745, 240))
    assert _equip_waypoints((1844, 248), (605, 667)) == ((1500, 545), (605, 545))
    assert _equip_waypoints((1844, 248), (1170, 405)) is None
    assert _equip_waypoints((1844, 248), (745, 850)) is None
    assert _equip_waypoints((1844, 248), (1844, 325)) is None

    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(cdp_input, "time", SimpleNamespace(
        monotonic=lambda: clock.now,
        sleep=lambda s: setattr(clock, "now", clock.now + s),
    ))
    monkeypatch.setattr(cdp_input.pause_ctl, "check_stop", lambda: None)
    events = []
    game = SimpleNamespace(execute_cdp_cmd=lambda _, ev: events.append(ev.copy()))
    handler = cdp_input.CdpInput(game, Mock())
    timing = cdp_input.DragTiming(0.02, 0.03, 0.04, 0.2, 0.05, 0.06)
    with cdp_input.drag_timing(timing, waypoints=((1500, 240), (745, 240))):
        assert handler.mouse_drag(1844, 248, 745, 405)
    assert clock.now == pytest.approx(sum(vars(timing).values()))
    pressed = next(i for i, e in enumerate(events) if e["type"] == "mousePressed")
    drag_moves = [e for e in events[pressed + 1:-1] if e["type"] == "mouseMoved"]
    assert any(abs(e["y"] - 240) <= 2 for e in drag_moves)
    assert events[-1]["type"] == "mouseReleased" and (events[-1]["x"], events[-1]["y"]) == (745, 405)

    # Reward orb via mode remains untouched
    events.clear()
    clock.now = 0.0
    with cdp_input.drag_timing(timing, via=(100, 200), waypoints=((1500, 240),)):
        assert handler.mouse_drag(50, 50, 300, 300)
    xs_ys = [(e["x"], e["y"]) for e in events if e["type"] == "mouseMoved" and e["buttons"] == 1]
    assert (100, 200) in xs_ys and all(y != 240 for _, y in xs_ys)


def test_move_receipt_check_tier3_fallback_and_zero_click_recover():
    from tasks.weekly.currency_advisor.edge_board import receipt as move_receipt

    before = {
        "page": "BOARD",
        "stage": "1-6",
        "gold": 24,
        "level": 5,
        "exp": [4, 20],
        "capacity": [4, 5],
        "empty": ["R1"],
        "occupied": [["front", 4, 1, 0]],
        "pieces": [{"slot": "F4", "name": "瓦尔特", "stars": 1, "gear": 0, "roles": "FR", "portrait": "aa" * 32}],
    }
    unmatched = Snapshot(
        "1-6", 24, 90, 5, (4, 20), (4, 5),
        (("back", 1, 1, 0),), None, None,
        pieces=(), empty=("F4",), page="BOARD",
    )
    inspected_ok = replace(
        unmatched,
        pieces=(Piece("R1", "瓦尔特", 1, 0, "FR", portrait="aa" * 32),),
    )

    class MoveGame:
        def __init__(self, result):
            self.result = result
            self.inspected = 0

        def read(self):
            return unmatched

        def verify(self, op, b, a):
            return move_receipt(op, b, a)

        def inspect_move_receipt(self, op, b, check):
            self.inspected += 1
            return self.result

    op = Op("mv", ("F4", "R1"))
    events = []
    g_ok = MoveGame(inspected_ok)
    st, snap = _observe(g_ok, op, before, lambda: None, Wait(0, 0, 5),
                        emit=lambda ev, **kw: events.append((ev, kw)))
    assert st == "verified" and g_ok.inspected == 1
    assert any(ev == "receipt" and kw.get("tier") == 3 and kw.get("trigger") == "detail_panel_move_verified" for ev, kw in events)

    # Negative: detail mismatch -> stays unknown
    g_bad = MoveGame(None)
    st2, _ = _observe(g_bad, op, before, lambda: None, Wait(0, 0, 5))
    assert st2 == "unknown" and g_bad.inspected == 1

    # Negative: recovery_stage set -> zero detail clicks!
    g_rec = MoveGame(inspected_ok)
    st3, _ = _observe(g_rec, op, before, lambda: None, Wait(0, 0, 5), recovery_stage="1-6")
    assert st3 == "unknown" and g_rec.inspected == 0


def test_advisor_metrics_readonly_summary(tmp_path):
    import sqlite3
    import sys
    sys.path.insert(0, str(tmp_path))
    from scripts import advisor_metrics

    db_path = tmp_path / "ledger.sqlite3"
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, match TEXT, stage TEXT, turn INTEGER, action TEXT, status TEXT, reason TEXT)")
    con.executemany(
        "INSERT INTO records VALUES (?,?,?,?,?,?,?)",
        [
            (1, "m1", "1-1", 1, '{"b":1}', "verified", ""),
            (2, "m1", "1-1", 2, '{"mv":["B1","F1"]}', "verified", "recover"),
            (3, "m1", "1-2", 3, '{"b":2}', "verified", "operator_confirmed_applied: manual"),
            (4, "m1", "1-3", 4, '{"eq":["红钻","F1"]}', "partial", "recover:eq_other_slot:F3"),
            (5, "m1", "1-4", 5, '{"craft":["a","b","F1"]}', "no_effect", "craft_drag_prompt:popup_absent"),
        ],
    )
    con.commit()
    con.close()

    assert advisor_metrics.load_flow_metrics(db_path)["aggregate"] is None
    rows = advisor_metrics.load_ledger_readonly(db_path)
    summary = advisor_metrics.summarize_records(rows)
    agg = summary["aggregate"]
    assert agg["total_txs"] == 5
    assert agg["verified"] == 3
    assert agg["auto_verified"] == 2
    assert agg["recover_count"] == 2
    assert agg["manual_interventions"] == 1
    assert agg["partial"] == 1
    assert agg["blocks"] == 3
    assert agg["blocks_per_100_tx"] == 60.0
    assert "Match m1" in advisor_metrics.format_report(db_path, summary)


def test_supply_cards_local_reread_recovers_rare_char_and_rejects_conflicts():
    import numpy as np
    from PIL import Image
    from tasks.weekly import currency_wars_ui as ui
    from tasks.weekly.currency_advisor import UnstableFrame, edge_choices

    centers = ui.SUPPLY_CENTERS
    names = ["光", "星期日", "白露", "飞霄", "海瑟音"]
    gears = ["以太钻头", "折叠小刀", "幸运星", "量产型装甲", "光能电池"]

    def make_supply_frame(card0_name, local_reply):
        labels = [
            ui.Label("补给阶段", (960, 140)),
            ui.Label("1-5", (360, 62)),
            ui.Label("已选择0/1", (1660, 916)),
        ]
        for x, n, g in zip(centers, [card0_name, *names[1:]], gears):
            labels.append(ui.Label(n, (x - 80, 566)))
            labels.append(ui.Label(g, (x, 698)))
        img = Image.fromarray(np.zeros((1080, 1920, 3), dtype=np.uint8))
        fr = ui.Frame(img, tuple(labels))
        fr.a820 = True
        fr.read_local = lambda area, **_kw: local_reply if area[0] < centers[1] - 129 else None
        return fr

    # Positive: '光' corroborated by local reread '爻光' -> 5/5 cards
    fr_ok = make_supply_frame("光", "爻光")
    cards_ok = fr_ok.supply_cards(centers)
    assert len(cards_ok) == 5 and cards_ok[0][0].text == "爻光"
    snap_ok = edge_choices.read_choice(fr_ok)
    assert snap_ok.choice_kind == "补给阶段"
    assert len(snap_ok.choices) == 5 and snap_ok.choices[0] == "爻光 / 以太钻头"

    # Negative 1: conflicting local reread ('光' not in '白露') -> rejected, explicit diag
    fr_conflict = make_supply_frame("光", "白露")
    assert len(fr_conflict.supply_cards(centers)) == 4
    with pytest.raises(UnstableFrame) as exc_info:
        edge_choices.read_choice(fr_conflict)
    assert exc_info.value.diagnosis == "supply_cards_4_of_5"

    # Negative 2: still single char -> rejected
    fr_short = make_supply_frame("光", "光")
    assert len(fr_short.supply_cards(centers)) == 4

    # Negative 3: digit noise -> rejected without trusting reread
    fr_digit = make_supply_frame("12", "爻光")
    assert len(fr_digit.supply_cards(centers)) == 4


def test_bench_full_snapshot_ignores_bench_marks_jitter_while_preserving_facts():
    import numpy as np
    from PIL import Image
    from tasks.weekly.currency_advisor import UnstableFrame
    from tasks.weekly.currency_advisor.adapter import EdgeReader

    base = Snapshot(
        "1-6", 15, 68, 5, (2, 20), (4, 5), (), None, None,
        xp_cost=4, page="BENCH_FULL", allowed=("s", "xp"),
        bench_marks=(("B1", "aa" * 32), ("B2", "bb" * 32)),
    )
    jittered = replace(base, bench_marks=(("B1", "ab" * 32), ("B2", "bb" * 32)))
    assert base == jittered
    assert base.facts()["bench_marks"] == [["B1", "aa" * 32], ["B2", "bb" * 32]]
    assert "bench_marks" not in base.public_facts()
    assert base != replace(base, xp_cost=None, allowed=("s",))

    frames = [
        SimpleNamespace(image=Image.fromarray(np.full((10, 10, 3), i, dtype=np.uint8)))
        for i in range(3)
    ]
    states = [base, jittered, base]
    idx = [0]

    def decode(_frame):
        st = states[idx[0]]
        idx[0] += 1
        return st

    reader = EdgeReader(capture_frame=lambda: frames[idx[0]], decode=decode)
    assert reader() == base

    idx[0] = 0
    states = [base, replace(base, xp_cost=None, allowed=("s",)), base]
    with pytest.raises(UnstableFrame) as exc_info:
        reader()
    assert "xp_cost" in exc_info.value.diagnosis


def test_fight_rejected_when_under_capacity_with_deployable_bench_unit():
    from tasks.weekly.currency_advisor import InvalidPlan
    from tasks.weekly.currency_advisor.planner import History, validate
    from tasks.weekly.currency_advisor.protocol import parse_decision

    def make_state(**kw):
        default_pieces = (
            Piece("F1", "甲", 1, 0, "F"),
            Piece("F2", "乙", 1, 0, "F"),
            Piece("F3", "丙", 1, 0, "F"),
            Piece("R1", "丁", 1, 0, "R"),
            Piece("B1", "戊", 1, 0, "F"),
        )
        return Snapshot(
            "1-6", 12, 70, 5, (0, 20), (4, 5), (),
            None, None,
            pieces=kw.pop("pieces", default_pieces),
            empty=("F4", "B2"),
            xp_cost=4,
            allowed=("mv", "xp", "fight"),
            **kw,
        )

    state = make_state()
    with pytest.raises(InvalidPlan, match="人数未满"):
        validate(parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"fight": True}]}, state, 1), state, History())
    with pytest.raises(InvalidPlan, match="人数未满"):
        validate(parse_decision({"t": 1, "ms": 4, "rg": 0, "ops": [{"xp": 6}, {"fight": True}]}, state, 1), state, History())

    # 负样本 1: 备席只有同名重复卡
    dup_state = make_state(pieces=(
        Piece("F1", "甲", 1, 0, "F"),
        Piece("F2", "乙", 1, 0, "F"),
        Piece("F3", "丙", 1, 0, "F"),
        Piece("R1", "丁", 1, 0, "R"),
        Piece("B1", "甲", 1, 0, "F"),
    ))
    validate(parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"fight": True}]}, dup_state, 1), dup_state, History())

    # 负样本 2: 备席角色仅 roles="R" 而场上空位只有 F4
    role_state = make_state(pieces=(
        Piece("F1", "甲", 1, 0, "F"),
        Piece("F2", "乙", 1, 0, "F"),
        Piece("F3", "丙", 1, 0, "F"),
        Piece("R1", "丁", 1, 0, "R"),
        Piece("B1", "戊", 1, 0, "R"),
    ))
    validate(parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"fight": True}]}, role_state, 1), role_state, History())

    # 负样本 3: 同节点该角色往 F 区域已被拒过 illegal_move
    rejected = SimpleNamespace(
        status="rejected", reason="illegal_move", action={"mv": ["B1", "F4"]},
        before={"pieces": [{"slot": "B1", "name": "戊"}]}, after=None, turn=1,
    )
    hist_blocked = History.read([rejected])
    assert ("戊", "F") in hist_blocked.illegal_zones
    validate(parse_decision({"t": 2, "ms": 0, "rg": 0, "ops": [{"fight": True}]}, state, 2), state, hist_blocked)

    # 负样本 4: 满编 mv 后出战允许
    validate(
        parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"mv": ["B1", "F4"]}, {"fight": True}]}, state, 1),
        state, History(),
    )


def test_executor_replans_after_xp_levelup_or_merge_before_fight(tmp_path):
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor.executor import Executor
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.protocol import parse_decision
    from tasks.weekly.currency_advisor.snapshot import Card

    # 1) xp 升级完成后若剩余动作直接为 fight（无 mv/swap），触发 replan 且不派发 fight
    xp_before = Snapshot(
        "1-6", 12, 70, 5, (16, 20), (5, 5), (),
        None, None,
        pieces=(Piece("F1", "甲", 1, 0, "F"), Piece("B1", "乙", 1, 0, "F")),
        empty=("B2",),
        xp_cost=4,
        allowed=("xp", "mv", "fight"),
    )
    xp_after = replace(xp_before, gold=8, level=6, exp=(0, 40), capacity=(5, 6), empty=("F2", "B2"))

    class XpGame:
        def __init__(self):
            self.state = xp_before
            self.ops = []

        def read(self):
            return self.state

        def dispatch(self, op, before, check):
            self.ops.append(op.code)
            if op.code == "xp":
                self.state = xp_after

        def verify(self, op, before, after):
            return "verified" if op.code == "xp" and after.level == 6 else "unknown"

    # 2) 购买触发 2★ 合卡后若剩余动作含 fight，触发 replan 且不派发 fight
    merge_before = Snapshot(
        "1-6", 12, 70, 5, (0, 20), (5, 5), (),
        (Card(1, "忘归人", 2, 1),), 2,
        pieces=(
            Piece("F1", "甲", 1, 0, "F"),
            Piece("B1", "忘归人", 1, 0, "R"),
            Piece("B2", "忘归人", 1, 0, "R"),
        ),
        empty=("B3",),
        shop_version="sv1",
        allowed=("b", "fight"),
    )
    merge_after = replace(
        merge_before, gold=10, shop=(), sold_out=(1,),
        pieces=(Piece("F1", "甲", 1, 0, "F"), Piece("B1", "忘归人", 2, 0, "R")),
        empty=("B2", "B3"),
    )

    class MergeGame:
        def __init__(self):
            self.state = merge_before
            self.ops = []

        def read(self):
            return self.state

        def dispatch(self, op, before, check):
            self.ops.append(op.code)
            if op.code == "b":
                self.state = merge_after

        def verify(self, op, before, after):
            return "verified" if op.code == "b" and after.gold == 10 else "unknown"

    with Ledger(tmp_path / "l_replan", "scope") as db:
        emit_xp = Mock()
        xp_game = XpGame()
        xp_plan = parse_decision({"t": 1, "ms": 4, "rg": 0, "ops": [{"xp": 6}, {"fight": True}]}, xp_before, 1)
        res_xp = Executor(xp_game, db, "m_xp", lambda: None, wait=Wait(0, 0, 3), emit=emit_xp).run(xp_plan, xp_before, 1)
        assert res_xp.status == "replan"
        assert xp_game.ops == ["xp"]
        assert any(c.kwargs.get("trigger") == "capacity_increased" for c in emit_xp.call_args_list)

        emit_m = Mock()
        m_game = MergeGame()
        m_plan = parse_decision({"t": 2, "ms": 2, "rg": 0, "ops": [{"b": 1}, {"fight": True}]}, merge_before, 2)
        res_m = Executor(m_game, db, "m_merge", lambda: None, wait=Wait(0, 0, 3), emit=emit_m).run(m_plan, merge_before, 2)
        assert res_m.status == "replan"
        assert m_game.ops == ["b"]
        assert any(c.kwargs.get("trigger") == "unit_merged" for c in emit_m.call_args_list)


def test_high_rank_victory_cutoff_and_default_compatibility():
    from tasks.weekly.currency_advisor.provider import LocalAdvisor
    from tasks.weekly.currency_advisor.session import Session

    base_goals = {"priority": "collection", "locked_synergies": ["幻月游戏"]}

    # 高难 enemy_rank=72: 1-x 65 切 victory, 66 保留; 2-1 75 切 victory
    s_high = Session(LocalAdvisor(lambda _q: {}), next_turn=lambda: 1, epoch=1, objectives=base_goals)
    s_high.context = {"effects": {"rank": {"enemy_rank": 72}}}
    snap_16_65 = Snapshot("1-6", 10, 65, 5, (0, 20), (5, 5), (), None, None, page="BOARD")
    snap_16_66 = replace(snap_16_65, hp=66)
    snap_21_75 = replace(snap_16_65, stage="2-1", hp=75)
    assert s_high._context(snap_16_65)["objectives"] == {"priority": "victory"}
    assert s_high._context(snap_16_66)["objectives"] == base_goals
    assert s_high._context(snap_21_75)["objectives"] == {"priority": "victory"}

    # 默认无 enemy_rank: 严格保持 hp <= 40 阈值
    s_default = Session(LocalAdvisor(lambda _q: {}), next_turn=lambda: 1, epoch=1, objectives=base_goals)
    snap_40 = replace(snap_16_65, hp=40)
    snap_41 = replace(snap_16_65, hp=41)
    assert s_default._context(snap_40)["objectives"] == {"priority": "victory"}
    assert s_default._context(snap_41)["objectives"] == base_goals


def test_board_traits_aliases_and_hp_delta_and_boss_hints(tmp_path):
    from tasks.weekly import currency_wars_ui as ui
    from tasks.weekly.currency_advisor.context import board_context
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.edge_perception import OFFICIAL_S2_TRAITS, trait_terms
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.protocol import request
    from tasks.weekly.currency_advisor.provider import LocalAdvisor

    fake_frame = SimpleNamespace(
        texts=lambda _area: [
            ui.Label("幻月游戏·愿力", (100, 240)),
            ui.Label("幻月游戏·唱名", (100, 310)),
            ui.Label("星间旅", (100, 380)),
            ui.Label("云上五晓", (100, 450)),
        ]
    )
    assert trait_terms(fake_frame, (0, 0, 300, 800), OFFICIAL_S2_TRAITS) == ("幻月游戏", "星间旅人", "云上五骁")

    prev_ctx = {"summary": {"stage": "1-9", "level": 6, "hp": 66, "gold": 12, "high": {}, "traits": []}}
    cur_state = Snapshot(
        "2-1", 18, 40, 6, (0, 40), (5, 6),
        (("front", 0, 1, 0), ("bench", 0, 1, 0)), None, None,
        pieces=(Piece("F1", "甲", 1, 0, "F"), Piece("B1", "乙", 1, 0, "F")),
        page="BOARD", allowed=("mv", "fight"),
    )
    updates = board_context(cur_state, prev_ctx, set())
    assert updates["hp_delta"] == {"from": "1-9", "to": "2-1", "delta": -26}

    class DummyControl:
        control_epoch = 1
        def checkpoint(self): pass
        def check_stop(self): pass
        def is_paused(self): return False

    with Ledger(tmp_path / "l_ctx", "scope") as db:
        rt = Runtime(SimpleNamespace(read=lambda: cur_state), LocalAdvisor(lambda _q: {}), DummyControl(), db, "m_ctx", wait=Wait(0, 0, 3))
        rt.remember(hp_delta=updates["hp_delta"])
        assert rt.session.context["hp_delta"] == updates["hp_delta"]

    boss_state = replace(cur_state, stage="1-9")
    req = request(
        boss_state, turn=10, epoch=1, timeout=30, scene="prep_plan",
        state={**boss_state.public_facts(), "context": {"hp_delta": updates["hp_delta"]}},
    )
    lines = req["prompt"].splitlines()
    assert len(lines) == 2
    assert "当前为首领战" in lines[0]
    assert "当前上场人数未满(5/6)" in lines[0]
    assert "近期掉血较重" in lines[0]
    assert len(req["prompt"].encode("utf-16-le")) <= 2 * 4000
