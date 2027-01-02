from PIL import Image, ImageDraw
import pytest

from tasks.weekly.currency_advisor.edge_perception import Frame, shop_quote
from tasks.weekly.currency_wars_strategy import Slot
from tasks.weekly.currency_wars_ui import Label, Page


def labels(*texts):
    return tuple(Label(text, (400 + i * 70, 306)) for i, text in enumerate(texts))


@pytest.mark.parametrize("texts,price,stars,expected", [
    (("飞霄", "?3"), None, 1, ("飞霄", 3)),
    (("飞霄Y3",), None, 1, ("飞霄", 3)),
    (("刃1", "3"), None, 1, ("刃", 3)),
    (("银狼LV.999", "3"), None, 1, ("银狼LV.999", 3)),
    (("银狼LV.999", "+"), "3", 1, ("银狼LV.999", 3)),
    (("银狼LV.999", "+"), None, 1, None),
    (("银狼LV.999", "+"), "7", 1, None),
    (("银狼LV.999+",), "3", 1, None),
    (("飞霄2", "+"), "3", 1, None),
    (("飞霄", "2", "+"), "3", 1, None),
    (("月七", "2"), "2", 1, ("三月七", 2)),
    (("排英", "2"), "2", 1, ("绯英", 2)),
    (("排英", "2"), "3", 1, None),
    (("排英·特权", "2"), "2", 1, ("排英·特权", 2)),
    (("干冶·刃", "6"), "6", 2, ("千冶·刃", 6)),
    (("银狼LV.999",), "9", 2, ("银狼LV.999", 9)),
    (("飞霄", "3"), "6", 2, None),
    (("飞霄",), None, 2, None),
    (("飞霄", "6"), None, 1, None),
])
def test_shop_quote_uses_visible_prices(texts, price, stars, expected):
    assert shop_quote(labels(*texts), price, stars=stars) == expected


def test_r9u_numeric_name_coin_noise_requires_local_name_and_price(monkeypatch):
    name = "银狼LV.999"
    noisy = labels(name, "Y")
    for price, local in ((None, name), ("3", None), ("3", "银狼LV.99"), ("7", name)):
        assert shop_quote(noisy, price, stars=1, local_name=local) is None
    assert shop_quote(labels(name, "4"), "3", stars=1, local_name=name) is None
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    frame = Frame(image, (*noisy, Label(name, (717, 306)), Label("3", (858, 306))))
    crops = {(575, 282, 612, 333): "3", (379, 288, 537, 324): name}
    monkeypatch.setattr(frame, "read_local", lambda area, **kw: crops.get(area))
    assert [(o.column, o.name, o.cost) for o in frame.offers] == [(0, name, 3), (1, name, 3)]


def test_shop_preserves_visual_column_and_two_star_quote(monkeypatch):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    marker = Image.open("assets/images/screen/currency_wars/s2_shop_two_star.png")
    image.paste(marker, (1262, 69))
    frame = Frame(image, (Label("那刻夏", (1244, 310)),))
    monkeypatch.setattr(frame, "read_local", lambda *a, **k: "3")
    offer, = frame.offers
    assert (offer.column, offer.name, offer.cost, offer.stars) == (3, "那刻夏", 3, 2)
    monkeypatch.setattr(frame, "read_local", lambda *a, **k: None)
    del frame.__dict__["offers"]
    assert not frame.offers


@pytest.mark.parametrize("count", [0, 1, 2, 3])
def test_equipment_frames_ignore_adjacent_card_and_badge(count):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    for center, n in ((x + (x - 960) * .04, count), (x + 142, 3)):
        for i in range(n):
            left = round(center + (i - (n - 1) / 2) * 41.5 - 19)
            draw.rectangle((left, y + 60, left + 37, y + 95), fill=(150, 40, 60),
                           outline=(232, 186, 70), width=2)
            if i == 0:
                draw.rectangle((left - 2, y + 80, left + 14, y + 99), fill=(20, 20, 30))
    frame = Frame(image, ())
    assert frame.card_equipment(Slot("front", 0, (x, y), True)) == count


@pytest.mark.parametrize("side,variant,expected", [
    (1, "pair", 2), (-1, "pair", 2), (1, "open", 1), (1, "neighbor", 1),
    (1, "gold_patch", 1), (1, "centered", 1),
])
def test_mixed_equipment_requires_two_aligned_frames(side, variant, expected):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    draw = ImageDraw.Draw(image)
    # R5c F1：银框中心约 719，金框中心约 761，单独金边宽 36。
    silver = 740 - side * 21 - (42 if variant == "neighbor" else 0)
    gold = 736 if variant == "centered" else 740 + side * 21
    dark = (26, 24, 42)
    draw.rectangle((silver - 19, 465, silver + 19, 500), fill=dark, outline=(155, 151, 180), width=2)
    draw.line((silver - 10, 493, silver + 7, 473), fill=(210, 210, 240), width=6)
    if variant == "open":
        draw.rectangle((silver - 8, 465, silver + 8, 468), fill=dark)
    bottom = 485 if variant == "gold_patch" else 500
    draw.rectangle((gold - 18, 465, gold + 17, bottom), outline=(232, 186, 70), width=2)
    assert Frame(image, ()).card_equipment(Slot("front", 0, (745, 405), True)) == expected


def test_refresh_traits_and_catalog_use_explicit_evidence(monkeypatch):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    frame = Frame(image, (Label("免费刷新还剩10次", (1618, 490)), Label("羁绊：连击", (100, 100)),
                          Label("获得额外连击", (100, 140))))
    monkeypatch.setitem(frame.__dict__, "page", Page.BOARD)
    assert frame.shop_free_refreshes == 10
    assert frame.board_traits == ("连击",)
    marker = Image.open("assets/images/screen/currency_wars/new.png")
    image.paste(marker, (1085, 190))
    assert frame.uncollected_investment_columns == frozenset({1})


def test_conflicting_refresh_counts_are_unknown():
    image = Image.new("RGB", (1920, 1080))
    frame = Frame(image, (Label("免费刷新还剩2次", (1600, 490)), Label("免费刷新还剩3次", (1610, 510))))
    assert frame.shop_free_refreshes is None


def test_stars_ignore_different_color_glow_and_normalize_known_alias():
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    for dx, color in ((-11, (150, 223, 255)), (7, (150, 223, 255)), (24, (250, 211, 120))):
        draw.polygon([(x + dx, y + 32), (x + dx + 6, y + 38),
                      (x + dx, y + 44), (x + dx - 6, y + 38)], fill=color)
    frame = Frame(image, (Label("干冶·刃", (1600, 230)),))
    assert frame.card_stars(Slot("front", 0, (x, y), True)) == 2
    assert frame.employee_name() == "千冶·刃"


def test_special_equipment_frames_and_combined_free_button():
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    draw = ImageDraw.Draw(image)
    for left in (920, 962):
        draw.rectangle((left, 465, left + 37, 502), outline=(70, 225, 255), width=2)
    frame = Frame(image, (Label("免费刷新还剩2次", (1618, 490)),))
    assert frame.card_equipment(Slot("front", 0, (960, 405), True)) == 2
    assert frame.shop_free_refreshes == 2 and frame.shop_refresh_price == 0
    assert frame.refresh_button.point == (1618, 490)


