from types import SimpleNamespace as NS

import numpy as np

from tasks.weekly.currency_advisor import edge_items
from tasks.weekly.currency_advisor.protocol import Op


def test_shifted_column_requires_recognizable_added_cells():
    class Frame:
        def _inventory_cell(self, x, y):
            return x == 1844 and y in (256, 333)

        def _equipment_icon(self, x, y):
            return "轮滑鞋" if y == 256 else None

    frame = Frame()
    assert edge_items._shifted_column(frame, 1844, ()) == ()
    frame._equipment_icon = lambda x, y: "轮滑鞋"
    assert len(edge_items._shifted_column(frame, 1844, ())) == 2


def test_low_contrast_icon_requires_consistent_votes(monkeypatch):
    class Frame:
        a820 = True

        def _equipment_icon(self, x, y):
            return None

        def crop(self, bounds):
            data = np.zeros((48, 48, 3), dtype=np.uint8)
            data[:, ::2] = 20
            return data

    from tasks.weekly import currency_wars_ui
    monkeypatch.setattr(currency_wars_ui, "equipment_name", lambda *a, **kw: "轮滑鞋")
    assert edge_items._icon(Frame(), 100, 100) == "轮滑鞋"
    results = iter(("轮滑鞋", "折叠小刀", None, None, None))
    monkeypatch.setattr(currency_wars_ui, "equipment_name", lambda *a, **kw: next(results))
    assert edge_items._icon(Frame(), 100, 100) is None


def test_projector_must_match_actual_kind_and_receipt():
    before = dict(stage="1-1", page="BOARD", inventory=["投影仪"],
                  tools=[["投影仪", 2]], tool_details=[["投影仪", "员工投影仪"]],
                  pieces=[dict(slot="F1", name="角色", stars=1, gear=0)], empty=["B1"])
    piece = NS(slot="F1", name="角色", stars=2, gear=0)
    after = NS(stage="1-1", page="BOARD", inventory=("投影仪",), tools=(("投影仪", 1),),
               tool_details=(("投影仪", "实习生投影仪"),), pieces=(piece,))
    op = Op("use", ("投影仪", "F1"))
    assert edge_items.receipt(op, before, after) == "unknown"
    after.tool_details = (("投影仪", "员工投影仪"),)
    assert edge_items.receipt(op, before, after) == "verified"
    assert not edge_items._same_tool(("实习生投影仪", (1, 2), 2), "投影仪",
                                     NS(tools=before["tools"], tool_details=before["tool_details"]))


def test_blank_background_is_not_unknown_equipment():
    frame = NS(a820=True, _inventory_column=lambda x: [(x, 248), (x, 325)],
               _equipment_icon=lambda x, y: None)

    def crop(area):
        image = np.zeros((44, 44, 3), dtype=np.uint8)
        if area[1] > 270:
            image[:, ::2] = 12
        return image

    frame.crop = crop
    assert edge_items.inventory(frame) == (((1844, 325), None),)


def test_s2_extra_atlas_matches_both_full_and_inventory_zoom():
    import cv2
    from tasks.weekly import currency_wars_ui as ui

    atlas = ui.template("screen/currency_wars/s2_extra_equipment.png")
    for index, name in enumerate(ui.EXTRA_EQUIPMENT):
        art = atlas[:, index * 64:(index + 1) * 64]
        for size in (48, 67):
            scaled = cv2.resize(art, (size, size), interpolation=cv2.INTER_AREA)
            offset = (size - 48) // 2
            mark = scaled[offset:offset + 48, offset:offset + 48]
            assert ui.equipment_name(mark, a820=True) == name


def test_r9v_double_knife_requires_identified_product_for_partial():
    knife, product = "折叠小刀", "碎星斩舰刀"
    other = ("光能电池", "掩体生成枪", "未知成品", "未知成品", "未知成品")
    before = dict(stage="3-4", page="BOARD", inventory=[knife, knife, *other],
                  recipes=[[knife, knife, product]], tools=[],
                  pieces=[dict(slot="F2", name="银狼LV.999", stars=2, gear=2)])
    op = Op("craft", (knife, knife, "F2"))
    for observed in ("未知成品", "战场进化手册", product):
        after = NS(stage="3-4", page="BOARD", inventory=(*other, observed), tools=(),
                   pieces=(NS(**before["pieces"][0]),))
        assert edge_items.receipt(op, before, after) == ("partial" if observed == product else "unknown")


