"""连续黄金投资与装备栏图标漏计的离线回归。"""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from tasks.weekly.currency_advisor import edge_choices, edge_items, investment
from tasks.weekly.currency_advisor.edge_perception import Frame
from tasks.weekly.currency_advisor.protocol import Op
from tasks.weekly.currency_advisor.snapshot import Piece
from tasks.weekly.currency_wars_ui import Page, Slot
from tests.test_tasks.test_advisor_runtime import board


@pytest.mark.parametrize("fault", ["ok", "wrong_pick", "same", "partial", "preselected", "ordinary", "stage"])
def test_golden_followup_requires_distinct_three_card_menu(fault):
    kind = "请选择投资策略"
    old = board(stage="choice/CHOICE/" + kind, page="CHOICE", choice_kind=kind,
                choices=("甲", "乙", "黄金投资"), choice_counts=(("reroll:left", 1),))
    new = replace(old, choices=("群攻星徽", "星魂升华", "定期福利"), choice_counts=(("golden_menu", 3),))
    new = replace(new, **{
        "same": dict(choices=old.choices), "partial": dict(choices=("甲", "丙", "丁")),
        "preselected": dict(choice_counts=(("golden_menu", 3), ("investment_preselected", 1))),
        "ordinary": dict(choice_counts=()), "stage": dict(stage=None),
    }.get(fault, {}))
    result = edge_choices.receipt(Op("pick", 1 if fault == "wrong_pick" else 3), old.facts(), new)
    assert result == ("verified" if fault == "ok" else "unknown")


def test_all_three_golden_refresh_labels_required():
    frame = SimpleNamespace(page=Page.CHOICE, choice="投资策略", investment_groups=((0,), (1,), (2,)),
                            investment_titles=lambda: ("甲", "乙", "丙"))
    frame.find = lambda text, area: text == "刷新次数3" and area[0] < 1200
    assert not investment.golden_menu(frame)
    frame.find = lambda text, area: text == "刷新次数3"
    assert investment.golden_menu(frame)


@pytest.mark.parametrize("fault", ["ok", "portrait", "stars", "space", "stock", "gear", "gold", "wrong_item"])
def test_unknown_finished_item_takes_a_slot(fault):
    item = "碎星斩舰刀"
    p = Piece("F2", "绯英", 1, 1, "FR", equipment=("折叠小刀", "未知成品"), portrait="ab"*32)
    old = board(page="BOARD", shop=None, inventory=(item, item), bag_space=8, pieces=(p,))
    changed = replace(p, gear=3, equipment=())
    changed = replace(changed, **{
        "portrait": dict(portrait=""), "stars": dict(stars=2), "gear": dict(gear=2),
        "wrong_item": dict(equipment=(*p.equipment, "轮滑鞋")),
    }.get(fault, {}))
    new = replace(old, inventory=(item,), bag_space=9, pieces=(changed,))
    new = replace(new, **{"space": dict(bag_space=8), "stock": dict(inventory=()),
                          "gold": dict(gold=old.gold+1)}.get(fault, {}))
    result = edge_items.receipt(Op("eq", (item, "F2")), old.facts(), new)
    assert result == ("verified" if fault == "ok" else "unknown")


def test_gold_center_between_two_colored_frames():
    im = Image.new("RGB", (1920, 1080), (40, 30, 70))
    draw = ImageDraw.Draw(im)
    for x in (885, 843, 927):
        draw.rectangle((x-19, 464, x+19, 500), fill=(35, 31, 40), outline=(180, 179, 165)
                       if x == 885 else (174, 103, 164), width=2)
        draw.ellipse((x-8, 470, x+8, 494), fill=(200, 195, 235))
        if x == 885:
            draw.rectangle((x-15, 472, x+15, 491), fill=(220, 180, 75))
            draw.rectangle((x-7, 476, x+7, 485), fill=(35, 31, 40))
        count = Frame(im, ()).card_equipment(Slot("front", 1, (888, 405), True))
        assert (count == 3) == (x == 927)


@pytest.mark.parametrize("frozen", [False, True])
def test_golden_recovery_needs_distinct_frames(frozen):
    from tasks.weekly.currency_advisor.executor import Wait, _observe
    from tasks.weekly.currency_advisor.observation import PartialObservation

    kind = "请选择投资策略"
    old = board(stage="choice/CHOICE/" + kind, page="CHOICE", choice_kind=kind,
                choices=("淘金客", "佩佩客串", "黄金投资"))
    new = replace(old, choices=("群攻星徽", "星魂升华", "定期福利"), choice_counts=(("golden_menu", 3),))
    ids = iter(("a", "a" if frozen else "b"))
    game = SimpleNamespace(verify=edge_choices.receipt,
                           read_receipt=lambda *args: PartialObservation(new, frame_digest=next(ids)))
    status, _ = _observe(game, Op("pick", 3), old.facts(), lambda: None, Wait(0, 0, 2), recovery_stage=old.stage)
    assert status == ("unknown" if frozen else "verified")