@pytest.mark.parametrize("count", [1, 2, 3])
def test_silver_equipment_counts_tilted_frames(count):
    image = Image.new("RGB", (1920, 1080), (72, 47, 150))
    draw = ImageDraw.Draw(image)
    for i in range(count):
        x = round(739 + (i - (count - 1) / 2) * 42)
        draw.polygon([(x - 17, 465), (x + 21, 465), (x + 18, 500), (x - 20, 500)],
                     fill=(26, 24, 42), outline=(155, 151, 180), width=2)
        draw.line((x - 11, 493, x + 6, 472), fill=(210, 210, 240), width=6)
    assert Frame(image, ()).card_equipment(Slot("front", 0, (745, 405), True)) == count


@pytest.mark.parametrize("variant", ["empty", "open", "neighbor", "solid"])
def test_silver_equipment_requires_closed_occupied_frame_under_target(variant):
    image = Image.new("RGB", (1920, 1080), (72, 47, 150))
    draw = ImageDraw.Draw(image)
    x = 801 if variant == "neighbor" else 739
    draw.rectangle((x - 18, 465, x + 18, 500), outline=(155, 151, 180), width=2,
                   fill=(155, 151, 180) if variant == "solid" else (26, 24, 42))
    if variant != "empty":
        draw.line((x - 11, 493, x + 6, 472), fill=(210, 210, 240), width=6)
    if variant == "open":
        draw.rectangle((x - 8, 464, x + 8, 468), fill=(26, 24, 42))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (745, 405), True)) == 0


@pytest.mark.parametrize("variant", ["battery", "star", "open", "no_frame", "spill", "neighbor",
                                     "extra", "extra_shifted", "cyan"])
def test_gold_icon_inside_silver_equipment_needs_complete_centered_frame(variant):
    image = Image.new("RGB", (1920, 1080), (72, 47, 150))
    draw = ImageDraw.Draw(image)
    silver, dark, gold = (155, 151, 180), (26, 24, 42), (232, 186, 70)
    # R1 图标的金色部分宽 12，F2 宽 29，均不足一件金框的宽度。
    if variant == "star":
        slot, x, y, width = Slot("front", 1, (888, 405), True), 887, 465, 29
    else:
        slot, x, y, width = Slot("back", 0, (605, 667), True), 595, 727, 12
    if variant != "no_frame":
        center = x + 42 if variant == "neighbor" else x
        draw.rectangle((center - 19, y, center + 19, y + 35), fill=dark, outline=silver, width=2)
        draw.line((center - 10, y + 28, center + 7, y + 8), fill=(210, 210, 240), width=6)
        if variant == "open":
            draw.rectangle((center - 8, y, center + 8, y + 3), fill=dark)
    left = x - width // 2
    draw.rectangle((left, y + 10, left + width - 1, y + 19), fill=gold)
    if variant == "spill":
        draw.line((x - 21, y + 9, x - 21, y + 20), fill=gold)
    if variant in ("extra", "extra_shifted"):
        other = x + (43 if variant == "extra_shifted" else 42)
        draw.rectangle((other - 19, y, other + 19, y + 35), outline=silver, width=2, fill=dark)
        draw.line((other - 10, y + 28, other + 7, y + 8), fill=(210, 210, 240), width=6)
    if variant == "cyan":
        draw.rectangle((x - 61, y, x - 24, y + 35), outline=(70, 225, 255), width=2)
    expected = 1 if variant in ("battery", "star") else None
    assert Frame(image, ()).card_equipment(slot) == expected


@pytest.mark.parametrize("stars, cost", [(2, "4"), (3, "11"), (4, "3")])
def test_shop_rejects_impossible_price_for_stars(stars, cost):
    assert shop_quote(labels("飞霄"), cost, stars=stars) is None


def test_three_star_offer_requires_visible_badge_and_separate_quote(monkeypatch):
    frame = Frame(Image.new("RGB", (1920, 1080), (40, 55, 80)),
                  (Label("三星", (475, 89)), Label("飞霄", (360, 310))))
    monkeypatch.setattr(frame, "read_local", lambda *args, **kwargs: "9")
    offer, = frame.offers
    assert (offer.column, offer.stars, offer.cost) == (0, 3, 9)


def test_shop_offers_resolves_downscaled_price_misread_only_on_three_crop_consensus(monkeypatch):
    x = 367 + 269  # col 2 (636)
    base_labels = (Label("乱破", (676, 306)), Label("5", (858, 306)))
    image = Image.new("RGB", (1920, 1080), (40, 55, 80))

    def make_frame(labels_in, readings):
        f = Frame(image, labels_in)
        monkeypatch.setattr(f, "shop_slot_empty", lambda idx: idx != 1)
        it = iter(readings)
        monkeypatch.setattr(f, "read_local", lambda *a, **kw: next(it, None))
        return f

    # 三次局部裁剪均一致读出 "3"，才覆盖整帧缩放误读的 "5"。
    ok_frame = make_frame(base_labels, ["3", "3", "3"])
    offer, = ok_frame.offers
    assert (offer.column, offer.name, offer.cost, offer.stars) == (1, "乱破", 3, 1)

    # 任一局部复核不一致时，仍拒绝该商品列。
    disagree_frame = make_frame(base_labels, ["3", "5", "3"])
    assert disagree_frame.offers == ()

    # 尾部数字不在右侧报价框内（x < 636 + 195）时，不覆盖冲突。
    misplaced_frame = make_frame((Label("乱破", (676, 306)), Label("5", (700, 306))), ["3", "3", "3"])
    assert misplaced_frame.offers == ()


def test_shop_quote_accepts_aha_special_crate_price_six_and_keeps_regular_cap():
    assert shop_quote(labels("阿哈·简易武装箱"), "6", stars=1) == ("阿哈·简易武装箱", 6)
    assert shop_quote(labels("阿哈·进阶武装箱", "12"), "12", stars=1) == ("阿哈·进阶武装箱", 12)
    assert shop_quote(labels("阿哈·简易武装箱", "25"), "25", stars=1) is None
    assert shop_quote(labels("阿哈·简易武装箱", "6"), "8", stars=1) is None
    assert shop_quote(labels("飞霄"), "6", stars=1) is None


def test_r3_shop_catalog_preserves_visual_column():
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    marker = Image.open("assets/images/screen/currency_wars/new.png")
    image.paste(marker, (367 + 269 * 3 + 100, 90))
    image.paste(marker, (375, 700))
    assert Frame(image, ()).uncollected_shop_columns == (4,)


@pytest.mark.parametrize("marks, expected", [([460], {0}), ([1460], {2}), ([], set())])
def test_r3_investment_new_edges_are_local_and_bilateral(marks, expected):
    from tasks.weekly.currency_advisor.investment import _outline

    image = Image.new("RGB", (1920, 1080), (15, 15, 15))
    before = Frame(image.copy(), ())
    draw = ImageDraw.Draw(image)
    for x in marks:
        for side in (-200, 200):
            draw.rectangle((x + side, 300, x + side + 4, 780), fill="white")
    draw.rectangle((760, 300, 780, 780), fill="white")
    draw.rectangle((1140, 400, 1160, 520), fill="white")
    assert _outline(before, Frame(image, ())) == expected