def test_privileged_dice_template_does_not_collide_with_regular_dice():
    from tasks.weekly import currency_wars_ui as ui

    live_dice = ui.template("screen/currency_wars/s2_live_privileged_dice.png")
    assert ui.equipment_name(live_dice, a820=True) == "随便骰子·特权"
    atlas = ui.template("screen/currency_wars/s2_equipment.png")
    index = ui.ITEMS.index("随便骰子")
    regular_dice = atlas[:40, index * 40:(index + 1) * 40]
    assert ui.equipment_name(regular_dice, a820=True) == "随便骰子"


def test_eq_and_craft_receipt_decouple_transient_stars_flicker_with_portrait():
    before = dict(
        stage="1-9",
        page="BOARD",
        inventory=["光能电池", "幸运星"],
        recipes=[["光能电池", "幸运星", "冷笑话引擎"]],
        tools=[],
        pieces=[dict(slot="F1", name="托帕&账账", stars=3, gear=2, portrait="ab" * 32)],
    )
    eq_after = NS(
        stage="1-9",
        page="BOARD",
        inventory=("幸运星",),
        tools=(),
        recipes=(),
        pieces=(NS(slot="F1", name="托帕&账账", stars=2, gear=3, portrait="ab" * 32),),
    )
    craft_after = NS(
        stage="1-9",
        page="BOARD",
        inventory=(),
        tools=(),
        recipes=(),
        pieces=(NS(slot="F1", name="托帕&账账", stars=2, gear=3, portrait="ab" * 32),),
    )
    assert edge_items.receipt(Op("eq", ("光能电池", "F1")), before, eq_after) == "verified"
    assert edge_items.receipt(Op("craft", ("光能电池", "幸运星", "F1")), before, craft_after) == "verified"

    # 肖像不一致或缺失时仍须保持 unknown。
    bad_portrait = NS(
        stage="1-9",
        page="BOARD",
        inventory=(),
        tools=(),
        recipes=(),
        pieces=(NS(slot="F1", name="托帕&账账", stars=2, gear=3, portrait="cd" * 32),),
    )
    no_portrait = NS(
        stage="1-9",
        page="BOARD",
        inventory=(),
        tools=(),
        recipes=(),
        pieces=(NS(slot="F1", name="托帕&账账", stars=2, gear=3, portrait=""),),
    )
    assert edge_items.receipt(Op("craft", ("光能电池", "幸运星", "F1")), before, bad_portrait) == "unknown"
    assert edge_items.receipt(Op("craft", ("光能电池", "幸运星", "F1")), before, no_portrait) == "unknown"

    # 工具（如拆装扳手）仍严格要求星级一致。
    wrench_before = dict(
        stage="1-9",
        page="BOARD",
        inventory=["拆装扳手"],
        tools=[["拆装扳手", 1]],
        tool_details=[["拆装扳手", "拆装扳手"]],
        pieces=[dict(slot="F1", name="托帕&账账", stars=3, gear=1, portrait="ab" * 32)],
    )
    wrench_after = NS(
        stage="1-9",
        page="BOARD",
        inventory=("折叠小刀",),
        tools=(),
        tool_details=(),
        pieces=(NS(slot="F1", name="托帕&账账", stars=2, gear=0, portrait="ab" * 32),),
    )
    assert edge_items.receipt(Op("use", ("拆装扳手", "F1")), wrench_before, wrench_after) == "unknown"


def test_r9x_live_rifle_matches_exact_product_not_unknown():
    from tasks.weekly import currency_wars_ui as ui

    icon = ui.template("screen/currency_wars/s2_live_ant_satellite.png")
    assert ui.equipment_name(icon, a820=True) == "反卫星狙击枪"


