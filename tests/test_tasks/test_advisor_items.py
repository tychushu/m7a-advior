from types import SimpleNamespace as NS

from tasks.weekly.currency_advisor.edge_items import receipt
from tasks.weekly.currency_advisor.protocol import Op


def state(inventory, gear=0):
    return NS(stage="1-1", page="BOARD", inventory=tuple(inventory), tools=(),
              pieces=(NS(slot="F1", name="角色", stars=1, gear=gear),))


def prior():
    return dict(stage="1-1", page="BOARD", inventory=["轮滑鞋", "折叠小刀"], tools=[],
                recipes=[["轮滑鞋", "折叠小刀", "火力风暴潮"]],
                pieces=[dict(slot="F1", name="角色", stars=1, gear=0)])


def test_craft_receipt_distinguishes_partial_and_equipped():
    op = Op("craft", ("轮滑鞋", "折叠小刀", "F1"))
    assert receipt(op, prior(), state(["火力风暴潮"])) == "partial"
    assert receipt(op, prior(), state([], 1)) == "verified"
    assert receipt(op, prior(), state([], 0)) == "unknown"


def test_equipment_requires_inventory_and_target_change():
    op = Op("eq", ("轮滑鞋", "F1"))
    assert receipt(op, prior(), state(["折叠小刀"], 1)) == "verified"
    assert receipt(op, prior(), state(["折叠小刀"], 0)) == "unknown"
    assert receipt(op, prior(), state(["折叠小刀"], 2)) == "unknown"


def test_full_loadout_dice_verifies_three_gear_from_empty_slot():
    for item in ("随便骰子", "随便骰子·特权"):
        op = Op("eq", (item, "F1"))
        before = dict(stage="3-2", page="BOARD", inventory=[item, "蓝钻"], tools=[],
                      recipes=[], pieces=[dict(slot="F1", name="角色", stars=1, gear=0)])
        assert receipt(op, before, NS(stage="3-2", page="BOARD", inventory=("蓝钻",), tools=(),
                                      pieces=(NS(slot="F1", name="角色", stars=1, gear=3),))) == "verified"
        for gear in (0, 1, 2):
            assert receipt(op, before, NS(stage="3-2", page="BOARD", inventory=("蓝钻",), tools=(),
                                          pieces=(NS(slot="F1", name="角色", stars=1, gear=gear),))) == "unknown"
    craft_op = Op("craft", ("幸运星", "幸运星", "F1"))
    before = dict(stage="1-1", page="BOARD", inventory=["幸运星", "幸运星"], tools=[],
                  recipes=[["幸运星", "幸运星", "随便骰子"]],
                  pieces=[dict(slot="F1", name="角色", stars=1, gear=0)])
    assert receipt(craft_op, before, state([], 3)) == "verified"
    assert receipt(craft_op, before, state([], 1)) == "unknown"


def test_wrench_unequip_full_loadout_dice_verifies_single_returned_item():
    def wrench_before(tool, count, worn, inv_extra=()):
        return dict(
            stage="3-4", page="BOARD",
            inventory=[*inv_extra, tool],
            tools=[[tool, count]],
            tool_details=[[tool, tool]],
            pieces=[dict(slot="R4", name="藿藿", stars=2, gear=3, equipment=list(worn))],
        )

    def wrench_after(tool, count, inv, gear=0):
        return NS(
            stage="3-4", page="BOARD",
            inventory=tuple([*inv, tool]),
            tools=((tool, count),),
            tool_details=((tool, tool),),
            pieces=(NS(slot="R4", name="藿藿", stars=2, gear=gear),),
        )

    # 正样本 1: 精密拆装扳手（无限次）拆下随便骰子·特权满格装备
    p_op = Op("use", ("精密拆装扳手", "R4"))
    p_before = wrench_before("精密拆装扳手", -1, ("随便骰子·特权", "未知成品", "天基轨道炮"))
    assert receipt(p_op, p_before, wrench_after("精密拆装扳手", -1, ("随便骰子·特权",))) == "verified"

    # 正样本 2: 普通拆装扳手（5->4）拆下普通随便骰子满格装备
    n_op = Op("use", ("拆装扳手", "R4"))
    n_before = wrench_before("拆装扳手", 5, ("随便骰子", "星航履", "蓄能帆"))
    assert receipt(n_op, n_before, wrench_after("拆装扳手", 4, ("随便骰子",))) == "verified"

    # 负样本: 错版本 / 非骰子单件 / 多件 / 普通 3 装仅退回 1 件 / 次数未减 / gear 未清零
    assert receipt(p_op, p_before, wrench_after("精密拆装扳手", -1, ("随便骰子",))) == "unknown"
    assert receipt(p_op, p_before, wrench_after("精密拆装扳手", -1, ("天基轨道炮",))) == "unknown"
    assert receipt(p_op, p_before, wrench_after("精密拆装扳手", -1, ("未知成品",))) == "unknown"
    assert receipt(p_op, p_before, wrench_after("精密拆装扳手", -1, ("随便骰子·特权", "天基轨道炮"))) == "unknown"
    assert receipt(p_op, p_before, wrench_after("精密拆装扳手", -1, ("随便骰子·特权",), gear=1)) == "unknown"
    assert receipt(n_op, n_before, wrench_after("拆装扳手", 5, ("随便骰子",))) == "unknown"
    assert receipt(n_op, n_before, wrench_after("拆装扳手", 4, ("随便骰子·特权",))) == "unknown"

    for normal_worn in (("星航履", "反重力皮靴", "蓄能帆"), ()):
        norm_before = wrench_before("精密拆装扳手", -1, normal_worn)
        assert receipt(p_op, norm_before, wrench_after("精密拆装扳手", -1, ("随便骰子·特权",))) == "unknown"
        assert receipt(p_op, norm_before, wrench_after("精密拆装扳手", -1, ("星航履",))) == "unknown"
        assert receipt(p_op, norm_before, wrench_after("精密拆装扳手", -1, ("星航履", "反重力皮靴", "蓄能帆"))) == "verified"