@pytest.mark.parametrize("zone,offset,count", [
    ("bench", -2, 1), ("bench", -11, 0), ("back", -11, 1), ("bench", 40, 0),
])
def test_bench_equipment_uses_card_center_without_board_perspective(zone, offset, count):
    image = Image.new("RGB", (1920, 1080), (24, 22, 40))
    draw = ImageDraw.Draw(image)
    x = 690 + offset
    draw.rectangle((x - 17, 974, x + 17, 1008), outline=(160, 156, 185), width=2)
    draw.line((x - 10, 984, x + 9, 994), fill=(200, 190, 230), width=6)
    assert Frame(image, ()).card_equipment(Slot(zone, 2, (690, 912), True)) == count


@pytest.mark.parametrize("fault", [None, "no_trait", "two_extra", "star_mismatch",
                                   "wrong_cost", "wrong_role", "no_front_danheng"])
def test_field_count_matches_accepts_single_dragon_bond_summon(monkeypatch, fault):
    from tasks.weekly import currency_wars_ui as ui
    from tasks.weekly.currency_wars_strategy import Slot

    slots = (
        tuple(Slot("front", i, (745 + i * 142, 405), True) for i in range(4))
        + tuple(Slot("back", i, (534 + i * 142, 667), True) for i in range(5))
    )
    if fault == "two_extra":
        slots += (Slot("back", 5, (1244, 667), True),)
    labels = () if fault == "no_trait" else (ui.Label("双龙吟", (142, 250)),)
    frame = Frame(Image.new("RGB", (1920, 1080)), labels)

    def card_cost(slot):
        if slot.zone == "front" and slot.index == 3:
            return 4 if fault == "no_front_danheng" else 5
        if slot.zone == "back" and slot.index == 4:
            return 4 if fault == "wrong_cost" else 5
        return 2

    def card_role(slot):
        if slot.zone == "front" and slot.index == 3:
            return (True, False)
        if slot.zone == "back" and slot.index == 4:
            return (True, True) if fault == "wrong_role" else (False, True)
        return (True, True)

    def card_stars(slot, *, separate_glow=True):
        if slot.zone == "front" and slot.index == 3:
            return 2 if fault == "star_mismatch" else 1
        return 1

    monkeypatch.setattr(frame, "card_cost", card_cost)
    monkeypatch.setattr(frame, "card_role", card_role)
    monkeypatch.setattr(frame, "card_stars", card_stars)
    assert frame._matches_field(8, slots) is (fault is None)


@pytest.mark.parametrize("count", [0, 1, 3])
def test_privileged_equipment_boxes_counted_under_highlight_glow(count):
    image = Image.new("RGB", (1920, 1080), (66, 44, 150))
    draw = ImageDraw.Draw(image)
    x, y = 818, 667
    center = x + (x - 960) * 0.04
    # 模拟克拉拉顶部橙色高亮条（y+53..y+64），空槽不应误判。
    draw.rectangle((round(center - 64), y + 53, round(center + 64), y + 64), fill=(245, 130, 50))
    for i in range(count):
        cx = round(center + (i - (count - 1) / 2) * 41.5)
        draw.rectangle((cx - 19, y + 63, cx + 18, y + 99), fill=(110, 155, 220),
                       outline=(65, 145, 250), width=3)
        # 内部图案对比度 + 右下角蓝色角标与白色 V 徽标。
        draw.ellipse((cx - 10, y + 71, cx + 6, y + 87), fill=(80, 195, 150))
        draw.polygon([(cx + 1, y + 98), (cx + 18, y + 82), (cx + 18, y + 98)], fill=(45, 105, 240))
        draw.line((cx + 5, y + 86, cx + 11, y + 96, cx + 17, y + 84), fill=(248, 250, 255), width=4)
        if count == 3 and i == 2:
            # 模拟第 3 格左下角深色“0”角标。
            draw.rectangle((cx - 21, y + 83, cx - 8, y + 99), fill=(22, 22, 30))
    assert Frame(image, ()).card_equipment(Slot("back", 2, (x, y), True)) == count


@pytest.mark.parametrize("variant, expected", [("pair", 2), ("open", 1), ("solid", 1)])
def test_pale_gold_bright_icon_pairs_with_gold_equipment(variant, expected):
    image = Image.new("RGB", (1920, 1080), (75, 62, 162))
    draw = ImageDraw.Draw(image)
    x, y = 1173, 405
    center = x + (x - 960) * 0.04
    gold_cx = round(center - 21)
    pale_cx = round(center + 21)
    draw.rectangle((gold_cx - 19, y + 60, gold_cx + 18, y + 95), fill=(195, 130, 80),
                   outline=(232, 186, 70), width=2)
    pale = (214, 202, 186)
    fill = pale if variant == "solid" else (225, 232, 240)
    draw.rectangle((pale_cx - 19, y + 60, pale_cx + 19, y + 96), fill=fill, outline=pale, width=3)
    if variant != "solid":
        draw.ellipse((pale_cx - 12, y + 68, pale_cx + 10, y + 88), fill=(55, 115, 235))
        draw.line((pale_cx - 8, y + 84, pale_cx + 8, y + 70), fill=(250, 252, 255), width=4)
    if variant == "open":
        draw.rectangle((pale_cx - 10, y + 59, pale_cx + 10, y + 64), fill=(75, 62, 162))
    assert Frame(image, ()).card_equipment(Slot("front", 3, (x, y), True)) == expected


def test_privileged_equipment_count_overrides_split_gold_groups():
    image = Image.new("RGB", (1920, 1080), (66, 44, 150))
    draw = ImageDraw.Draw(image)
    x, y = 818, 667
    center = x + (x - 960) * 0.04
    for i in range(3):
        cx = round(center + (i - 1) * 41.5)
        draw.rectangle((cx - 19, y + 63, cx + 18, y + 99), fill=(110, 155, 220),
                       outline=(65, 145, 250), width=3)
        draw.ellipse((cx - 10, y + 71, cx + 6, y + 87), fill=(80, 195, 150))
        draw.polygon([(cx + 1, y + 98), (cx + 18, y + 82), (cx + 18, y + 98)], fill=(45, 105, 240))
        draw.line((cx + 5, y + 86, cx + 11, y + 96, cx + 17, y + 84), fill=(248, 250, 255), width=4)
    # 模拟两段独立金边同时落入 center±12，导致 len(matches) == 2。
    draw.rectangle((round(center - 58), y + 66, round(center - 10), y + 70), fill=(235, 180, 50))
    draw.rectangle((round(center + 10), y + 66, round(center + 16), y + 70), fill=(235, 180, 50))
    assert Frame(image, ()).card_equipment(Slot("back", 2, (x, y), True)) == 3