def test_all_s2_recipe_and_basic_equipment_have_icon_templates():
    from tasks.weekly import currency_wars_equipment as eq
    from tasks.weekly import currency_wars_ui as ui

    patterns = dict(ui._equipment_icon_patterns())
    covered = set(ui.ITEMS) | set(patterns)
    expected = set(eq.BASIC) | set(eq.FULL_LOADOUT_ITEMS) | set(eq.RECIPES.values()) | set(ui.A820_RECIPES.values())
    for pair in (*eq.RECIPES, *ui.A820_RECIPES):
        expected.update(pair)
    missing = sorted(expected - covered)
    assert missing == [], f"Missing equipment icon templates: {missing}"
    for name, arts in patterns.items():
        assert arts and all(art.size > 0 for art in arts), f"Empty template for {name}"


def test_privileged_propeller_receipt_only_recognizes_exact_pair_and_named_stock():
    from tasks.weekly.currency_advisor.snapshot import Snapshot, Piece

    parts = ("以太钻头", "轮滑鞋")
    product = "光速螺旋桨"
    special = product + "·特权"
    op = Op("craft", (*parts, "F3"))
    before = Snapshot("1-4", 10, 86, 5, (4, 20), (5, 5), None, None, None, page="BOARD",
                      pieces=(Piece("F3", "海瑟音", 1, 0),), inventory=parts, recipes=((*parts, product),))
    from dataclasses import replace
    for name, overlay, stock in [(special, "no_effect", "partial"), ("未知成品", "unknown", "unknown"),
                                 ("随便骰子·特权", "unknown", "unknown")]:
        prompt = replace(before, page="INVENTORY_CRAFT", recipes=((*parts, name),))
        assert edge_items.receipt(op, before.facts(), prompt) == overlay
        assert edge_items.receipt(op, before.facts(), replace(before, inventory=(name,))) == stock
    assert edge_items.receipt(op, before.facts(), replace(before, inventory=(special, "轮滑鞋"))) == "unknown"


def test_privileged_dice_receipt_partial_and_overlay():
    from dataclasses import replace
    from tasks.weekly.currency_advisor.snapshot import Snapshot, Piece
    from tasks.weekly.currency_wars_equipment import PRIVILEGED_ITEMS

    assert len(PRIVILEGED_ITEMS) == 36
    assert all(x.endswith("·特权") and x[:-3] for x in PRIVILEGED_ITEMS)
    parts = ("幸运星", "幸运星")
    product = "随便骰子"
    variant = "随便骰子·特权"
    op = Op("craft", (*parts, "F1"))
    before = Snapshot("1-3", 16, 84, 4, (4, 16), (9, 9), None, None, None, page="BOARD",
                      pieces=(Piece("F1", "花火", 2, 0),), inventory=(*parts, "以太钻头"),
                      recipes=((*parts, product),))
    prompt_variant = replace(before, page="INVENTORY_CRAFT", recipes=((*parts, variant),))
    assert edge_items.receipt(op, before.facts(), prompt_variant) == "no_effect"
    assert edge_items.receipt(op, before.facts(), replace(before, inventory=("以太钻头", variant))) == "partial"
    # 非对应配方的特权成品或未扣净材料均不能判 partial
    assert edge_items.receipt(op, before.facts(), replace(before, inventory=("以太钻头", "光速螺旋桨·特权"))) == "unknown"
    assert edge_items.receipt(op, before.facts(), replace(before, inventory=("幸运星", variant))) == "unknown"


def test_changed_craft_portrait_requires_exact_loadout_and_material_delta():
    from dataclasses import replace
    from tasks.weekly.currency_advisor.snapshot import Snapshot, Piece

    parts = ("和平手枪", "轮滑鞋")
    product = "电磁弹射器"
    target = Piece("R2", "桂乃芬", 1, 0, portrait="a")
    before = Snapshot("1-1", 7, 80, 3, (0, 4), (3, 3), None, None, None, page="BOARD",
                      pieces=(target,), inventory=parts, recipes=((*parts, product),))
    op = Op("craft", (*parts, target.slot))
    equipped = replace(target, portrait="b", gear=1, equipment=(product,))
    after = replace(before, inventory=(), pieces=(equipped,))
    assert edge_items.receipt(op, before.facts(), after) == "verified"
    for change in (dict(name="其他"), dict(stars=2), dict(equipment=("未知成品",)), dict(equipment=("武器大师",))):
        changed = replace(after, pieces=(replace(equipped, **change),))
        assert edge_items.receipt(op, before.facts(), changed) == "unknown"
    assert edge_items.receipt(op, before.facts(), replace(after, inventory=parts)) == "unknown"