def test_wrench_full_loadout_bag_space_validation():
    import pytest
    from tasks.weekly.currency_advisor import InvalidPlan
    from tasks.weekly.currency_advisor.edge_items import send
    from tasks.weekly.currency_advisor.executor import NotSent
    from tasks.weekly.currency_advisor.planner import History, validate
    from tasks.weekly.currency_advisor.protocol import parse_decision
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot
    from tasks.weekly import currency_wars_ui as ui

    def make_snap(worn, bag_space, inv=("精密拆装扳手",)):
        return Snapshot(
            "3-4", 5, 87, 9, (5, 84), (9, 9), (), None, None,
            pieces=(Piece("R4", "藿藿", 2, 3, "R", equipment=worn),),
            inventory=inv,
            tools=(("精密拆装扳手", -1),),
            tool_details=(("精密拆装扳手", "精密拆装扳手"),),
            bag_space=bag_space,
            page="BOARD",
            allowed=("use", "eq"),
        )

    dice_snap = make_snap(("随便骰子·特权", "未知成品", "天基轨道炮"), 1)
    validate(parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"use": ["精密拆装扳手", "R4"]}]}, dice_snap, 1), dice_snap, History())

    # 仅剩 1 格空位：拆下随便骰子·特权后 bag=0，后续再拆一件普通装应被拒绝
    two_snap = Snapshot(
        "3-4", 5, 87, 9, (5, 84), (9, 9), (), None, None,
        pieces=(
            Piece("R4", "藿藿", 2, 3, "R", equipment=("随便骰子·特权", "未知成品", "天基轨道炮")),
            Piece("R5", "风堇", 2, 1, "R", equipment=("星航履",)),
        ),
        inventory=("精密拆装扳手",),
        tools=(("精密拆装扳手", -1),),
        tool_details=(("精密拆装扳手", "精密拆装扳手"),),
        bag_space=1,
        page="BOARD",
        allowed=("use",),
    )
    with pytest.raises(InvalidPlan, match="空位"):
        validate(
            parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"use": ["精密拆装扳手", "R4"]}, {"use": ["精密拆装扳手", "R5"]}]}, two_snap, 1),
            two_snap,
            History(),
        )

    # 若初始有 2 格空位，拆骰子扣 1 后再拆 1 装角色扣 1，应全部通过
    two_ok = Snapshot(
        "3-4", 5, 87, 9, (5, 84), (9, 9), (), None, None,
        pieces=two_snap.pieces,
        inventory=two_snap.inventory,
        tools=two_snap.tools,
        tool_details=two_snap.tool_details,
        bag_space=2,
        page="BOARD",
        allowed=("use",),
    )
    validate(
        parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"use": ["精密拆装扳手", "R4"]}, {"use": ["精密拆装扳手", "R5"]}]}, two_ok, 1),
        two_ok,
        History(),
    )

    # 普通 3 装在 bag_space=2 时仍拒绝
    norm_snap = make_snap(("星航履", "反重力皮靴", "蓄能帆"), 2)
    with pytest.raises(InvalidPlan, match="空位"):
        validate(parse_decision({"t": 1, "ms": 0, "rg": 0, "ops": [{"use": ["精密拆装扳手", "R4"]}]}, norm_snap, 1), norm_snap, History())

    # edge_items.send(): 骰子 bag_space=1 允许发拖拽，普通 3 装 bag_space=2 抛 NotSent
    class FakeIO:
        def __init__(self):
            self.drags = []
        def ensure_target(self, _frame, _slot, _before):
            return NS(point=(900, 600))
        def check(self):
            pass
        def drag(self, src, dst, **_kw):
            self.drags.append((src, dst))

    class FakeFrame:
        page = ui.Page.BOARD
        stage = "3-4"
        a820 = True
        def _inventory_column(self, _x):
            return ()
        def _toolbar_tool(self, asset):
            return (1768, 163) if asset == "s2_precision_wrench.png" else None
        def reforge_tool(self):
            return None
        def _toolbar_charges(self, _point):
            return None

    op = Op("use", ("精密拆装扳手", "R4"))
    io_ok = FakeIO()
    send(op, dice_snap, FakeFrame(), io_ok)
    assert len(io_ok.drags) == 1
    with pytest.raises(NotSent, match="空间不足"):
        send(op, norm_snap, FakeFrame(), FakeIO())