def test_mixed_equipment_pair_ignores_gold_box_also_matched_as_silver():
    image = Image.new("RGB", (1920, 1080), (75, 62, 162))
    draw = ImageDraw.Draw(image)
    x, y = 1173, 405
    center = x + (x - 960) * 0.04
    left_cx, right_cx = round(center - 21), round(center + 21)
    pale = (214, 202, 186)
    # 左框：浅金外框（也命中 silver 掩码）+ 内部金色图案（命中 gold 掩码与 colored 轮廓）。
    draw.rectangle((left_cx - 19, y + 60, left_cx + 19, y + 96), fill=(225, 232, 240), outline=pale, width=3)
    draw.rectangle((left_cx - 16, y + 62, left_cx + 16, y + 94), fill=(232, 186, 70))
    # 右框：浅金成品框（仅命中 silver 掩码）。
    draw.rectangle((right_cx - 19, y + 60, right_cx + 19, y + 96), fill=(225, 232, 240), outline=pale, width=3)
    draw.ellipse((right_cx - 12, y + 68, right_cx + 10, y + 88), fill=(55, 115, 235))
    draw.line((right_cx - 8, y + 84, right_cx + 8, y + 70), fill=(250, 252, 255), width=4)
    assert Frame(image, ()).card_equipment(Slot("front", 3, (x, y), True)) == 2


@pytest.mark.parametrize("lifted", [True, False])
def test_lifted_back_row_card_compensates_role_and_stars(lifted):
    image = Image.new("RGB", (1920, 1080), (75, 62, 162))
    draw = ImageDraw.Draw(image)
    x, y = 1102, 667
    shift = 12 if lifted else 0
    if lifted:
        draw.rectangle((x - 45, y - 77, x + 45, y - 75), fill=(250, 250, 255))
        draw.rectangle((x - 45, y + 46, x + 45, y + 48), fill=(250, 250, 255))
    # 角色右上角仅后排图标（上空下实），按 shift 绘入。
    ry = y - shift
    draw.rectangle((x + 38, ry - 57, x + 50, ry - 31), fill=(20, 20, 24))
    draw.rectangle((x + 41, ry - 44, x + 47, ry - 36), fill=(245, 245, 250))
    # 两颗金色星标，按 shift 绘入。
    for dx in (-9, 9):
        sx = x + dx
        sy = ry + 37
        draw.polygon([(sx, sy - 6), (sx + 6, sy), (sx, sy + 6), (sx - 6, sy)], fill=(250, 215, 95))
    frame = Frame(image, ())
    slot = Slot("back", 4, (x, y), True)
    assert frame.card_role(slot) == (False, True)
    assert frame.card_stars(slot, separate_glow=True) == 2


def test_dimmed_blue_stars_recover_via_soft_blue_fallback():
    image = Image.new("RGB", (1920, 1080), (45, 42, 70))
    draw = ImageDraw.Draw(image)
    x, y = 1173, 405
    for dx in (-7, 9):
        sx, sy = x + dx, y + 37
        # 柔和蓝星外圈（低于 228/202 原高亮阈值）与极小亮核（面积 < 21）。
        draw.polygon([(sx, sy - 6), (sx + 6, sy), (sx, sy + 6), (sx - 6, sy)], fill=(155, 190, 218))
        draw.rectangle((sx - 1, sy - 1, sx + 1, sy + 1), fill=(210, 232, 250))
    assert Frame(image, ()).card_stars(Slot("front", 3, (x, y), True), separate_glow=True) == 2


def test_partial_strict_blue_star_recovers_full_pair_via_soft_blue():
    image = Image.new("RGB", (1920, 1080), (45, 42, 70))
    draw = ImageDraw.Draw(image)
    x, y = 1173, 405
    # 左星仅通过柔和蓝阈值；右星通过严格蓝阈值。
    lx, rx, sy = x - 7, x + 9, y + 37
    draw.polygon([(lx, sy - 6), (lx + 6, sy), (lx, sy + 6), (lx - 6, sy)], fill=(155, 190, 218))
    draw.rectangle((lx - 1, sy - 1, lx + 1, sy + 1), fill=(210, 232, 250))
    draw.polygon([(rx, sy - 6), (rx + 6, sy), (rx, sy + 6), (rx - 6, sy)], fill=(150, 223, 250))
    assert Frame(image, ()).card_stars(Slot("front", 3, (x, y), True), separate_glow=True) == 2


@pytest.mark.parametrize("texts,price,stars,local_name,expected", [
    (("光", "3"), "3", 1, "爻光", ("爻光", 3)),
    (("光3",), None, 1, "爻光", ("爻光", 3)),
    (("光", "9"), "9", 2, "爻光", ("爻光", 9)),
    (("?光", "3"), "3", 1, "爻光", ("爻光", 3)),
])
def test_shop_quote_local_name_recovers_truncated_rare_char(texts, price, stars, local_name, expected):
    assert shop_quote(labels(*texts), price, stars=stars, local_name=local_name) == expected


@pytest.mark.parametrize("texts,price,stars,local_name", [
    (("光", "3"), "3", 1, "镜流"),
    (("光", "4"), "3", 1, "爻光"),
    (("飞霄", "2", "+"), "3", 1, "飞霄"),
    (("银狼LV.999+",), "3", 1, "银狼LV.999"),
    (("光",), None, 2, "爻光"),
])
def test_shop_quote_local_name_keeps_price_and_fragment_guards(texts, price, stars, local_name):
    assert shop_quote(labels(*texts), price, stars=stars, local_name=local_name) is None


def test_frame_offers_rereads_truncated_shop_name_only_on_failure(monkeypatch):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    col0_x = 367
    col4_x = 367 + 269 * 4
    frame = Frame(image, (
        Label("忘归人", (col0_x + 52, 306)),
        Label("1", (col0_x + 223, 306)),
        Label("光", (col4_x + 40, 306)),
        Label("3", (col4_x + 223, 306)),
    ))
    calls = []

    def fake_read_local(area, *args, **kwargs):
        calls.append(area)
        if area == (col0_x + 208, 282, col0_x + 245, 333):
            return "1"
        if area == (col4_x + 208, 282, col4_x + 245, 333):
            return "3"
        if area == (col4_x + 12, 288, col4_x + 170, 324):
            return "爻光"
        return None

    monkeypatch.setattr(frame, "read_local", fake_read_local)
    offers = frame.offers
    assert [(o.column, o.name, o.cost, o.stars) for o in offers] == [
        (0, "忘归人", 1, 1),
        (4, "爻光", 3, 1),
    ]
    assert (col4_x + 12, 288, col4_x + 170, 324) in calls
    assert (col0_x + 12, 288, col0_x + 170, 324) not in calls


def test_shop_quote_local_name_recovers_empty_labels_with_local_price():
    assert shop_quote((), "4", stars=1, local_name="藿藿") == ("藿藿", 4)
    assert shop_quote((), None, stars=1, local_name="藿藿") is None
    assert shop_quote((), "12", stars=2, local_name="藿藿") == ("藿藿", 12)


