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