def test_frame_offers_rereads_non_empty_shop_slot_when_full_frame_labels_empty(monkeypatch):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    draw = ImageDraw.Draw(image)
    col0_x = 367
    col2_x = 367 + 269 * 2
    # 为第 3 列卡面绘制高对比纹理，其余无标签列保持纯色。
    draw.rectangle((col2_x + 20, 78, col2_x + 120, 185), fill=(220, 210, 190))
    draw.rectangle((col2_x + 120, 78, col2_x + 221, 185), fill=(40, 120, 160))
    frame = Frame(image, (
        Label("绯英", (col0_x + 40, 306)),
        Label("2", (col0_x + 223, 306)),
    ))
    calls = []
    col2_price = "4"

    def fake_read_local(area, *args, **kwargs):
        calls.append(area)
        if area == (col0_x + 208, 282, col0_x + 245, 333):
            return "2"
        if area == (col2_x + 208, 282, col2_x + 245, 333):
            return col2_price
        if area == (col2_x + 12, 288, col2_x + 170, 324):
            return "藿藿"
        return None

    monkeypatch.setattr(frame, "read_local", fake_read_local)
    offers = frame.offers
    assert [(o.column, o.name, o.cost, o.stars) for o in offers] == [
        (0, "绯英", 2, 1),
        (2, "藿藿", 4, 1),
    ]
    assert (col2_x + 208, 282, col2_x + 245, 333) in calls
    assert (col2_x + 12, 288, col2_x + 170, 324) in calls
    assert (col0_x + 12, 288, col0_x + 170, 324) not in calls
    for idx in (1, 3, 4):
        ox = 367 + 269 * idx
        assert (ox + 208, 282, ox + 245, 333) not in calls

    # 报价为空时不应多余复读姓名区，且应跳过该列。
    calls.clear()
    col2_price = None
    del frame.__dict__["offers"]
    assert [(o.column, o.name, o.cost, o.stars) for o in frame.offers] == [(0, "绯英", 2, 1)]
    assert (col2_x + 12, 288, col2_x + 170, 324) not in calls


@pytest.mark.parametrize("texts,price,local_name,expected", [
    (("藿蕾", "4"), "4", None, ("藿藿", 4)),
    (("蕾藿", "4"), "4", None, ("藿藿", 4)),
    (("蕾蕾", "4"), "4", None, ("藿藿", 4)),
    ((), "4", "藿蕾", ("藿藿", 4)),
    ((), "4", "蕾藿", ("藿藿", 4)),
])
def test_shop_quote_normalizes_huohuo_ocr_confusion(texts, price, local_name, expected):
    assert shop_quote(labels(*texts), price, stars=1, local_name=local_name) == expected


def test_board_level_uses_tight_local_crop_before_wide_fallback(monkeypatch):
    from tasks.weekly import currency_wars_ui as ui

    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    frame = Frame(image, (
        Label("购买经验", (298, 864)),
        Label("Lv.", (284, 919)),
    ))
    calls = []

    def fake_local(area, *args, **kwargs):
        calls.append(area)
        return "Lv.9" if area == ui.BOARD_LEVEL_LOCAL else None

    monkeypatch.setattr(frame, "read_local", fake_local)
    assert frame.level == 9
    assert calls == [ui.BOARD_LEVEL_LOCAL]

    del frame.__dict__["level"]
    calls.clear()

    def fake_fallback(area, *args, **kwargs):
        calls.append(area)
        return "Lv.10" if area == ui.BOARD_LEVEL else None

    monkeypatch.setattr(frame, "read_local", fake_fallback)
    assert frame.level == 10
    assert ui.BOARD_LEVEL_LOCAL in calls and ui.BOARD_LEVEL in calls


def test_board_level_rereads_low_confidence_full_frame_label(monkeypatch):
    from tasks.weekly import currency_wars_ui as ui

    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    low = Frame(image, (
        Label("购买经验", (298, 864)),
        Label("LV.7", (292, 920), 0.87),
    ))
    monkeypatch.setattr(low, "read_local", lambda area, *a, **kw: "Lv.9" if area == ui.BOARD_LEVEL_LOCAL else None)
    assert low.level == 9

    del low.__dict__["level"]
    monkeypatch.setattr(low, "read_local", lambda area, *a, **kw: None)
    assert low.level == 7

    high = Frame(image, (
        Label("购买经验", (298, 864)),
        Label("Lv.7", (292, 920), 0.99),
    ))
    called = []
    monkeypatch.setattr(high, "read_local", lambda area, *a, **kw: called.append(area))
    assert high.level == 7
    assert called == []


def test_card_role_recognizes_cyan_ranger_squares():
    image = Image.new("RGB", (1920, 1080), (20, 20, 30))
    draw = ImageDraw.Draw(image)
    # 前排青色实心方块（丹恒·饮月巡海游侠）
    fx, fy = 1173, 405
    draw.rectangle((fx + 41, fy - 53, fx + 47, fy - 47), fill=(40, 225, 220))
    # 后排青色实心方块（不死途巡海游侠）
    rx, ry = 1386, 667
    draw.rectangle((rx + 41, ry - 41, rx + 47, ry - 35), fill=(40, 225, 220))
    frame = Frame(image, ())
    assert frame.card_role(Slot("front", 3, (fx, fy), True)) == (True, False)
    assert frame.card_role(Slot("back", 6, (rx, ry), True)) == (False, True)


def test_card_cost_recovers_warm_gold_five_cost_bar():
    image = Image.new("RGB", (1920, 1080), (20, 20, 30))
    draw = ImageDraw.Draw(image)
    x, y = 1173, 405
    draw.rectangle((x - 40, y + 50, x - 24, y + 58), fill=(245, 152, 77))
    draw.rectangle((x + 23, y + 50, x + 38, y + 58), fill=(235, 140, 81))
    assert Frame(image, ()).card_cost(Slot("front", 3, (x, y), True)) == 5


def test_equipment_count_recognizes_gold_flanked_middle_item_triple():
    image = Image.new("RGB", (1920, 1080), (25, 22, 42))
    draw = ImageDraw.Draw(image)
    x, y = 1173, 405
    center = x + (x - 960) * 0.04
    for cx in (round(center - 41.5), round(center + 41.5)):
        draw.rectangle((cx - 18, y + 66, cx + 18, y + 98), fill=(210, 155, 70))
    # 中间非金成品槽（高亮蓝灰图案）
    mc = round(center)
    draw.rectangle((mc - 16, y + 64, mc + 16, y + 98), fill=(125, 145, 195))
    draw.ellipse((mc - 10, y + 70, mc + 10, y + 90), fill=(235, 240, 255))
    assert Frame(image, ()).card_equipment(Slot("front", 3, (x, y), True)) == 3

    # 中间改回暗底时不应误判为 3 件。
    draw.rectangle((mc - 16, y + 64, mc + 16, y + 98), fill=(25, 22, 42))
    assert Frame(image, ()).card_equipment(Slot("front", 3, (x, y), True)) != 3


def test_card_cost_recovers_cyan_aura_tinted_five_cost_bar():
    image = Image.new("RGB", (1920, 1080), (20, 20, 30))
    draw = ImageDraw.Draw(image)
    x, y = 1102, 667
    # 边界过渡行（接近 1 费灰，不应阻断命中行的他档距离判断）
    draw.rectangle((x - 40, y + 50, x - 24, y + 50), fill=(134, 127, 92))
    draw.rectangle((x + 23, y + 50, x + 38, y + 50), fill=(134, 127, 92))
    draw.rectangle((x - 40, y + 56, x - 24, y + 56), fill=(155, 166, 136))
    draw.rectangle((x + 23, y + 56, x + 38, y + 56), fill=(155, 166, 136))
    # 青色护盾光晕下的 5 费底栏
    draw.rectangle((x - 40, y + 51, x - 24, y + 54), fill=(175, 165, 108))
    draw.rectangle((x + 23, y + 51, x + 38, y + 54), fill=(175, 165, 108))
    assert Frame(image, ()).card_cost(Slot("back", 4, (x, y), True)) == 5

    # 灰色 1 费底栏不应误判为 5 费。
    draw.rectangle((x - 40, y + 50, x - 24, y + 56), fill=(128, 131, 148))
    draw.rectangle((x + 23, y + 50, x + 38, y + 56), fill=(128, 131, 148))
    assert Frame(image, ()).card_cost(Slot("back", 4, (x, y), True)) == 1


def test_silver_equipment_box_inside_wide_cyan_aura_contour():
    image = Image.new("RGB", (1920, 1080), (25, 22, 42))
    draw = ImageDraw.Draw(image)
    x, y = 1102, 667
    center = x + (x - 960) * 0.04
    # 模拟 150x37 宽幅青灰护盾光晕轮廓（pw > 60）包裹单件银框基础装备。
    draw.rectangle((round(center - 75), y + 60, round(center + 75), y + 97), fill=(145, 175, 175))
    # 内部 38x34 暗底装备槽 + 高对比度图案
    bx, by = round(center - 19), y + 62
    draw.rectangle((bx, by, bx + 37, by + 33), fill=(30, 35, 45))
    draw.ellipse((bx + 8, by + 6, bx + 29, by + 27), fill=(215, 195, 120))
    assert Frame(image, ()).card_equipment(Slot("back", 4, (x, y), True)) == 1

    # 无图案对比度的纯暗空洞不应误判为装备。
    draw.rectangle((bx, by, bx + 37, by + 33), fill=(30, 35, 45))
    assert Frame(image, ()).card_equipment(Slot("back", 4, (x, y), True)) == 0


def test_card_role_ignores_bright_outlined_hollow_square():
    image = Image.new("RGB", (1920, 1080), (8, 8, 10))
    draw = ImageDraw.Draw(image)
    x, y = 440, 912
    left = x + 36 - 4
    # 上方实心白块（前台推荐）
    draw.rectangle((left, y - 54, left + 8, y - 47), fill=(236, 236, 236))
    # 下方亮框空心块（后台不推荐）：顶底亮边 191，左右 1px 亮边 190，内部深暗 (8, 9, 11)
    draw.rectangle((left, y - 43, left + 8, y - 35), fill=(8, 9, 11), outline=(191, 191, 191))
    assert Frame(image, ()).card_role(Slot("bench", 0, (x, y), True)) == (True, False)


def test_board_traits_reads_left_panel_official_s2_traits(monkeypatch):
    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    frame = Frame(image, (
        Label("双龙吟", (142, 250)),
        Label("1/2", (131, 284)),
        Label("群攻", (131, 586)),
        Label("开拓银轨", (154, 670)),
        Label("获得额外连击", (150, 720)),
        Label("黄金大饭店", (900, 300)),  # 左侧羁绊栏外，不应混入
    ))
    monkeypatch.setitem(frame.__dict__, "page", Page.BOARD)
    assert frame.board_traits == ("双龙吟", "群攻", "开拓银轨")
    monkeypatch.setitem(frame.__dict__, "page", Page.SHOP)
    assert frame.board_traits == ("双龙吟", "群攻", "开拓银轨")


def test_board_traits_normalizes_ocr_alias_and_shop_read_visible_keeps_traits(monkeypatch):
    from tasks.weekly.currency_advisor import adapter

    image = Image.new("RGB", (1920, 1080), (35, 30, 74))
    frame = Frame(image, (
        Label("云上五晓", (142, 250)),
        Label("召唤", (131, 334)),
    ))
    monkeypatch.setitem(frame.__dict__, "page", Page.BOARD)
    assert frame.board_traits == ("云上五骁", "召唤")

    shop_frame = Frame(image, (
        Label("收起", (1618, 969)),
        Label("免费刷新还剩1次", (1618, 490)),
        Label("云上五晓", (142, 250)),
        Label("召唤", (131, 334)),
    ))
    monkeypatch.setitem(shop_frame.__dict__, "page", Page.SHOP)
    monkeypatch.setattr(shop_frame, "shop_slot_empty", lambda idx: True)
    monkeypatch.setitem(shop_frame.__dict__, "stage", "1-1")
    monkeypatch.setitem(shop_frame.__dict__, "gold", 4)
    monkeypatch.setitem(shop_frame.__dict__, "squad_health", 80)
    monkeypatch.setitem(shop_frame.__dict__, "level", 3)
    state = adapter.read_visible(shop_frame)
    assert state.page == "SHOP" and state.traits == ("云上五骁", "召唤")
    assert state.hp is None


def test_equipment_count_recognizes_warm_champagne_border_with_stack_badge():
    image = Image.new("RGB", (1920, 1080), (68, 50, 145))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    center = round(x + (x - 960) * 0.04)
    left, top, right, bottom = center - 19, y + 60, center + 19, y + 96
    # 暖香槟金顶边 (ptp=83) + 灰香槟侧/底边，左下角模拟「0」层数角标 2px 暗描边缺口。
    draw.rectangle((left, top, right, bottom), fill=(65, 45, 55), outline=(180, 165, 160), width=2)
    draw.rectangle((left, top, right, top + 2), fill=(242, 213, 159))
    draw.rectangle((left + 1, bottom - 3, left + 3, bottom + 1), fill=(68, 50, 145))
    draw.rectangle((left + 8, top + 8, right - 8, bottom - 8), fill=(175, 65, 95))
    draw.ellipse((left + 12, top + 12, right - 12, bottom - 12), fill=(235, 225, 215))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) == 1

    # 低对比度纯色内部不应误判为装备。
    draw.rectangle((left + 3, top + 3, right - 3, bottom - 3), fill=(120, 120, 125))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) == 0


def test_card_stars_separates_three_bright_cyan_halo_stars_with_dim_glow_bridge():
    image = Image.new("RGB", (1920, 1080), (45, 55, 85))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    # 模拟星间较暗蓝晕连接第 1、2 颗星（b<228，会在 soft_blue 下将两颗星粘连丢弃）。
    draw.rectangle((725, 441, 742, 446), fill=(160, 195, 212))
    for i, cx in enumerate((725, 742, 759)):
        outer = (222, 248, 254) if i == 1 else (185, 225, 245)
        core = (222, 248, 254) if i == 1 else (218, 246, 252)
        draw.ellipse((cx - 5, 438, cx + 5, 448), fill=outer)
        draw.ellipse((cx - 3, 440, cx + 3, 446), fill=core)
    assert Frame(image, ()).card_stars(Slot("front", 0, (x, y), True), separate_glow=True) == 3


def test_equipment_count_accepts_narrow_internal_gold_inside_aligned_silver_pair():
    image = Image.new("RGB", (1920, 1080), (40, 35, 70))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    center = x + (x - 960) * 0.04
    for i, cx in enumerate((round(center - 20.75), round(center + 20.75))):
        left, top, right, bottom = cx - 19, y + 60, cx + 19, y + 96
        draw.rectangle((left, top, right, bottom), fill=(45, 38, 52), outline=(185, 185, 190), width=2)
        draw.ellipse((cx - 8, top + 8, cx + 8, bottom - 8), fill=(195, 190, 200))
        if i == 1:
            # 右框内部含宽约 25px 的金色图案（延伸到 center+12 内触发 matches，但严格位于框内）。
            draw.rectangle((left + 6, y + 72, left + 30, y + 86), fill=(215, 165, 75))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) == 2

    # 框外三件装备范围内出现额外金边时应返回 None。
    draw.rectangle((round(center - 56), y + 72, round(center - 50), y + 86), fill=(215, 165, 75))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) is None


def test_card_stars_promotes_centered_three_bright_cyan_stars_over_offcenter_two():
    image = Image.new("RGB", (1920, 1080), (45, 55, 85))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    for i, cx in enumerate((725, 742, 759)):
        # 左侧星核青白（b-r=32），严格 b-r>35 下仅剩右侧两枚星组成偏心 2 星排。
        color = (222, 248, 254) if i == 0 else (185, 225, 245)
        draw.ellipse((cx - 5, 438, cx + 5, 448), fill=color)
    assert Frame(image, ()).card_stars(Slot("front", 0, (x, y), True), separate_glow=True) == 3


def test_equipment_count_warm_border_relaxes_single_edge_for_stack_badge():
    image = Image.new("RGB", (1920, 1080), (68, 50, 145))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    center = x + (x - 960) * 0.04
    for i, cx in enumerate((round(center - 41.5), round(center), round(center + 41.5))):
        left, top, right, bottom = cx - 19, y + 60, cx + 19, y + 96
        draw.rectangle((left, top, right, bottom), fill=(65, 45, 55), outline=(180, 165, 160), width=2)
        draw.rectangle((left, top, right, top + 2), fill=(242, 213, 159))
        draw.rectangle((left + 8, top + 8, right - 8, bottom - 8), fill=(175, 65, 95))
        draw.ellipse((left + 12, top + 12, right - 12, bottom - 12), fill=(235, 225, 215))
        if i == 0:
            # 模拟左下角「0」角标遮挡约 21% 左边（覆盖率 ~0.79，其余三边 >= 0.90）。
            draw.rectangle((left, bottom - 10, left + 3, bottom - 4), fill=(68, 50, 145))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) == 3

    # 同一框有两条边跌破 0.85 或任一边跌破 0.70 时应拒绝。
    cx = round(center - 41.5)
    left, top, right, bottom = cx - 19, y + 60, cx + 19, y + 96
    draw.rectangle((left, bottom - 14, left + 3, bottom - 4), fill=(68, 50, 145))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) != 3


@pytest.mark.parametrize("shift,expected", [(0, True), (12, False)])
def test_r9x_equipment_pair_needs_centered_seam_and_outer_edges(shift, expected):
    import numpy as np
    from tasks.weekly.currency_advisor.edge_perception import _aligned_equipment_pair

    band = np.zeros((34, 220, 3), dtype=np.int16)
    for x in (69 + shift, 110 + shift):
        band[:, x:x + 41:3] = (210, 140, 230)
    gold = np.zeros(band.shape[:2], dtype=bool)
    assert _aligned_equipment_pair(band, 110, gold) is expected
    gold[:, 55] = True
    assert not _aligned_equipment_pair(band, 110, gold)


@pytest.mark.parametrize("count,side", [(2, -1), (2, 1), (3, -1), (3, 1)])
def test_live10_mixed_equipment_row_counts_all_frames(count, side):
    image = Image.new("RGB", (1920, 1080), (40, 35, 70))
    draw = ImageDraw.Draw(image)
    x, y = 745, 405
    center = x + (x - 960) * .04
    for i in range(count):
        cx = round(center + side * (i - (count - 1) / 2) * 41.5)
        edge = (232, 186, 70) if i == 0 else (185, 185, 190)
        draw.rectangle((cx-19, y+60, cx+19, y+96), fill=(45, 38, 52), outline=edge, width=2)
        draw.ellipse((cx-8, y+67, cx+8, y+89), fill=(195, 190, 200))
        if i == 0:
            draw.rectangle((cx-16, y+68, cx+16, y+90), fill=(215, 165, 75))
    assert Frame(image, ()).card_equipment(Slot("front", 0, (x, y), True)) == count


def test_live10_triple_frame_reconstruction_needs_both_seams_and_texture():
    import numpy as np
    from tasks.weekly.currency_advisor.edge_perception import _three_frame_edges
    image = Image.new("RGB", (220, 52), (30, 35, 74))
    draw = ImageDraw.Draw(image)
    for x in (68, 110, 152):
        draw.rectangle((x-19, 6, x+19, 42), fill=(45, 38, 52), outline=(200, 190, 170), width=2)
        draw.ellipse((x-8, 13, x+8, 35), fill=(195, 190, 200))
    assert _three_frame_edges(np.asarray(image), 110)
    draw.rectangle((125, 0, 137, 51), fill=(45, 38, 52))
    assert not _three_frame_edges(np.asarray(image), 110)


@pytest.mark.parametrize("silver,precision", [(True, True), (True, False), (False, True), (False, False)])
def test_live10_native_size_wrenches_are_distinct(silver, precision):
    image = Image.new("RGB", (1920, 1080), (41, 43, 83))
    for present, asset, x in [(silver, "s2_wrench.png", 1844), (precision, "s2_precision_wrench.png", 1767)]:
        if present:
            with Image.open("assets/images/screen/currency_wars/" + asset) as icon:
                image.paste(icon.convert("RGB"), (x - icon.width // 2, 163 - icon.height // 2))
    frame = Frame(image, ())
    assert frame._toolbar_tool("s2_wrench.png") == ((1844, 163) if silver else None)
    assert frame._toolbar_tool("s2_precision_wrench.png") == ((1767, 163) if precision else None)


@pytest.mark.parametrize("side", [-1, 1])
def test_live10_offset_double_gold_needs_third_frame(side):
    image = Image.new("RGB", (1920, 1080), (45, 35, 75))
    draw = ImageDraw.Draw(image)
    slot = Slot("front", 0, (745, 405), True)
    for offset in (-1, 0, 1):
        x = round(736 + side * offset * 41.5)
        border = (240, 181, 65) if offset < 1 else (160, 106, 165)
        draw.rectangle((x-19, 464, x+19, 500), fill=(36, 31, 46), outline=border, width=3)
        draw.ellipse((x-9, 470, x+9, 490), fill=(212, 215, 235))
        if offset == 0:
            assert Frame(image, ()).card_equipment(slot) != 3
    assert Frame(image, ()).card_equipment(slot) == 3


@pytest.mark.parametrize("side", [-1, 1])
def test_back_row_offset_double_gold_needs_third_frame(side):
    image = Image.new("RGB", (1920, 1080), (45, 35, 75))
    draw = ImageDraw.Draw(image)
    x0, y0 = 605, 667
    center = x0 + (x0 - 960) * 0.04
    slot = Slot("back", 0, (x0, y0), True)
    for offset in (-1, 0, 1):
        x = round(center + side * offset * 41.5)
        border = (240, 181, 65) if offset < 1 else (160, 106, 165)
        draw.rectangle((x - 19, y0 + 59, x + 19, y0 + 95), fill=(36, 31, 46), outline=border, width=3)
        draw.ellipse((x - 9, y0 + 65, x + 9, y0 + 85), fill=(212, 215, 235))
        if offset == 0:
            assert Frame(image, ()).card_equipment(slot) != 3
    assert Frame(image, ()).card_equipment(slot) == 3


def test_equipment_count_detects_warm_bordered_item_inside_wide_ornament():
    x0, y0 = 1244, 667
    center = round(x0 + (x0 - 960) * 0.04)
    slot = Slot("back", 5, (x0, y0), True)

    def make_scene(*, dark_bg=True, broken_edge=False):
        image = Image.new("RGB", (1920, 1080), (68, 50, 145))
        draw = ImageDraw.Draw(image)
        # 宽金色装饰带（如双龙吟祥云底纹）与居中装备暖香槟边框相连
        draw.rectangle((center - 78, y0 + 59, center + 78, y0 + 98), fill=(195, 182, 130))
        inner_fill = (20, 26, 40) if dark_bg else (160, 155, 135)
        draw.rectangle((center - 20, y0 + 62, center + 20, y0 + 95), fill=inner_fill)
        # 模拟天基轨道炮：蓝白高对比度图标在深黑宇宙底上
        draw.polygon([(center - 14, y0 + 82), (center + 14, y0 + 68), (center + 10, y0 + 90)], fill=(120, 200, 255))
        draw.ellipse((center - 6, y0 + 73, center + 6, y0 + 85), fill=(245, 250, 255))
        if broken_edge:
            # 模拟一条边完全断开，必须拒绝
            draw.rectangle((center - 12, y0 + 58, center + 12, y0 + 63), fill=(68, 50, 145))
        return Frame(image, ())

    assert make_scene().card_equipment(slot) == 1
    assert make_scene(dark_bg=False).card_equipment(slot) == 0
    assert make_scene(broken_edge=True).card_equipment(slot) == 0


@pytest.mark.parametrize("index", range(5))
@pytest.mark.parametrize("stamp", ["卖掉了！", "卖掉了!", "卖掉了", "卖 掉 了 ！"])
def test_sold_stamp_is_column_local_and_preserves_slot_numbers(index, stamp):
    from tasks.weekly.currency_advisor.receipt_reader import inspect_shop_slots

    image = Image.new("RGB", (1920, 1080), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    for col in range(5):
        x = 367 + 269 * col
        draw.rectangle((x+40, 155, x+202, 225), fill=(95, 95, 95))
    frame = Frame(image, (Label(stamp, (367 + 269 * index + 119, 196)),))
    frame.__dict__["offers"] = ()
    assert not super(Frame, frame).shop_slot_empty(index)
    slots = inspect_shop_slots(frame)
    assert [s.column for s in slots if s.status == "empty"] == [index + 1]
    assert sum(s.status == "unknown" for s in slots) == 4


@pytest.mark.parametrize("fault", ["missing", "partial", "other_text", "price", "name", "bright_card", "footer"])
def test_sold_stamp_ambiguous_column_stays_unknown(fault):
    image = Image.new("RGB", (1920, 1080), (20, 20, 20))
    draw = ImageDraw.Draw(image)
    draw.rectangle((945, 155, 1107, 225), fill=(95, 95, 95))
    text = {"missing": "", "partial": "卖掉", "other_text": "已经卖掉了！"}.get(fault, "卖掉了！")
    marks = [Label(text, (1024, 196))]
    if fault in ("price", "name"):
        marks.append(Label("3" if fault == "price" else "风堇", (1080, 305)))
    if fault == "bright_card":
        draw.rectangle((935, 80, 1110, 150), fill="white")
    if fault == "footer":
        draw.rectangle((945, 295, 1110, 312), fill="white")
    assert not Frame(image, tuple(marks)).shop_slot_empty(2)


@pytest.mark.parametrize("opening", [False, True])
def test_reward_ignores_extended_toolbar_and_unsafe_sweep(monkeypatch, opening):
    import cv2
    import numpy as np

    frame = Frame(Image.new("RGB", (1920, 1080)), ())
    left, top = (1250, 203) if opening else (1275, 202)
    candidates = [(1550, 203, 19), (1510, 221, 15), (1460, 217, 13), (1540, 242, 22),
                  (1360, 224, 15), (1550, 275, 26), (1500, 370, 32)]
    circles = np.array([[(x-left, y-top, radius) for x, y, radius in candidates]], dtype=np.float32)
    monkeypatch.setattr(cv2, "HoughCircles", lambda *args, **kwargs: circles)
    monkeypatch.setattr(frame, "match", lambda *args: None)
    read = frame.opening_orbs if opening else frame.reward_orbs
    assert read() == ((1360, 224), (1550, 275), (1500, 370))
    circles = circles[:, :4]
    assert read() == ()


@pytest.mark.parametrize("centers,charges", [([1614], 4), ([1460], 3), ([1614, 1844], 4), ([], 4)])
def test_reconnected_toolbar_subpixel_furnace_requires_unique_match(centers, charges):
    import cv2
    import numpy as np
    from tasks.weekly.currency_advisor.edge_items import _tools
    from tasks.weekly.currency_wars_ui import template

    art = template("screen/currency_wars/s2_furnace.png")
    tile = np.full((84, 84, 3), 64, np.uint8)
    tile[18:66, 18:66] = art
    tile = cv2.warpAffine(tile, np.float32([[1, 0, .5], [0, 1, .5]]), (84, 84))
    noise = np.random.default_rng(16).normal(0, 25, tile.shape)
    tile = np.clip(tile + noise, 0, 255).astype(np.uint8)
    assert cv2.matchTemplate(tile, art, cv2.TM_CCOEFF_NORMED).max() < .85
    image = Image.new("RGB", (1920, 1080), (50, 47, 83))
    for x in centers:
        image.paste(Image.fromarray(tile), (x - 42, 120))
    frame = Frame(image, tuple(Label(str(charges), (x + 25, 185)) for x in centers))
    frame.__dict__["page"] = Page.BOARD
    if len(centers) == 1:
        assert frame.reforge_tool() == (centers[0], 162)
        assert _tools(frame)["冶金炉"][2] == charges
    else:
        assert frame.reforge_tool() is None
        assert "冶金炉" not in _tools(frame)
