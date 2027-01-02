"""模拟 Edge 的画面与鼠标，使用真实适配器、计划编译、回执和持久化。"""

from types import SimpleNamespace

import numpy as np
import pytest

from tasks.weekly import currency_wars_ui as ui
from tasks.weekly.currency_advisor import AdvisorError, InvalidPlan
from tasks.weekly.currency_advisor.adapter import EdgeBackend
from tasks.weekly.currency_advisor.controller import Runtime
from tasks.weekly.currency_advisor.executor import Wait
from tasks.weekly.currency_advisor.ledger import Ledger
from tasks.weekly.currency_advisor.provider import LocalAdvisor
from utils.pause import PauseController

CELLS = {"F1": (500, 500), "B1": (400, 850), "B2": (550, 850)}
ITEMS = [(1844, 248), (1844, 325), (1844, 402), (1844, 479)]
TOOL = (1690, 130)
SELL = (1770, 903)
ADVANCE = (1777, 960)
CONFIRM = (1600, 540)
PRODUCT = "火力风暴潮"
PARTS = ["轮滑鞋", "折叠小刀"]


class Screen:
    stage = "1-2"
    page = ui.Page.BOARD
    image = SimpleNamespace(size=(1920, 1080), tobytes=lambda: b"image")
    shop_open = preparation_banner = False
    locked_bench_slots = frozenset()
    squad_health = 65
    gold = 10
    level = 4
    experience = (0, 10)
    experience_cost = None
    a820 = True
    sell_price = 2
    tool = None
    selected = None
    ignore_equip = False
    crash = False
    refuse = False
    board_advance = ui.Label("出战", ADVANCE)

    def __init__(self):
        self.units = {"F1": "甲", "B1": "乙"}
        self.worn = {"甲": [], "乙": []}
        self.items = []
        self.events = []
        self.marks = {k: np.random.default_rng(i).integers(0, 255, (61, 60, 3), dtype=np.uint8)
                      for i, k in enumerate(self.worn)}

    @property
    def capacity(self):
        return (int("F1" in self.units), 1)

    def slots(self):
        return tuple(ui.Slot("front" if k.startswith("F") else "bench", int(k[1]) - 1, point, k in self.units)
                     for k, point in CELLS.items())

    def field_count_matches(self, slots):
        return True

    def crop(self, area):
        x, y, right, bottom = area
        return np.zeros((bottom - y, right - x, 3), dtype=np.uint8)

    def slot_mark(self, point):
        return self.marks[self.units[self.key(point)]]

    def slot_portrait_matches(self, point, previous):
        return np.array_equal(previous, self.slot_mark(point))

    def card_equipment(self, slot):
        return len(self.worn[self.units[self.key(slot.point)]])

    def card_stars(self, slot, **kw):
        return 1

    def card_cost(self, slot):
        return 1

    def duplicate_deployment(self):
        return False

    def halo_preview(self):
        return False

    def find(self, *labels, area):
        if "前台" in labels:
            return ui.Label("前台", (1510, 271))
        if "出售" in labels:
            return ui.Label("出售", SELL)

    def employee_deployment_locked(self):
        return False

    def employee_name(self, **kw):
        return self.units[self.selected]

    def equipped_names(self):
        return self.worn[self.employee_name()]

    def equipped_slots(self):
        return (np.zeros((20, 20, 3)),) * 3

    def _inventory_column(self, x):
        return ITEMS[:len(self.items)] if x == 1844 else ()

    def _equipment_icon(self, x, y):
        return self.items[ITEMS.index((x, y))]

    def _toolbar_tool(self, asset):
        return TOOL if self.tool == asset else None

    def reforge_tool(self):
        return self._toolbar_tool("s2_furnace.png")

    def _toolbar_charges(self, point):
        return 1

    @property
    def inventory_craft_prompt(self):
        return ((1480, 540), CONFIRM, ui.Equipment(PRODUCT, tuple(PARTS)))

    @staticmethod
    def key(point):
        return next(k for k, p in CELLS.items() if p == point)

    def click(self, point, check):
        check()
        self.events.append(point)
        if point == SELL:
            assert self.page == ui.Page.DETAIL
            del self.units[self.selected]
            self.gold += self.sell_price
            self.page = ui.Page.BOARD
        elif point == (480, 260):
            assert self.page == ui.Page.DETAIL
            self.page = ui.Page.BOARD
        elif point == CONFIRM:
            assert self.page == ui.Page.INVENTORY_CRAFT
            self.items = self.items[2:] + [PRODUCT]
            self.page = ui.Page.BOARD
        elif point == ADVANCE:
            self.page = ui.Page.BATTLE
        else:
            self.selected = self.key(point)
            self.page = ui.Page.DETAIL

    def drag(self, start, end, check, **kwargs):
        check()
        self.events.append((start, end))
        if self.refuse:
            return
        if start == TOOL:
            if self.tool == "s2_furnace.png":
                self.items[ITEMS.index(end)] = PRODUCT
            elif "projector" in self.tool:
                self.units["B2"] = self.units[self.key(end)]
            else:
                self.items.extend(self.worn["甲"])
                self.worn["甲"].clear()
            self.tool = None
        elif start in ITEMS:
            if end in ITEMS:
                self.page = ui.Page.INVENTORY_CRAFT
            elif not self.ignore_equip:
                self.worn[self.units[self.key(end)]].append(self.items.pop(ITEMS.index(start)))
        else:
            self.units[self.key(end)] = self.units.pop(self.key(start))
        if self.crash:
            raise RuntimeError("模拟断线")


def run(screen, db, *ops):
    def choose(q):
        return {"t": q.turn, "ms": 0, "rg": 0, "ops": list(ops)}
    return Runtime(EdgeBackend(screen, lambda: screen), LocalAdvisor(choose), PauseController(),
                   db, "match", wait=Wait(0, 0, 3))


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.setattr("tasks.weekly.currency_advisor.adapter.sleep", lambda _: None)
    monkeypatch.setattr("tasks.weekly.currency_advisor.detail.sleep", lambda _: None)
    with Ledger(tmp_path / "state", "game") as db:
        yield Screen(), db


def test_sell_then_fight(game):
    screen, db = game
    result = run(screen, db, {"s": 1}, {"fight": True}).step()
    assert result.status == "verified" and screen.gold == 12
    assert screen.events.count(SELL) == 1 and screen.events[-1] == ADVANCE
    assert [r.action for r in db.history("match", screen.stage)] == [{"s": 1}, {"fight": True}]


def test_empty_front_deploy_equip_and_fight_in_one_request(game):
    from tests.test_tasks.test_advisor_runtime import Advisor

    screen, db = game
    del screen.units["F1"]
    screen.items = [PARTS[0]]
    ops = [{"mv": ["B1", "F1"]}, {"eq": [PARTS[0], "F1"]}, {"fight": True}]
    advisor = Advisor(ops)
    backend = EdgeBackend(screen, lambda: screen, combined=True)
    runtime = Runtime(backend, advisor, PauseController(), db, "match", wait=Wait(0, 0, 3))
    assert runtime.step().status == "verified"
    message, = advisor.requests
    assert message["scene"] == "prep_plan" and not message["rotate_session"]
    assert [r.action for r in db.history("match", screen.stage)] == ops
    assert screen.worn["乙"] == [PARTS[0]] and screen.page == ui.Page.BATTLE


def test_empty_front_cannot_fight_without_deployment(game):
    screen, db = game
    del screen.units["F1"]
    with pytest.raises(InvalidPlan, match="合法出战阵容"):
        run(screen, db, {"fight": True}).step()
    assert ADVANCE not in screen.events and not db.pending()


def test_swap_uses_vacant_bench_then_equips_new_target(game):
    screen, db = game
    screen.items.append(PRODUCT)
    result = run(screen, db, {"swap": ["B1", "F1"]}, {"eq": [PRODUCT, "F1"]}).step()
    assert result.status == "verified"
    assert screen.units == {"B2": "甲", "F1": "乙"} and screen.worn["乙"] == [PRODUCT]
    assert screen.events[-3:] == [(CELLS["F1"], CELLS["B2"]), (CELLS["B1"], CELLS["F1"]),
                                 (ITEMS[0], CELLS["F1"])]


@pytest.mark.parametrize("case", ["ok", "hidden", "missing_expand", "wrong_overlay", "stage", "wrong_card",
                                  "source_occupied", "gear", "stars", "cost", "capacity", "gold", "level",
                                  "experience", "another_move", "refused", "one_hit"])
def test_garden_front_move_recovery_requires_visible_target(game, monkeypatch, case):
    from tasks.weekly.currency_advisor.edge_board import signature
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    screen, db = game
    unit = Piece("B1", "乙", 1, 0, "F", cost=1, portrait=signature(screen.marks["乙"]))
    before = Snapshot(screen.stage, 10, 65, 4, (0, 10), (0, 1), (("bench", 1, 1, 0),),
                      None, None, pieces=(unit,), empty=("F1", "B2"), page="BOARD", allowed=("mv",))
    tx = db.plan("match", screen.stage, 1, {"mv": ["B1", "F1"]}, before.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", after={"page": "HACK" if case == "wrong_overlay" else "GARDEN",
                                        "stage": screen.stage})
    screen.page = ui.Page.PREP_COLLAPSED
    screen.collapsed_preparation = None if case == "missing_expand" else ui.Label("展开", (490, 40))
    screen.units = {"F1": "乙"}
    if case == "hidden":
        screen.page = ui.Page.GARDEN
        screen.board_effect_cards = ((ui.Label("燕麦粥", (520, 320)), "速度提升"),)
    elif case == "stage":
        screen.stage = "1-3"
    elif case == "wrong_card":
        screen.units["F1"] = "甲"
    elif case == "source_occupied":
        screen.units["B1"] = "乙"
    elif case == "another_move":
        screen.units["B2"] = "甲"
    elif case == "gear":
        screen.worn["乙"].append(PRODUCT)
    elif case == "stars":
        screen.card_stars = lambda *a, **kw: 2
    elif case == "cost":
        screen.card_cost = lambda slot: 2
    elif case == "capacity":
        monkeypatch.setattr(Screen, "capacity", property(lambda self: (0, 1)))
    elif case == "gold":
        screen.gold += 1
    elif case == "level":
        screen.level += 1
    elif case == "experience":
        screen.experience = (1, 10)
    elif case == "refused":
        screen.duplicate_deployment = lambda: True
    recovery = run(screen, db)
    polls = []

    def emit(event, **fields):
        if event == "recover_poll":
            polls.append(fields)
            if case == "one_hit":
                screen.gold += 1

    recovery.session.emit = emit
    assert recovery.recover() == ("verified" if case == "ok" else "unknown")
    assert not screen.events
    if case == "ok":
        assert len(polls) == 2 and not db.pending()
        after = db.history("match", screen.stage)[0].after
        assert after["page"] == "PREP_COLLAPSED" and not after["allowed"]
    else:
        assert db.pending().id == tx
        if case == "hidden":
            assert polls[0]["trigger"] == "garden_hidden"
        if case == "one_hit":
            assert polls[0]["status"] == "candidate"


def _add_rail_bench_copies(screen, monkeypatch, case):
    from tasks.weekly.currency_advisor.edge_board import signature

    # B3 原位的整数摘要误中 B4，浮点摘要只应命中 B3。两个格子始终没有移动。
    rng = np.random.default_rng(19)
    original = rng.integers(70, 94, (61, 60, 3), dtype=np.uint8)
    original[:, 30:] += 65
    fresh = (original.astype(int) + rng.integers(-2, 3, original.shape)).astype(np.uint8)
    other = (fresh.astype(int) + np.random.default_rng(1110).integers(-1, 2, fresh.shape)).astype(np.uint8)
    if case == "rail_ambiguous":
        other = fresh
    for k, point, name in (("B3", (685, 850), "丁"), ("B4", (820, 850), "戊" if case == "rail_other" else "丁")):
        monkeypatch.setitem(CELLS, k, point)
        screen.units[k] = name
        screen.worn[name] = []
    mark = screen.slot_mark

    def slot_mark(point):
        if point == CELLS["B3"]:
            return fresh if screen.page == ui.Page.RAIL_SHOP else original
        return other if point == CELLS["B4"] else mark(point)

    screen.slot_mark = slot_mark
    screen.card_role = lambda slot: (True, case != "rail_role")

    def distance(a, b):
        return (int(signature(a), 16) ^ int(signature(b), 16)).bit_count()

    assert distance(original, fresh) > 24 >= distance(other, fresh)
    precise = fresh.astype(np.float32)
    assert distance(original, precise) <= 24
    assert (distance(other, precise) <= 24) == (case == "rail_ambiguous")


def _raise_rail_card(screen, monkeypatch, case):
    # 与实机一样，另一张备席卡上抬，换人源和目标都不受影响。
    x, y = ui.BENCH_POINTS[2]
    monkeypatch.setitem(CELLS, "B3", (x, y))
    screen.units["B3"] = "丁"
    screen.worn["丁"] = []
    screen.marks["丁"] = np.random.default_rng(302).integers(0, 255, (61, 60, 3), dtype=np.uint8)
    mark, crop, gear = screen.slot_mark, screen.crop, screen.card_equipment
    pixels = np.zeros((1080, 1920, 3), dtype=np.uint8)
    pixels[y-75:y-72, x-54:x+54] = 245
    if case != "lift_half":
        pixels[y+48:y+51, x-54:x+54] = 245
    face = screen.marks["甲" if case == "lift_wrong" else "丁"]
    pixels[y-43:y+18, x-30:x+30] = face

    def read_mark(point):
        cx, cy = point
        if cx == x and screen.page == ui.Page.RAIL_SHOP:
            return pixels[cy-31:cy+30, cx-30:cx+30]
        return mark(point)

    def read_gear(slot):
        if slot.point == (x, y - 12):
            return 0
        if slot.point == (x, y) and screen.page == ui.Page.RAIL_SHOP and case == "lift_gear":
            return 1
        return gear(slot)

    screen.slot_mark, screen.card_equipment = read_mark, read_gear
    screen.crop = lambda a: pixels[a[1]:a[3], a[0]:a[2]] if screen.page == ui.Page.RAIL_SHOP else crop(a)


@pytest.mark.parametrize("case", ["live", "recover", "board_duplicate", "wrong_stage", "gold", "level",
                                  "lift_ok", "lift_half", "lift_wrong", "lift_gear",
                                  "experience", "catalog", "rail_copy", "rail_ambiguous", "rail_other", "rail_role",
                                  "occupied_source", "wrong_target", "wrong_spare", "gear", "cost", "missing"])
def test_back_swap_under_rail_shop_requires_visible_rows_and_stops_old_plan(game, monkeypatch, case):
    screen, db = game
    monkeypatch.setitem(CELLS, "R1", (605, 667))
    screen.units["R1"] = "丙"
    if case == "board_duplicate":
        monkeypatch.setitem(CELLS, "B3", (685, 850))
        screen.units["B3"] = "丙"
    if case.startswith("rail_"):
        _add_rail_bench_copies(screen, monkeypatch, case)
    if case.startswith("lift_"):
        _raise_rail_card(screen, monkeypatch, case)
    screen.worn["丙"] = []
    screen.marks["丙"] = np.random.default_rng(94).integers(0, 255, (61, 60, 3), dtype=np.uint8)
    screen.back_row = lambda: (605,)
    screen.items = [PRODUCT]
    screen.has = lambda *a, **kw: case != "catalog"
    find, drag = screen.find, screen.drag
    screen.find = lambda *args, area: (ui.Label("前后台", (1510, 271)) if area == ui.DETAIL_ROLE
                                      else find(*args, area=area))
    monkeypatch.setattr(Screen, "capacity", property(
        lambda self: None if self.page == ui.Page.RAIL_SHOP else (1 + int("R1" in self.units), 2)))

    def slots():
        # 叠层遮挡的前台不得拿来推算人数。
        zones = {"F": "front", "R": "back", "B": "bench"}
        return tuple(ui.Slot(zones[k[0]], int(k[1]) - 1, point, k in screen.units)
                     for k, point in CELLS.items()
                     if screen.page != ui.Page.RAIL_SHOP or k != "F1")

    def move(start, end, check):
        drag(start, end, check)
        if end == CELLS["R1"]:
            screen.page = ui.Page.BOARD if case == "board_duplicate" else ui.Page.RAIL_SHOP
            if case != "live":
                raise ConnectionError("上场后断线")

    screen.slots, screen.drag = slots, move
    runtime = run(screen, db, {"swap": ["B1", "R1"]}, {"eq": [PRODUCT, "R1"]})
    if case == "live":
        result = runtime.step()
        assert result.status == "replan" and result.state.page == "RAIL_SHOP"
        assert not result.state.allowed and result.state.capacity is None
    else:
        with pytest.raises(ConnectionError):
            runtime.step()
        assert db.pending() and db.interrupted_swap()
        if case == "wrong_stage":
            screen.stage = "1-3"
        elif case == "gold":
            screen.gold += 1
        elif case == "level":
            screen.level += 1
        elif case == "experience":
            screen.experience = (1, 10)
        elif case == "occupied_source":
            screen.units["B1"] = "乙"
        elif case == "wrong_target":
            screen.units["R1"] = "甲"
        elif case == "wrong_spare":
            screen.units["B2"] = "甲"
        elif case == "gear":
            screen.worn["乙"].append(PRODUCT)
        elif case == "cost":
            screen.card_cost = lambda slot: 2 if slot.zone == "back" else 1
        elif case == "missing":
            del screen.units["B2"]
        events = list(screen.events)
        recovery = run(screen, db)
        polls = []
        recovery.session.emit = lambda event, **data: polls.append(data) if event == "recover_poll" else None
        outcome = recovery.recover()
        assert screen.events == events
        expected_issue = {"lift_half": ("rail_identity", "B3"), "lift_wrong": ("rail_card_changed", "B3"),
                          "lift_gear": ("rail_gear", "B3"), "missing": ("rail_occupancy", "B2"),
                          "cost": ("rail_cost", "R1"), "gold": ("rail_resources", "R1")}
        if case in expected_issue:
            assert polls and all((row["trigger"], row["slot"]) == expected_issue[case] for row in polls)
            state = recovery.game.read()
            assert "rail_issue" not in state.facts() and "rail_issue" not in state.public_facts()
        if case not in ("recover", "board_duplicate", "rail_copy", "lift_ok"):
            assert outcome == "unknown" and db.pending() and db.interrupted_swap()
            return
        assert outcome == "verified"
    assert not db.pending() and not db.interrupted_swap()
    assert screen.events[-2:] == [(CELLS["R1"], CELLS["B2"]), (CELLS["B1"], CELLS["R1"])]
    assert screen.items == [PRODUCT]
    assert screen.page == (ui.Page.BOARD if case == "board_duplicate" else ui.Page.RAIL_SHOP)
    assert [r.status for r in db.history("match", screen.stage)] == ["verified", "verified"]


@pytest.mark.parametrize("partial", [False, True])
def test_craft_is_never_repeated_when_only_equip_failed(game, partial):
    screen, db = game
    screen.items = PARTS * 2
    screen.ignore_equip = partial
    action = {"craft": [*PARTS, "F1"]}
    result = run(screen, db, action, {"fight": True}).step()
    assert result.status == ("partial" if partial else "verified")
    if partial:
        assert ADVANCE not in screen.events
        assert db.history("match", screen.stage)[0].status == "partial"
        with pytest.raises(InvalidPlan, match="成品已在背包"):
            run(screen, db, action).step()
    assert screen.events.count(CONFIRM) == 1


@pytest.mark.parametrize("asset,tool", [("s2_wrench.png", "拆装扳手"), ("s2_precision_wrench.png", "精密拆装扳手"),
                                         ("s2_staff_projector.png", "投影仪"), ("s2_furnace.png", "冶金炉")])
def test_tool_requires_effect_and_charge(game, asset, tool):
    screen, db = game
    screen.tool = asset
    if "扳手" in tool:
        screen.worn["甲"] = [PRODUCT]
    if tool == "冶金炉":
        screen.items = ["轮滑鞋"]
    target = "轮滑鞋" if tool == "冶金炉" else "F1"
    result = run(screen, db, {"use": [tool, target]}).step()
    assert result.status == "verified" and screen.tool is None
    assert screen.events[-1][0] == TOOL


def test_recovery_rebuilds_identity_without_opening_details(game):
    screen, db = game
    screen.crash = True
    with pytest.raises(RuntimeError, match="断线"):
        run(screen, db, {"mv": ["F1", "B2"]}).step()
    events = screen.events.copy()
    assert db.pending().status == "unknown"
    with pytest.raises(AdvisorError, match="未决"):
        run(screen, db, {"fight": True}).step()
    runtime = run(screen, db)
    polls = []
    runtime.session.emit = lambda event, **data: polls.append(data) if event == "recover_poll" else None
    assert runtime.recover() == "verified"
    assert [(row["slot"], row["trigger"]) for row in polls] == [("B2", "target_identified")] * 2
    assert screen.events == events


def test_restored_bench_portrait_rounding_requires_same_slot_and_card_facts():
    from dataclasses import asdict, replace

    from tasks.weekly.currency_advisor.edge_board import Roster, signature
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    slot = screen.slots()[1]
    # 低对比度区域的细微变化会被 8 位灰度取整放大。
    rng = np.random.default_rng(19)
    original = rng.integers(70, 94, (61, 60, 3), dtype=np.uint8)
    original[:, 30:] += 65
    fresh = (original.astype(int) + rng.integers(-2, 3, original.shape)).astype(np.uint8)
    unit = Piece("B1", "海瑟音", 1, 0, "FR", 2, cost=2, portrait=signature(original))
    assert (int(unit.portrait, 16) ^ int(signature(fresh), 16)).bit_count() > 24
    screen.slot_mark = lambda _: fresh
    screen.card_role = lambda _: (True, True)
    screen.card_cost = lambda _: 2
    screen.card_equipment = lambda _: 0
    roster = Roster()
    roster.restore(dict(stage=screen.stage, pieces=[asdict(unit)]))
    assert roster.identify(screen, slot) == unit
    assert roster.identify(screen, replace(slot, index=1)) is None
    roster.restore(dict(stage=screen.stage, pieces=[asdict(unit), asdict(replace(unit, slot="B2"))]))
    assert roster.identify(screen, slot) is None
    roster.restore(dict(stage=screen.stage, page="BENCH_FULL", pieces=[asdict(unit)]))
    assert roster.identify(screen, slot) is None
    for changed in (replace(unit, cost=1), replace(unit, roles="R"), replace(unit, stars=2),
                    replace(unit, gear=1), replace(unit, portrait=signature(screen.marks["甲"]))):
        roster.restore(dict(stage=screen.stage, pieces=[asdict(changed)]))
        assert roster.identify(screen, slot) is None


def test_same_portrait_position_with_wrong_identity_does_not_release_lock(game):
    screen, db = game
    screen.crash = True
    with pytest.raises(RuntimeError):
        run(screen, db, {"mv": ["F1", "B2"]}).step()
    screen.units["B2"] = "乙"
    assert run(screen, db).recover() == "unknown" and db.pending()


def test_equipment_recovery_tolerates_slow_reads_and_never_replays_input(game, monkeypatch):
    import json
    from tasks.weekly.currency_advisor.telemetry import Stats

    screen, db = game
    screen.items = ["折叠小刀"]
    screen.crash = True
    with pytest.raises(RuntimeError, match="断线"):
        run(screen, db, {"eq": ["折叠小刀", "F1"]}).step()
    events = screen.events.copy()
    assert not screen.items and db.pending().status == "unknown"
    runtime = run(screen, db)
    logs = []
    runtime.session.emit = Stats(logs.append)
    clock = [0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])
    read = runtime.game.read

    def slow_read():
        clock[0] += 9
        return read()

    runtime.game.read = slow_read
    with pytest.raises(AdvisorError, match="对账超时"):
        runtime.recover(timeout=15)
    assert db.pending() and screen.events == events
    logs.clear()
    assert runtime.recover() == "verified"
    assert screen.events == events and not db.pending()
    polls = [row for row in map(json.loads, logs) if row["event"] == "recover_poll"]
    assert [row["polls"] for row in polls] == [1, 2]
    assert all((row["gear_before"], row["gear_now"], row["item_delta"]) == (0, 1, -1) for row in polls)
    assert all(row["trigger"] == "target_identified" for row in polls)
    assert all("折叠小刀" not in line for line in logs)


@pytest.mark.parametrize("fault", ["gear_unreadable", "target_unconfirmed", "target_empty"])
def test_equipment_recovery_reports_missing_evidence_without_unlocking(game, fault):
    import json
    from tasks.weekly.currency_advisor.telemetry import Stats

    screen, db = game
    screen.items = ["光能电池"]
    screen.crash = True
    with pytest.raises(RuntimeError, match="断线"):
        run(screen, db, {"eq": ["光能电池", "F1"]}).step()
    events = list(screen.events)
    if fault == "gear_unreadable":
        original = screen.card_equipment
        screen.card_equipment = lambda slot: None if slot.zone == "front" else original(slot)
    elif fault == "target_unconfirmed":
        screen.marks["甲"] = np.random.default_rng(114).integers(0, 255, (61, 60, 3), dtype=np.uint8)
    else:
        del screen.units["F1"]
    runtime = run(screen, db)
    logs = []
    runtime.session.emit = Stats(logs.append)
    assert runtime.recover() == "unknown" and db.pending() and screen.events == events
    polls = [row for row in map(json.loads, logs) if row["event"] == "recover_poll"]
    assert polls and all(row["trigger"] == fault and "gear_now" not in row and row["item_delta"] == -1
                         for row in polls)


def test_equipment_missing_from_bag_alone_does_not_unlock(game):
    screen, db = game
    screen.items = ["折叠小刀"]
    screen.crash = True
    with pytest.raises(RuntimeError):
        run(screen, db, {"eq": ["折叠小刀", "F1"]}).step()
    screen.worn["甲"].clear()
    events = screen.events.copy()
    assert run(screen, db).recover() == "unknown"
    assert db.pending() and screen.events == events


def test_cross_zone_scaled_face_is_identified():
    import cv2
    from tasks.weekly.currency_advisor.edge_board import Roster
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    roster = Roster()
    roster.stage = screen.stage
    mark = screen.marks["乙"]
    roster.entries = {"B1": (Piece("B1", "乙", 1, 0, "F"), mark)}
    area = np.zeros((96, 92, 3), dtype=np.uint8)
    scaled = cv2.resize(mark[1:47, 6:54], None, fx=1.2, fy=1.2)
    area[10:10 + len(scaled), 16:16 + scaled.shape[1]] = scaled
    screen.crop = lambda _: area
    screen.units["F1"] = screen.units.pop("B1")
    screen.slot_portrait_matches = lambda *args: False
    assert roster.identify(screen, screen.slots()[0]).name == "乙"
    area.fill(0)
    assert roster.identify(screen, screen.slots()[0]) is None


@pytest.mark.parametrize("index", [1, 2])
def test_recover_bench_to_front_uses_projected_portrait_and_checks_cost(index):
    from dataclasses import asdict

    import cv2
    from tasks.weekly.currency_advisor.edge_board import Roster, signature
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    slot = ui.Slot("front", index, (ui.FRONT_X[index], ui.FRONT_Y), True)
    mark = cv2.GaussianBlur(screen.marks["乙"], (5, 5), 0.65)
    # 前台比备席宽，纵向略短。卡面在格内偏移，且两侧倾斜方向相反。
    tilt = -0.024 if index == 1 else 0.024
    transform = np.float32([[1.08, tilt, 48.35 - 30 * 1.08 - 27 * tilt], [0, 0.978, 24.2]])
    area = cv2.warpAffine(mark, transform, (92, 96))
    screen.crop = lambda _: area
    screen.slot_mark = lambda _: area[25:86, 16:76]
    screen.card_cost = lambda _: 2
    screen.card_equipment = lambda _: 0
    unit = Piece("B5", "大黑塔", 1, 0, "F", cost=2, portrait=signature(mark))
    assert unit.portrait
    roster = Roster()
    roster.restore(dict(stage=screen.stage, pieces=[asdict(unit)]))
    assert roster.identify(screen, slot).name == unit.name
    screen.card_cost = lambda _: 1
    assert roster.identify(screen, slot) is None
    screen.card_cost = lambda _: 2
    area[:] = cv2.warpAffine(screen.marks["甲"], transform, (92, 96))
    assert roster.identify(screen, slot) is None


@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize("x", [747, 1173])
def test_bench_to_back_portrait_with_board_perspective(restored, x):
    from dataclasses import asdict, replace

    import cv2
    from tasks.weekly.currency_advisor.edge_board import Roster, signature
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    slot = ui.Slot("back", 1 if x < 960 else 4, (x, 667), True)
    # 备席移到后台时，肖像被横向拉宽，左右两侧的卡片向相反方向倾斜。
    mark = cv2.GaussianBlur(screen.marks["乙"], (3, 3), 0.65)
    tilt = -0.07 if x < 960 else 0.07
    matrix = np.float32([[1.11, tilt, 46.5 - 30 * 1.11 - 27 * tilt], [0, 1, 21]])
    area = cv2.warpAffine(mark, matrix, (92, 96))
    screen.crop = lambda _: area
    screen.slot_mark = lambda _: area[25:86, 16:76]
    screen.card_equipment = lambda _: 0
    roster = Roster()
    unit = Piece("B2", "乙", 1, 0, "R", portrait=signature(mark))
    if restored:
        roster.restore({"stage": screen.stage, "pieces": [asdict(unit)]})
    else:
        roster.stage = screen.stage
        roster.entries = {"B2": (unit, mark)}
    assert roster.identify(screen, slot).name == "乙"
    # 两个来源都能匹配时不认领该卡，换成不同角色时也不得认领。
    roster.entries["B3"] = (replace(unit, slot="B3"), None if restored else mark)
    assert roster.identify(screen, slot) is None
    del roster.entries["B3"]
    area[:] = cv2.warpAffine(screen.marks["甲"], matrix, (92, 96))
    assert roster.identify(screen, slot) is None


@pytest.mark.parametrize("restored", [False, True])
@pytest.mark.parametrize("index", [1, 4])
def test_back_to_bench_uses_source_perspective_for_move_receipt(restored, index):
    from dataclasses import asdict, replace

    import cv2
    from tasks.weekly.currency_advisor.edge_board import Roster, receipt, signature
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    screen = Screen()
    row = (605, 747, 889, 1031, 1173, 1315)
    screen.back_row = lambda: row
    slot = ui.Slot("bench", 7, ui.BENCH_POINTS[7], True)
    area = cv2.GaussianBlur(np.random.default_rng(17).integers(0, 255, (96, 92, 3), dtype=np.uint8),
                            (5, 5), 0.9)
    screen.crop = lambda _: area
    screen.slot_mark = lambda _: area[25:86, 16:76]
    screen.card_equipment = lambda _: 0
    # 模拟同一张卡在后台的横向拉伸、左右倾斜和约四像素的高度差。
    tilt = -0.07 if index == 1 else 0.07
    matrix = np.float32([[1.12, tilt, 32.5 - 46 * 1.12 - 52 * tilt], [0, 1.012, -29.4]])
    mark = cv2.warpAffine(area, matrix, (60, 61))
    src = f"R{index + 1}"
    unit = Piece(src, "白露", 1, 0, "R", portrait=signature(mark))
    before = dict(stage=screen.stage, page="BOARD", capacity=[4, 4], pieces=[asdict(unit)])
    roster = Roster()
    roster.restore(before)
    if not restored:
        roster.entries[src] = unit, mark
    moved = roster.identify(screen, slot)
    assert moved == replace(unit, slot="B8")
    after = Snapshot(screen.stage, 2, 82, 4, None, (3, 4), None, None, None,
                     page="BOARD", pieces=(moved,), empty=(src,))
    op = Op("mv", (src, "B8"))
    assert receipt(op, before, after) == "verified"
    assert receipt(op, before, replace(after, empty=())) == "unknown"
    assert receipt(op, before, replace(after, capacity=(4, 4))) == "unknown"
    screen.back_row = lambda: ()
    assert roster.identify(screen, slot) is None
    screen.back_row = lambda: row
    area[:] = area[:, ::-1]
    assert roster.identify(screen, slot) is None


@pytest.mark.parametrize("src,dst", [("F2", "R1"), ("R1", "F2")])
def test_field_pair_restored_portrait_uses_perspective_alignment(src, dst):
    import cv2
    from tasks.weekly.currency_advisor.edge_board import (
        _back_as_bench, _bench_as_back, _bench_as_front, _front_as_bench, _matches, signature,
    )
    from tasks.weekly.currency_advisor.snapshot import Piece

    row = (605, 747, 889, 1031, 1173, 1315)
    area = cv2.GaussianBlur(
        np.random.default_rng(23).integers(0, 256, (96, 92, 3), dtype=np.uint8), (5, 5), 0.9
    )
    if dst == "R1":
        dst_slot = ui.Slot("back", 0, (row[0], 667), True)
        expected_aligned = _bench_as_front(_back_as_bench(area, dst_slot.point[0]), ui.FRONT_X[1])
    else:
        dst_slot = ui.Slot("front", 1, (ui.FRONT_X[1], 405), True)
        expected_aligned = _bench_as_back(_front_as_bench(area, dst_slot.point[0]), row[0])
    sig = signature(expected_aligned[25:86, 16:76])
    unit = Piece(src, "镜流", 2, 3, "FR", cost=3, portrait=sig)
    frame = SimpleNamespace(
        page=ui.Page.BOARD,
        crop=lambda _box: area,
        slot_mark=lambda _pt: area[25:86, 16:76],
        back_row=lambda: row,
    )
    assert _matches(frame, dst_slot, unit, None) is True
    other = Piece(src, "镜流", 2, 3, "FR", cost=3, portrait=format(int(sig, 16) ^ ((1 << 256) - 1), "064x"))
    assert _matches(frame, dst_slot, other, None) is False


@pytest.mark.parametrize("restored", [False, True])
def test_identical_bench_copies_need_one_vacancy_and_all_other_copies_confirmed(restored):
    from dataclasses import asdict, replace
    from tasks.weekly.currency_advisor.edge_board import Roster, signature
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    target = ui.Slot("back", 2, (889, 667), True)
    source = ui.Slot("bench", 2, (690, 912), False)
    other = ui.Slot("bench", 3, (815, 912), True)
    slots = [target, source, other]
    screen.slots = lambda: tuple(slots)
    mark = screen.marks["乙"]
    marks = {target.point: mark, other.point: mark}
    screen.slot_mark = marks.__getitem__
    screen.card_equipment = lambda _: 0
    roster = Roster()
    units = [Piece(key, "乙", 1, 0, "R", 1, portrait=signature(mark)) for key in ("B3", "B4")]
    roster.restore({"stage": screen.stage, "pieces": [asdict(u) for u in units]})
    if not restored:
        roster.entries = {u.slot: (u, mark) for u in units}
    assert roster.identify(screen, target) == replace(units[0], slot="R3", sale=None)
    assert roster.identify(screen, other) == units[1]
    slots[2] = replace(other, occupied=False)
    assert roster.identify(screen, target) is None
    slots[2] = other
    slots.append(replace(target, index=3, point=(1031, 667)))
    assert roster.identify(screen, target) is None
    slots.pop()
    marks[other.point] = screen.marks["甲"]
    assert roster.identify(screen, target) is None
    marks[other.point] = mark
    screen.card_stars = lambda slot, **kw: 2 if slot == other else 1
    assert roster.identify(screen, target) is None


@pytest.mark.parametrize("restored", [False, True])
def test_returning_back_copy_needs_unique_vacancy_and_unchanged_bench_copy(restored):
    from dataclasses import asdict, replace
    from tasks.weekly.currency_advisor.edge_board import Roster, signature
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    source = ui.Slot("back", 2, (889, 667), False)
    other = ui.Slot("bench", 3, ui.BENCH_POINTS[3], True)
    target = ui.Slot("bench", 7, ui.BENCH_POINTS[7], True)
    slots = [source, other, target]
    screen.slots = lambda: tuple(slots)
    mark = screen.marks["乙"]
    marks = {other.point: mark, target.point: mark}
    screen.slot_mark = marks.__getitem__
    screen.card_equipment = lambda _: 0
    moved = Piece("R3", "真珠", 1, 0, "R", cost=1, portrait=signature(mark))
    staying = replace(moved, slot="B4", sale=1)
    roster = Roster()
    roster.restore({"stage": screen.stage, "pieces": [asdict(staying), asdict(moved)]})
    if not restored:
        roster.entries = {u.slot: (u, mark) for u in (staying, moved)}
    assert roster.identify(screen, target) == replace(moved, slot="B8")
    assert roster.identify(screen, other) == staying
    slots[0] = replace(source, occupied=True)
    assert roster.identify(screen, target) is None
    slots[0] = source
    slots[1] = replace(other, occupied=False)
    assert roster.identify(screen, target) is None
    slots[1] = other
    marks[other.point] = screen.marks["甲"]
    assert roster.identify(screen, target) is None
    marks[other.point] = mark
    screen.card_equipment = lambda s: int(s == other)
    assert roster.identify(screen, target) is None


def test_unconfirmed_tool_receipt_stops_following_fight(game):
    screen, db = game
    screen.tool = "s2_wrench.png"
    screen.worn["甲"] = [PRODUCT]
    screen.refuse = True
    with pytest.raises(AdvisorError, match="回执不明"):
        run(screen, db, {"use": ["拆装扳手", "F1"]}, {"fight": True}).step()
    assert db.pending() and ADVANCE not in screen.events
    assert run(screen, db).recover() == "unknown"


def test_confirmed_skip_is_a_real_action_but_empty_plan_is_not(game):
    screen, db = game
    screen.board_advance = ui.Label("跳过(1/2)", ADVANCE)
    assert run(screen, db).step().status == "skipped"
    assert ADVANCE not in screen.events
    assert run(screen, db, {"skip": True}).step().status == "verified"
    assert screen.events.count(ADVANCE) == 1


@pytest.mark.parametrize("mode", ["drive", "same_process", "restart", "preview", "wrong_portrait",
                                  "wrong_target", "missing_button", "changed_gold", "other_stage"])
def test_hero_and_effect_require_two_authorizations(game, mode):
    screen, db = game
    screen.board_advance = ui.Label("选择主角", ADVANCE)
    screen.assigned_halo = lambda p: False
    screen.halo_skip = lambda: None
    screen.halo_target_face = None
    screen.halo_target_present = lambda: screen.halo_target_face is not None
    screen.halo_refresh_status = lambda: None
    screen.halo_gold = 10
    screen.halo_title_label = lambda i: ui.Label(("光环甲", "光环乙")[i], ui.HALO_OPTION_POINTS[i])
    screen.halo_effect_selected = lambda i: screen.selected == i
    screen.halo_portrait_scores = lambda points, mark: (0.96,) + (0.0,) * (len(points) - 1)
    find, click = screen.find, screen.click
    screen.find = lambda *args, area: ui.Label("确认", CONFIRM) if area == ui.HALO_CONFIRM else find(*args, area=area)

    def hero_click(point, check):
        if point == ADVANCE:
            screen.page = ui.Page.HALO
        elif point == CONFIRM:
            assert screen.selected == 1
            screen.page = ui.Page.BATTLE
        elif point in ui.HALO_OPTION_POINTS:
            screen.selected = ui.HALO_OPTION_POINTS.index(point)
        else:
            return click(point, check)
        screen.events.append(point)

    def drag(start, end, check):
        assert start == ui.HALO_FRONT[0] and end == ui.HALO_TARGET
        screen.halo_target_face = screen.marks["甲"]

    screen.click, screen.drag = hero_click, drag
    questions = []

    def choose(q):
        questions.append(q.snapshot.choice_kind)
        return {"t": q.turn, "ms": 0, "rg": 0, "ops": [{"pick": len(questions)}]}

    runtime = run(screen, db)
    runtime.session.advisor = LocalAdvisor(choose)
    if mode == "drive":
        result = runtime.drive(max_plans=2)
    else:
        assert runtime.step().status == "verified"
        assert questions == ["主角人选"]
        screen.events.clear()
        if mode != "same_process":
            runtime = run(screen, db)
            runtime.session.advisor = LocalAdvisor(choose)
        screen.drag = lambda *a, **kw: pytest.fail("禁止重新拖动主角")
        runtime.game.roster.scan = lambda *a, **kw: pytest.fail("已选主角不得重新扫描")
        returning = (1772, 66)
        preview = mode in ("preview", "wrong_portrait", "missing_button", "changed_gold", "other_stage")
        if preview:
            screen.page = ui.Page.BOARD
        screen.halo_preview = lambda: screen.page == ui.Page.BOARD
        def buttons(*args, area):
            if area == ui.TEA_RETURN:
                if args == ("返回主角选择",) and mode != "missing_button":
                    return ui.Label(args[0], returning)
                if args == ("返回备战界面",):
                    return ui.Label(args[0], returning)
                return None
            return ui.Label("确认", CONFIRM) if area == ui.HALO_CONFIRM else find(*args, area=area)
        screen.find = buttons
        def navigate(point, check):
            if point == returning:
                assert screen.page == ui.Page.BOARD
                screen.page = ui.Page.HALO
                screen.events.append(point)
            else:
                hero_click(point, check)
        screen.click = navigate
        if mode == "wrong_portrait":
            screen.marks["甲"] = screen.marks["乙"]
        if mode == "wrong_target":
            screen.halo_target_face = screen.marks["乙"]
        if mode == "changed_gold":
            screen.gold += 1
        if mode == "other_stage":
            screen.stage = "1-3"
        expected_view = (screen.page.name, screen.stage)
        if mode not in ("same_process", "restart", "preview"):
            with pytest.raises(AdvisorError):
                runtime.step(expected_view=expected_view)
            assert not screen.events and not db.pending() and questions == ["主角人选"]
            return
        result = runtime.step(expected_view=expected_view)
        assert screen.events == ([returning] if preview else []) + [ui.HALO_OPTION_POINTS[1], CONFIRM]
    assert result.status == "verified"
    assert questions == ["主角人选", "主角光环"]
    assert screen.events[-2:] == [ui.HALO_OPTION_POINTS[1], CONFIRM]


@pytest.mark.parametrize("action", [{"reroll": "left"}, {"pick": 2}])
def test_investment_dispatch_and_receipt(game, action):
    screen, db = game
    screen.page = ui.Page.CHOICE
    screen.choice = "投资策略"
    screen.investment_confirm = lambda **kw: None
    screen.investment_groups = ((0,), (1, 2))
    screen.texts = lambda area: (ui.Label("已选择投资策略：乙 + 丙", (600, 500)),) if screen.page == ui.Page.BOARD else ()
    screen.uncollected_investment_columns = frozenset()
    screen.investment_card_point = lambda i: (400 + 400 * i, 490)
    screen.investment_refresh_points = ((400, 750), (1200, 750))
    screen.investment_titles = lambda: ("丁" if screen.events else "甲", "乙", "丙")
    screen.investment_refresh_count = lambda p: int(not screen.events and p[0] == 400)

    def click(point, check):
        screen.events.append(point)
        if "pick" in action:
            screen.page = ui.Page.BOARD

    screen.click = click
    result = run(screen, db, action).step()
    assert result.status == "verified"
    assert screen.events == ([(400, 750)] if "reroll" in action else [(800, 490)])


def test_craft_crash_reconciles_product_without_new_input(game):
    screen, db = game
    screen.items = PARTS.copy()
    click = screen.click

    def disconnect(point, check):
        click(point, check)
        if point == CONFIRM:
            raise RuntimeError("合成后断线")

    screen.click = disconnect
    with pytest.raises(RuntimeError):
        run(screen, db, {"craft": [*PARTS, "F1"]}).step()
    events = screen.events.copy()
    assert run(screen, db).recover() == "partial"
    assert not db.pending() and screen.events == events and screen.items == [PRODUCT]


def test_real_cdp_sequence_scans_and_moves_once(game):
    from unittest.mock import Mock

    from tasks.weekly.currency_advisor.edge_input import CdpInput, DragTiming
    from tasks.weekly.currency_advisor.adapter import EdgeInput

    screen, db = game
    events = []
    presses = []

    def dispatch(command, event):
        assert command == "Input.dispatchMouseEvent"
        events.append(event)
        p = event["x"], event["y"]
        if event["type"] == "mousePressed":
            presses.append(p)
        if event["type"] == "mouseReleased":
            if presses[-1] == p:
                screen.click(p, lambda: None)
            else:
                screen.drag(presses[-1], p, lambda: None)

    device = CdpInput(SimpleNamespace(driver=True, execute_cdp_cmd=dispatch), Mock())
    backend = EdgeBackend(EdgeInput(device, DragTiming(0, 0, 0, 0, 0, 0)), lambda: screen)
    provider = LocalAdvisor(lambda q: {"t": q.turn, "ms": 0, "rg": 0, "ops": [{"mv": ["F1", "B2"]}]})
    result = Runtime(backend, provider, PauseController(), db, "match", wait=Wait(0, 0, 3)).step()
    assert result.status == "verified"
    assert presses == [CELLS["F1"], (480, 260), CELLS["B1"], (480, 260), CELLS["F1"]]
    assert screen.events[-1] == (CELLS["F1"], CELLS["B2"])
    assert sum(e["type"] == "mouseReleased" for e in events) == len(presses)


def test_edge_input_click_skips_redundant_park_when_already_parked():
    from tasks.weekly.currency_advisor.adapter import EdgeInput

    moves = []
    viewports = []
    device = SimpleNamespace(
        last_x=0, last_y=0,
        mouse_move=lambda x, y: (moves.append((x, y)), setattr(device, "last_x", x), setattr(device, "last_y", y), True)[-1],
        mouse_down=lambda x, y: True,
        mouse_up=lambda: True,
    )
    control = EdgeInput(device, viewport=lambda: viewports.append(1), click_seconds=(0, 0, 0))
    control.click((745, 405), lambda: None)
    control.click((888, 405), lambda: None)
    assert moves == [(12, 12), (745, 405), (12, 12), (888, 405), (12, 12)]
    assert len(viewports) == 4
    device.last_x, device.last_y = 500, 500
    control.click((1030, 405), lambda: None)
    assert moves[-3:] == [(12, 12), (1030, 405), (12, 12)]


def test_shop_closes_only_after_verified_purchase_and_new_plan(game):
    screen, db = game
    screen.page = ui.Page.SHOP
    screen.shop_open = True
    screen.shop_auto_refreshing = False
    offer_point, collapse = (800, 310), (1650, 967)
    screen.offers = (SimpleNamespace(column=1, name="丙", cost=2, stars=1, point=offer_point),)
    screen.shop_slot_empty = lambda i: not screen.offers or i != 1
    screen.bench_slots = lambda: (ui.Slot("bench", 1, CELLS["B2"], not screen.offers),)
    screen.shop_refresh_price = 2
    screen.texts = lambda area: ()
    find, click = screen.find, screen.click

    def put(point, check):
        if point == offer_point:
            screen.offers = ()
            screen.gold -= 2
            screen.units["B2"] = "丙"
            screen.marks["丙"] = np.random.default_rng(93).integers(0, 255, (61, 60, 3), dtype=np.uint8)
            screen.worn["丙"] = []
        elif point == collapse:
            screen.page = ui.Page.BOARD
            screen.shop_open = False
        else:
            return click(point, check)
        screen.events.append(point)

    screen.click = put
    screen.find = lambda *args, area: ui.Label("收起", collapse) if args == ("收起",) else find(*args, area=area)
    pages = []

    def choose(q):
        pages.append(q.snapshot.page)
        if q.snapshot.page == "BOARD":
            assert any(u.name == "丙" for u in q.snapshot.pieces)
        return {"t": q.turn, "ms": 2, "rg": 0, "ops": [{"b": 2}] if q.snapshot.page == "SHOP" else []}

    runtime = run(screen, db)
    runtime.session.advisor = LocalAdvisor(choose)
    result = runtime.drive(max_plans=2)
    assert result.status == "skipped" and result.spent == 2
    assert pages == ["SHOP", "BOARD"]
    assert screen.events[:2] == [offer_point, collapse]


@pytest.mark.parametrize("first,second,third,expected", [
    ("日露", "白露", "白露", "白露"), ("日露", "日露", "日露", None), ("日露", "白露", "丙", None),
    # R6b 详情滑入时只读到“光”，employee_name 拒绝残缺的单字。
    (None, "爻光", "爻光", "爻光"), (None, "爻光", "白露", None), (None, "爻光", None, None),
    (None, "日露", None, None), (None, None, None, None), (None, None, "爻光", None),
])
def test_scan_rechecks_suspect_first_name_before_recording(game, first, second, third, expected):
    from copy import copy
    from tasks.weekly.currency_advisor import ViewChanged

    screen, db = game
    screen.stage = "1-3"
    names = iter([first, second, third])
    reads = []

    def capture():
        if screen.page == ui.Page.DETAIL and screen.selected == "F1":
            name = next(names, expected or first)
            reads.append(name)
            frame = copy(screen)
            frame.employee_name = lambda **kw: name
            frame.equipped_names = lambda: ()
            return frame
        return screen

    runtime = run(screen, db)
    runtime.game.reader.capture = capture
    if expected:
        result = runtime.step()
        assert reads == [first, expected, expected, expected]
        assert next(p.name for p in result.state.pieces if p.slot == "F1") == expected
        assert db.load_scan("match")["units"]["F1"]["name"] == expected
    elif first is None and second is None:
        result = runtime.step()
        assert reads == [None, None]
        assert all(p.slot != "F1" for p in result.state.pieces)
    else:
        with pytest.raises(ViewChanged):
            runtime.step()
        assert not db.load_scan("match")
    assert screen.events.count(CELLS["F1"]) == 1 and SELL not in screen.events


def _empty_armor_icon(value):
    # 合成灰色空槽，覆盖双肩、领口和护胸，不使用实机截图。
    icon = np.full((54, 52, 3), 18, dtype=np.uint8)
    icon[9:12, 20:32] = value
    icon[18:25, 2:50] = value
    icon[14:21, 6:12] = icon[14:21, 40:46] = value
    icon[25:46, 18:34] = value
    icon[18:21, 21:31] = 18
    return icon


@pytest.mark.parametrize("case", ["empty", "second", "gear_after_empty", "colored", "different",
                                  "high", "no_reference", "partial", "stripe"])
def test_sale_requires_matching_empty_armor_for_borderline_contrast(game, case):
    from copy import copy
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    icons = [_empty_armor_icon(v) for v in (71, 72, 73)]
    assert icons[1].std() < 24 <= icons[2].std() < 25
    if case == "colored":
        icons[2][:, :, 2] += 30
    elif case == "different":
        icons[2][9:12, 20:32] = 18
        icons[2][4:7, 20:32] = 73
    elif case == "high":
        icons[2] = _empty_armor_icon(88)
    elif case == "no_reference":
        icons = [icons[2]] * 3
    elif case == "partial":
        icons.pop(0)
    elif case == "stripe":
        for icon in icons:
            icon[:] = np.sort(icon.reshape(-1, 3), axis=0).reshape(icon.shape)
    runtime = run(screen, db, {"s": 1})
    checks = []
    runtime.game.emit = lambda event, **data: checks.append(data) if data.get("op") == "sale_check" else None

    reads = 0

    def capture():
        nonlocal reads
        if screen.page != ui.Page.DETAIL or screen.selected != "B1":
            return screen
        frame = copy(screen)
        if screen.events.count(CELLS["B1"]) == 2:
            reads += 1
        if case == "gear_after_empty" and reads >= 2:
            frame.equipped_slots = lambda: (icons[0], icons[1], _empty_armor_icon(135))
        elif case == "empty" or reads >= (2 if case == "second" else 1):
            frame.equipped_slots = lambda: tuple(icons)
        return frame

    runtime.game.reader.capture = capture
    if case in ("empty", "second"):
        assert runtime.step().status == "verified"
        assert checks[-1]["trigger"] == "empty_slots" and checks[-1]["polls"] == 2
        assert screen.events.count(SELL) == 1
    else:
        with pytest.raises(NotSent):
            runtime.step()
        assert checks[-1]["trigger"] == "equipment" and SELL not in screen.events
        assert db.history("match", screen.stage)[-1].reason == "not_sent"
    assert not db.pending()


@pytest.mark.parametrize(("frames", "polls", "reason"), [
    (["missing", "ok", "ok"], 3, "price_unreadable"),
    (["ok", "missing", "ok", "ok"], 4, "price_unreadable"),
    (["shift", "ok", "ok"], 3, "button_moved"),
    (["missing"] * 5, 5, "price_unreadable"),
    (["ok", "shift", "ok", "shift", "ok"], 5, "button_moved"),
    (["missing", "changed", "ok", "ok"], 2, "price_changed"),
    (["ok", "gear", "ok", "ok"], 2, "equipment"),
    (["ok", "locked", "ok", "ok"], 2, "unavailable"),
    (["ok", "no_button", "ok", "ok"], 2, "button_missing"),
    (["ok", "wrong_name", "ok", "ok"], 2, "identity"),
])
def test_sale_waits_for_two_consecutive_live_quotes(game, frames, polls, reason):
    from copy import copy
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    screen.sell_price = 1
    checks = []
    runtime = run(screen, db, {"s": 1})
    runtime.game.emit = lambda event, **data: checks.append(data) if data.get("op") == "sale_check" else None
    samples = iter(frames)

    def capture():
        if screen.page != ui.Page.DETAIL or screen.events.count(CELLS["B1"]) != 2:
            return screen
        frame = copy(screen)
        fault = next(samples, frames[-1])
        if fault == "shift":
            frame.find = lambda *args, area: ui.Label("出售", (SELL[0] + 1, SELL[1]))
        elif fault == "no_button":
            frame.find = lambda *args, area: None
        elif fault == "gear":
            frame.equipped_slots = lambda: (np.array([[[0]], [[255]]]),)
        elif fault == "locked":
            frame.employee_deployment_locked = lambda: True
        elif fault == "wrong_name":
            frame.employee_name = lambda **kw: "丙"
        elif fault in ("missing", "changed"):
            frame.sell_price = None if fault == "missing" else 2
        return frame

    runtime.game.reader.capture = capture
    if frames[polls - 2:polls] == ["ok", "ok"]:
        assert runtime.step().status == "verified"
        assert screen.events.count(SELL) == 1 and screen.gold == 11
        assert checks[-1]["status"] == "verified"
    else:
        with pytest.raises(NotSent):
            runtime.step()
        assert SELL not in screen.events and screen.gold == 10
        assert checks[-1]["status"] == "rejected"
        assert db.history("match", screen.stage)[0].reason == "not_sent"
    assert checks[-1]["polls"] == polls and any(c.get("trigger") == reason for c in checks)
    assert screen.events.count(CELLS["B1"]) == 2 and not db.pending()


@pytest.mark.parametrize("error", [ConnectionError(), AdvisorError("预检超时")])
def test_sale_reread_interruption_before_click_is_not_a_pending_sale(game, error):
    from copy import copy
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    runtime = run(screen, db, {"s": 1})
    reads = 0

    def capture():
        nonlocal reads
        if screen.page == ui.Page.DETAIL and screen.events.count(CELLS["B1"]) == 2:
            reads += 1
            if reads == 3:
                raise error
            frame = copy(screen)
            frame.sell_price = None
            return frame
        return screen

    runtime.game.reader.capture = capture
    with pytest.raises(NotSent):
        runtime.step()
    assert reads == 3 and SELL not in screen.events and not db.pending()
    assert db.history("match", screen.stage)[0].reason == "not_sent"


def test_sale_rechecks_identity_on_detail_without_marking_unknown(game):
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    name = screen.employee_name
    screen.employee_name = lambda **kw: "丙" if screen.events.count(CELLS["B1"]) > 1 else name(**kw)
    with pytest.raises(NotSent):
        run(screen, db, {"s": 1}).step()
    assert SELL not in screen.events and not db.pending() and screen.page == ui.Page.BOARD
    assert db.history("match", screen.stage)[0].status == "rejected"


def test_fight_recovery_does_not_accept_another_node(game):
    screen, db = game
    click = screen.click

    def disconnected(point, check):
        click(point, check)
        if point == ADVANCE:
            raise RuntimeError("出战后断开")

    screen.click = disconnected
    with pytest.raises(RuntimeError):
        run(screen, db, {"fight": True}).step()
    screen.stage = "2-2"
    receipts = []
    runtime = run(screen, db)
    runtime.session.emit = lambda event, **data: receipts.append(data["status"]) if event == "receipt" else None
    assert runtime.recover() == "unknown"
    assert receipts == ["unknown"] and db.pending()
    screen.stage = "1-2"
    assert run(screen, db).recover() == "verified"
    assert screen.events.count(ADVANCE) == 1


def overflow(screen, *, refill=False, disconnect=False):
    screen.page = ui.Page.BENCH_FULL
    screen.units["B2"] = "甲"
    original = screen.click

    def click(point, check):
        original(point, check)
        if point == (480, 260):
            screen.page = ui.Page.BENCH_FULL
        if point == SELL:
            if refill:
                screen.units["B1"] = "丙"
                screen.worn["丙"] = []
                screen.marks["丙"] = np.random.default_rng(99).integers(0, 255, (61, 60, 3), dtype=np.uint8)
            if disconnect:
                raise ConnectionError

    screen.click = click


@pytest.mark.parametrize("refill", [True, False])
def test_overflow_sale_is_a_single_authorized_operation(game, refill):
    screen, db = game
    overflow(screen, refill=refill)
    runtime = run(screen, db, {"s": 1})
    response = runtime.step()
    assert response.status == "replan"
    assert screen.gold == 12 and screen.events.count(SELL) == 1
    record, = db.history("match", screen.stage)
    assert record.status == "verified" and record.before["allowed"] == ["s"]
    assert record.after["page"] == "BOARD"
    assert "bench_marks" not in response.state.public_facts()


def test_overflow_cannot_sell_a_second_unit_or_substitute(game):
    screen, db = game
    overflow(screen)
    with pytest.raises(InvalidPlan):
        run(screen, db, {"s": 1}, {"s": 2}).step()
    screen.worn["乙"] = [PRODUCT]
    with pytest.raises(InvalidPlan):
        run(screen, db, {"s": 1}).step()
    assert SELL not in screen.events and db.pending() is None


def test_overflow_board_occluded_and_crash_after_sale(game):
    screen, db = game
    overflow(screen, disconnect=True, refill=True)
    screen.field_count_matches = lambda slots: screen.page != ui.Page.BENCH_FULL
    screen.bench_slots = lambda: tuple(s for s in screen.slots() if s.zone == "bench")
    with pytest.raises(ConnectionError):
        run(screen, db, {"s": 1}).step()
    assert db.pending().status == "unknown"
    clicks = list(screen.events)
    assert run(screen, db).recover() == "verified"
    assert clicks == screen.events and db.pending() is None


def test_overflow_wrong_balance_never_unlocks_recovery(game):
    screen, db = game
    overflow(screen, disconnect=True)
    with pytest.raises(ConnectionError):
        run(screen, db, {"s": 1}).step()
    screen.gold = 10
    assert run(screen, db).recover() == "unknown"
    assert db.pending() and screen.events.count(SELL) == 1


def test_masked_partner_is_not_a_sellable_detail():
    from tasks.weekly.currency_advisor.edge_board import detail_page

    frame = SimpleNamespace(page=ui.Page.UNKNOWN, stage=None, has=lambda *a, **kw: True)
    assert detail_page(frame) == ui.Page.PARTNER_DETAIL
    frame.has = lambda *a, **kw: "详情" in a
    frame.find = lambda *a, **kw: ui.Label("出售", SELL)
    frame.employee_name = lambda **kw: "乙"
    assert detail_page(frame) == ui.Page.DETAIL
    frame.find = lambda *a, **kw: None
    assert detail_page(frame) == ui.Page.UNKNOWN


def test_overflow_xp_rechecks_board_and_stops_at_one_click(game):
    screen, db = game
    overflow(screen)
    screen.experience_cost = 2
    find, click = screen.find, screen.click
    xp = ui.Label("购买经验", (115, 935))

    def purchase(point, check):
        if point == xp.point:
            screen.events.append(point)
            screen.page = ui.Page.BOARD
            screen.gold -= 2
            screen.level += 1
        else:
            click(point, check)

    screen.find = lambda *names, **kw: xp if xp.text in names else find(*names, **kw)
    screen.click = purchase

    def choose(q):
        assert q.scene == "roster_adjust" and "xp" in q.snapshot.allowed
        return dict(t=q.turn, ms=8, rg=1, ops=[{"xp": 7}])

    runtime = Runtime(EdgeBackend(screen, lambda: screen), LocalAdvisor(choose), PauseController(),
                      db, "match", wait=Wait(0, 0, 3))
    assert runtime.step().status == "replan"
    assert screen.events.count(xp.point) == 1 and screen.level == 5
    assert db.history("match", "1-2")[-1].status == "verified"


def test_overflow_deploy_verifies_new_capacity(game):
    screen, db = game
    overflow(screen)
    del screen.units["F1"]
    drag = screen.drag

    def deploy(start, end, check):
        drag(start, end, check)
        screen.page = ui.Page.BOARD

    screen.drag = deploy
    result = run(screen, db, {"mv": ["B1", "F1"]}).step()
    assert result.status == "replan" and result.state.capacity == (1, 1)
    assert screen.units["F1"] == "乙" and db.pending() is None


@pytest.mark.parametrize("changed", [False, True])
def test_crash_between_swap_steps_can_only_restore_verified_intermediate_board(game, changed):
    screen, db = game
    plan = db.plan

    def interrupt(match, stage, turn, action, before):
        if action == {"mv": ["B1", "F1"]}:
            raise ConnectionError
        return plan(match, stage, turn, action, before)

    db.plan = interrupt
    with pytest.raises(ConnectionError):
        run(screen, db, {"swap": ["B1", "F1"]}).step()
    db.plan = plan
    assert screen.units == {"B2": "甲", "B1": "乙"}
    clicks = list(screen.events)
    assert run(screen, db).recover() == "unknown" and screen.events == clicks
    if changed:
        screen.gold += 1
        assert run(screen, db).recover(rollback_swap=True) == "unknown"
        assert screen.events == clicks and db.interrupted_swap()
    else:
        assert run(screen, db).recover(rollback_swap=True) == "rolled_back"
        assert screen.units == {"F1": "甲", "B1": "乙"} and not db.interrupted_swap()
        assert screen.events == clicks + [(CELLS["B2"], CELLS["F1"])]
        assert run(screen, db).recover(rollback_swap=True) == "clear"


@pytest.mark.parametrize("case", ["collected", "blocked", "persistent"])
def test_direct_shop_checks_rewards_before_scan_and_one_plan(game, case, monkeypatch):
    from tasks.weekly.currency_advisor.edge_match import EdgeMatch
    from tasks.weekly.currency_advisor.match import MatchFlow, View
    from tasks.weekly.currency_advisor.session import Lease

    monkeypatch.setattr("tasks.weekly.currency_advisor.preparation.sleep", lambda _: None)
    screen, db = game
    screen.stage, screen.page, screen.shop_open = "1-3", ui.Page.SHOP, True
    screen.shop_auto_refreshing = False
    screen.shop_refresh_price = 2
    screen.board_traits = ()
    screen.texts = lambda area: ()
    screen.offers = (SimpleNamespace(column=1, name="丙", cost=2, stars=1, point=(800, 310)),)
    screen.shop_slot_empty = lambda i: i != 1
    screen.bench_slots = lambda: tuple(s for s in screen.slots() if s.zone == "bench")
    if case == "blocked":
        screen.units["B2"] = "乙"
    screen.reward_orbs = lambda: ((1406, 357),) if screen.gold == 10 else ()
    toggle = (1650, 967)
    find, click = screen.find, screen.click
    screen.find = lambda *args, area: (ui.Label(args[0], toggle) if args in (("收起",), ("商店",))
                                      else find(*args, area=area))

    def put(point, check):
        if point != toggle:
            return click(point, check)
        screen.events.append(point)
        screen.shop_open = not screen.shop_open
        screen.page = ui.Page.SHOP if screen.shop_open else ui.Page.BOARD

    screen.click = put
    control = PauseController()
    driver = EdgeMatch(Lease.acquire(control, 20))
    driver._observe = lambda: screen
    driver._tap = lambda frame, point: screen.click(point, driver.lease.check)

    def observe():
        driver.frame = screen
        if screen.page == ui.Page.BATTLE:
            driver._record(True)
            return View("HOME", None, active=False)
        return View(screen.page.name, screen.stage)

    def gather(frame, *, track_bench):
        assert frame.page == ui.Page.BOARD and track_bench and CELLS["F1"] not in screen.events
        screen.events.append("gather")
        if case == "collected":
            screen.gold += 2
        if case == "blocked":
            driver.blocked_orbs[screen.stage] = list(frame.reward_orbs())
        return frame

    driver.observe, driver._gather = observe, gather
    requests = []

    def choose(q):
        requests.append((q.scene, q.snapshot.gold))
        return dict(t=q.turn, ms=0, rg=0, ops=[{"fight": True}])

    def factory(match):
        backend = EdgeBackend(screen, lambda: screen, combined=True, rewards_pending=driver.rewards_pending)
        runtime = Runtime(backend, LocalAdvisor(choose), control, db, match, wait=Wait(0, 0, 3))
        runtime.remember(goal={"mode": "normal"})
        return runtime

    flow = MatchFlow(driver, db, factory, driver.lease, series="series", mode="normal", kind="resume", node_plans=1)
    if case == "persistent":
        with pytest.raises(AdvisorError, match="仍检测到晶矿"):
            flow.run()
        assert screen.events == [toggle, "gather", toggle] * 2 + [toggle]
        assert not requests and not db.pending() and not screen.shop_open
    else:
        assert flow.run()
        assert screen.events[:5] == [toggle, "gather", toggle, toggle, CELLS["F1"]]
        assert requests == [("prep_plan", 12 if case == "collected" else 10)]
        assert screen.events.count(ADVANCE) == 1


def setup_combined_shop(screen, monkeypatch, changed=False):
    monkeypatch.setattr("tasks.weekly.currency_advisor.preparation.sleep", lambda _: None)
    screen.page, screen.shop_open = ui.Page.SHOP, True
    screen.items = PARTS.copy()
    screen.board_traits = ("羁绊甲",)
    screen.shop_auto_refreshing = False
    offer_point, toggle = (800, 310), (1650, 967)
    offer = SimpleNamespace(column=1, name="丙", cost=2, stars=1, point=offer_point)
    screen.offers = (offer,)
    screen.shop_slot_empty = lambda i: not screen.offers or i != 1
    screen.bench_slots = lambda: tuple(s for s in screen.slots() if s.zone == "bench")
    screen.shop_refresh_price = 2
    screen.texts = lambda area: ()
    find, click = screen.find, screen.click

    def put(point, check):
        if point == offer_point:
            assert screen.shop_open and "B1" not in screen.units
            screen.offers = ()
            screen.gold -= offer.cost
            screen.units["B1"] = "丙"
            screen.marks["丙"] = np.random.default_rng(93).integers(0, 255, (61, 60, 3), dtype=np.uint8)
            screen.worn["丙"] = []
        elif point == toggle:
            screen.shop_open = not screen.shop_open
            screen.page = ui.Page.SHOP if screen.shop_open else ui.Page.BOARD
            if changed and screen.shop_open:
                offer.name = "丁"
        else:
            return click(point, check)
        screen.events.append(point)

    screen.click = put
    screen.find = lambda *args, area: (ui.Label(args[0], toggle) if args in (("收起",), ("商店",))
                                      else find(*args, area=area))
    return offer_point, toggle


@pytest.mark.parametrize(("limit", "rescan", "success"), [(600, 65, True), (250, 65, False), (600, 166, False)])
def test_combined_shop_rescan_budget(game, monkeypatch, limit, rescan, success):
    from tasks.weekly.currency_advisor.edge_match import EdgeMatch
    from tasks.weekly.currency_advisor.match import MatchFlow, View
    from tasks.weekly.currency_advisor.session import Lease
    from tests.test_tasks.test_advisor_runtime import Advisor

    screen, db = game
    offer_point, _ = setup_combined_shop(screen, monkeypatch)
    clock = [0]
    monkeypatch.setattr("tasks.weekly.currency_advisor.match.monotonic", lambda: clock[0])
    monkeypatch.setattr("tasks.weekly.currency_advisor.session.monotonic", lambda: clock[0])
    control = PauseController()
    driver = EdgeMatch(Lease.acquire(control, limit))
    driver._observe = lambda: screen
    backend = EdgeBackend(screen, lambda: screen, combined=True)
    scan = backend.roster.scan

    def observe():
        driver.frame = screen
        if screen.page == ui.Page.BATTLE:
            driver._record(True)
            return View("HOME", None, active=False)
        return View(screen.page.name, screen.stage)

    def timed_scan(io, initial):
        # R4t 从商店开始约 87 秒发问，195 秒左右返回棋盘，重扫跨过第 240 秒。
        assert not screen.shop_open
        if not screen.offers:
            assert clock[0] == 117 and not db.pending()
            clock[0] = 195 + rescan
        else:
            clock[0] += 87
        io.check()
        scan(io, initial)

    def answer(message):
        clock[0] += 30
        return dict(ok=True, decision=dict(t=message["turn"], ms=2, rg=0, ops=[{"s": 1}, {"b": 2}, {"fight": True}]))

    driver.observe = observe
    backend.roster.scan = timed_scan
    advisor = Advisor(answer)
    runtime = Runtime(backend, advisor, control, db, "series", wait=Wait(0, 0, 3))
    flow = MatchFlow(driver, db, lambda _: runtime, driver.lease, series="series", mode="normal",
                     kind="resume", node_plans=1)
    if success:
        assert flow.run()
    else:
        with pytest.raises(AdvisorError, match="超时"):
            flow.run()
    assert [m["scene"] for m in advisor.requests] == ["prep_plan"]
    assert screen.events.count(SELL) == screen.events.count(offer_point) == 1
    assert screen.events.count(ADVANCE) == int(success)
    assert not db.pending() and not db.interrupted_swap()


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("unstable", [0, 1, 2])
def test_combined_prep_one_plan_across_panels(game, changed, unstable, monkeypatch):
    from tasks.weekly.currency_advisor import UnstableFrame, ViewChanged

    screen, db = game
    offer_point, toggle = setup_combined_shop(screen, monkeypatch, changed)
    queries = []

    def choose(q):
        queries.append(q.scene)
        assert q.snapshot.shop[0].column == 2 and q.snapshot.traits == screen.board_traits
        assert q.snapshot.recipes and q.snapshot.inventory == tuple(PARTS)
        assert {p.name for p in q.snapshot.pieces} == {"甲", "乙"}
        return {"t": q.turn, "ms": 2, "rg": 0,
                "ops": [{"b": 2}, {"s": 1}, {"eq": [PARTS[0], "F1"]}, {"fight": True}]}

    backend = EdgeBackend(screen, lambda: screen, combined=True)
    read = backend.views.read
    failures = []

    def read_panel():
        if queries and screen.shop_open and len(failures) < unstable:
            failures.append(screen.page)
            raise UnstableFrame("切页动画")
        return read()

    backend.views.read = read_panel
    runtime = Runtime(backend, LocalAdvisor(choose), PauseController(), db, "match", wait=Wait(0, 0, 3))
    if changed or unstable == 2:
        with pytest.raises(UnstableFrame if unstable == 2 else ViewChanged):
            runtime.step(expected_view=("SHOP", screen.stage))
        assert offer_point not in screen.events and ADVANCE not in screen.events
        assert screen.events.count(toggle) == 2
        assert not db.pending()
    else:
        result = runtime.step(expected_view=("SHOP", screen.stage))
        assert result.status == "verified" and result.spent == 2
        assert screen.events.count(toggle) == 3 and screen.events.count(offer_point) == 1
        assert screen.worn["甲"] == [PARTS[0]] and screen.page == ui.Page.BATTLE
        assert [r.before["page"] for r in db.history("match", screen.stage)] == ["BOARD", "SHOP", "BOARD", "BOARD"]
    assert queries == ["prep_plan"]
    assert len(failures) == unstable


@pytest.mark.parametrize("scenario", ["ok", "different_turn", "different_source", "changed_inventory"])
def test_manual_equipment_check_requires_verified_move_and_two_equal_reads(game, scenario):
    from dataclasses import replace
    from tasks.weekly.currency_advisor.executor import recover
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    screen, db = game
    unit = Piece("B6", "爻光", 1, 0, "R", 3, cost=3, portrait="aa" * 32)
    initial = Snapshot("2-1", 40, 75, 7, (2, 52), (6, 7), (("bench", 6, 1, 0),), None, None,
                       pieces=(unit,), empty=("R3",), inventory=("和平手枪",), page="BOARD")
    moved = replace(unit, slot="R3", sale=None, portrait="bb" * 32 if scenario == "different_source" else unit.portrait)
    board = replace(initial, capacity=(7, 7), occupied=(("back", 3, 1, 0),), pieces=(moved,), empty=("B6",))
    tx = db.plan("match", "2-1", 44 if scenario == "different_turn" else 45, {"mv": ["B6", "R3"]}, initial.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "verified", after=board.facts())
    tx = db.plan("match", "2-1", 45, {"eq": ["和平手枪", "R3"]}, board.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", after=board.facts())
    calls = []

    def read_check(before, src, dst):
        calls.append((src, dst))
        return replace(board, inventory=()) if scenario == "changed_inventory" and len(calls) == 2 else board

    backend = SimpleNamespace(read_equipment_check=read_check, read=lambda: replace(board, pieces=()))

    def confirm():
        return recover(backend, db, "match", lambda: None, Wait(0, 0, 2), confirmed_no_effect=tx)

    if scenario == "ok":
        assert confirm() == "no_effect" and db.pending() is None
    else:
        with pytest.raises(AdvisorError, match="inventory" if scenario == "changed_inventory" else "pieces"):
            confirm()
        assert db.pending().id == tx
    assert calls == ([("B6", "R3")] * 2 if scenario in ("ok", "changed_inventory") else [])
    assert not screen.events


@pytest.mark.parametrize("case", ["target", "wrong_face", "raised", "gear_conflict", "cost_changed", "direct"])
def test_equipment_check_verifies_source_portrait_and_raised_bench(monkeypatch, case):
    from tasks.weekly.currency_advisor import edge_board
    from tasks.weekly.currency_advisor.snapshot import Piece

    bench = case in ("raised", "gear_conflict")
    slot = ui.Slot("bench", 4, (940, 912), True) if bench else ui.Slot("back", 2, (889, 667), True)
    roster = edge_board.EquipmentCheckRoster("B6", "R3")
    roster.stage = "2-1"
    key = edge_board.position(slot)
    unit = Piece(key, "爻光", 1, 0, "R", cost=None if case == "direct" else 3, portrait="aa" * 32)
    roster.entries[key] = unit, None
    frame = SimpleNamespace(page=ui.Page.BOARD, stage="2-1", crop=lambda area: np.full((3, 104, 3), 230),
                            card_cost=lambda s: 2 if case == "cost_changed" else 3,
                            card_equipment=lambda s: int(case == "gear_conflict" and s == slot),
                            card_stars=lambda s, **kw: 1)

    def matches(frame, card, reference, mark):
        if case == "direct":
            return reference.slot == "R3"
        if bench:
            return card.point == (940, 900) and reference.slot == "B5"
        return reference.slot == "B6" and case != "wrong_face"

    monkeypatch.setattr(edge_board, "_matches", matches)
    assert roster.identify(frame, slot) == (unit if case in ("target", "raised", "direct") else None)


def test_precision_wrench_stays_on_toolbar_and_requires_returned_gear(game):
    screen, db = game
    screen.tool = "s2_precision_wrench.png"
    screen.worn["甲"] = [PRODUCT]
    screen._toolbar_charges = lambda point: None
    drag = screen.drag

    def use(start, end, check):
        drag(start, end, check)
        screen.tool = "s2_precision_wrench.png"

    screen.drag = use
    result = run(screen, db, {"use": ["精密拆装扳手", "F1"]}).step()
    assert result.status == "verified" and screen.items == [PRODUCT]
    assert result.state.tools == (("精密拆装扳手", -1),)


@pytest.mark.parametrize("selection", ["target", "wrong", "unmarked", "preselected", "jump", "flicker", "partial"])
def test_investment_needs_stable_target_before_confirmation(game, selection):
    screen, db = game
    screen.page = ui.Page.CHOICE
    screen.choice = "投资环境"
    screen.investment_groups = ((0,), (1,), (2,)) if selection != "partial" else ((0,), (1, 2))
    screen.investment_refresh_points = ()
    screen.uncollected_investment_columns = frozenset()
    screen.investment_card_point = lambda i: (460 + 500 * i, 393)
    screen.investment_titles = lambda: ("甲", "乙", "丙")
    screen.investment_confirm = lambda **kw: (ui.Label("确认", CONFIRM)
                                             if screen.events or selection == "preselected" else None)
    reads = 0

    def find(*labels, area):
        nonlocal reads
        if "已选中" in labels and screen.events:
            if area[0] == 290:
                reads += 1
            marked = {"target": 960, "wrong": 460, "partial": 960, "flicker": 960 if reads == 1 else 0}
            x = marked.get(selection, 0)
            if area[0] < x < area[2]:
                return ui.Label("已选中", (x, 250))

    def click(point, check):
        screen.events.append(point)
        if point == CONFIRM or selection == "jump":
            screen.page = ui.Page.BOARD

    screen.find, screen.click = find, click
    runtime = run(screen, db, {"pick": 2})
    if selection == "target":
        assert runtime.step().status == "verified"
        assert reads >= 2 and screen.events == [(960, 393), CONFIRM]
        assert db.history("match", screen.stage)[0].reason == "selection_confirmed"
        assert db.load_context("match")["investments"] == ["乙"]
        return
    with pytest.raises(AdvisorError):
        runtime.step()
    assert screen.events == ([] if selection == "preselected" else [(960, 393)])
    if selection == "preselected":
        assert not db.pending()
    else:
        assert db.pending().status == "unknown"
        assert runtime.recover() == "unknown"
        with pytest.raises(AdvisorError, match="交易前不同"):
            runtime.recover(confirmed_no_effect=db.pending().id)
        assert screen.events == [(960, 393)]
    assert "investments" not in db.load_context("match")


@pytest.mark.parametrize("shop", [True, False])
@pytest.mark.parametrize("scenario", ["retry", "late", "transition", "balance", "timeout", "changed_button"])
def test_shop_switch_retries_only_on_unchanged_source(monkeypatch, shop, scenario):
    from tasks.weekly.currency_advisor import preparation

    monkeypatch.setattr(preparation, "sleep", lambda _: None)
    taps = []
    reads = 0
    point = (1624, 982)

    def frame(opened, gold=10, moving=False, button=point):
        return SimpleNamespace(page=ui.Page.SHOP if opened else ui.Page.BOARD, stage="1-1", gold=gold,
                               shop_open=opened, preparation_banner=moving, shop_auto_refreshing=False,
                               find=lambda label, area: ui.Label(label, button))

    def capture():
        nonlocal reads
        reads += 1
        if scenario == "retry" and len(taps) == 2 or scenario == "late" and reads >= 14:
            return frame(shop)
        if scenario == "transition" and reads == 5:
            return frame(not shop, moving=True)
        if scenario == "balance" and reads >= 5:
            return frame(not shop, gold=9)
        if scenario == "changed_button" and reads >= 14:
            return frame(not shop, button=(1600, 975))
        return frame(not shop)

    def toggle():
        return preparation.switch_panel(capture, lambda f, p: taps.append(p), frame(not shop), shop=shop)

    if scenario in ("retry", "late"):
        assert toggle().shop_open == shop
    else:
        with pytest.raises(AdvisorError):
            toggle()
    assert taps == [point] * (2 if scenario in ("retry", "timeout") else 1)


def test_r3_close_shop_preserves_overflow_page(monkeypatch):
    from tasks.weekly.currency_advisor import preparation

    monkeypatch.setattr(preparation, "sleep", lambda _: None)
    events = []

    def capture():
        name = "商店" if events else "收起"
        return SimpleNamespace(page=ui.Page.BENCH_FULL, shop_open=not events, gold=7, stage="1-1",
                               shop_auto_refreshing=False, preparation_banner=False,
                               find=lambda label, area: ui.Label(label, (1623, 982)) if label == name else None)

    after = preparation.switch_panel(capture, lambda _, point: events.append(point), capture(), shop=False)
    assert events == [(1623, 982)] and not after.shop_open and after.page == ui.Page.BENCH_FULL


@pytest.mark.parametrize("scenario", ["success", "retry", "late", "changed", "unknown", "timeout", "blocked"])
def test_r4_detail_recovery_uses_only_stable_panel(game, scenario):
    from tasks.weekly.currency_advisor import detail
    from tasks.weekly.currency_advisor.adapter import Interaction
    from tasks.weekly.currency_advisor.telemetry import Stats
    import json

    screen, _ = game
    screen.page, screen.selected = ui.Page.DETAIL, "B1"
    screen.texts = lambda area: (ui.Label("障碍", (480, 260)),) if scenario == "blocked" else ()
    hits, lines = [], []
    reads = 0

    def capture():
        nonlocal reads
        reads += 1
        if scenario == "late" and reads == 8:
            screen.page = ui.Page.BOARD
        if scenario == "changed" and reads == 4:
            screen.stage = "1-3"
        if scenario == "unknown" and reads == 4:
            screen.page = ui.Page.UNKNOWN
        if scenario == "unknown" and reads == 5:
            screen.page = ui.Page.DETAIL
        return screen

    def click(point, check):
        hits.append(point)
        if scenario == "success" or (scenario == "retry" and len(hits) == 2):
            screen.page = ui.Page.BOARD

    screen.click = click
    io = Interaction(screen, capture, None, lambda: None, emit=Stats(lines.append))
    if scenario in ("success", "retry", "late"):
        assert detail.close(io, "1-2", screen, resume=True).page == ui.Page.BOARD
    else:
        with pytest.raises(AdvisorError, match="最后页面"):
            detail.close(io, "1-2", screen, resume=True)
    expected = 2 if scenario in ("retry", "timeout") else 0 if scenario == "blocked" else 1
    assert hits == list(detail.DISMISS[:expected]) and reads <= 15
    summary = json.loads(lines[-1])
    assert summary["op"] == "detail_close" and summary["attempts"] == expected
    assert summary["page"] == screen.page.name and "乙" not in str(lines)


def test_step_closes_residual_detail_before_fresh_scan(game):
    screen, db = game
    screen.page, screen.selected = ui.Page.DETAIL, "B1"
    backend = EdgeBackend(screen, lambda: screen, expected_view=("DETAIL", screen.stage))
    provider = LocalAdvisor(lambda q: dict(t=q.turn, ms=0, rg=0, ops=[]))
    runtime = Runtime(backend, provider, PauseController(), db, "match", single_step=True)
    assert runtime.step(expected_view=("DETAIL", screen.stage)).status == "skipped"
    assert screen.events[0] == (480, 260) and screen.page == ui.Page.BOARD
    assert not db.history("match", screen.stage)


def test_step_cannot_close_detail_on_different_stage(game):
    screen, _ = game
    screen.page, screen.selected = ui.Page.DETAIL, "B1"
    backend = EdgeBackend(screen, lambda: screen, expected_view=("DETAIL", "2-1"))
    with pytest.raises(AdvisorError):
        backend.prepare(lambda: None)
    assert not screen.events


@pytest.mark.parametrize("change", ["identical", "new_stage", "expired", "stars", "portrait", "equipment", "cost"])
def test_r4_scan_reuses_verified_slots_across_step_processes(game, change, monkeypatch):
    import json
    from tasks.weekly.currency_advisor import scan_cache
    from tasks.weekly.currency_advisor.telemetry import Stats

    screen, db = game
    run(screen, db).step()
    assert len(screen.events) == 4
    screen.events.clear()
    if change == "new_stage":
        screen.stage = "2-1"
    elif change == "expired":
        monkeypatch.setattr(scan_cache, "time", lambda: db.load_scan("match")["time"] + 601)
    elif change == "stars":
        screen.card_stars = lambda slot, **kwargs: 2 if slot.zone == "bench" else 1
    elif change == "portrait":
        screen.marks["乙"] = np.random.default_rng(101).integers(0, 255, (61, 60, 3), dtype=np.uint8)
    elif change == "equipment":
        screen.worn["乙"].append("装备")
    elif change == "cost":
        screen.card_cost = lambda slot: 3 if slot.zone == "bench" else 1
    lines = []
    runtime = Runtime(EdgeBackend(screen, lambda: screen), LocalAdvisor(
        lambda q: dict(t=q.turn, ms=0, rg=0, ops=[])), PauseController(), db, "match", emit=Stats(lines.append))
    assert runtime.step().status == "skipped"
    expected = 0 if change == "identical" else 2 if change in ("new_stage", "expired") else 1
    assert len(screen.events) == 2 * expected
    if expected == 1:
        assert screen.events[0] == CELLS["B1"]
    metrics = next(item for item in map(json.loads, lines) if item["event"] == "scan")
    assert (metrics["scanned"], metrics["reused"]) == (expected, 2 - expected)
    assert "roster_cache" not in db.load_context("match")


def test_scan_reuses_unique_noisy_portrait_without_drifting_cache(game):
    from tasks.weekly.currency_advisor.edge_board import signature

    screen, db = game
    screen.card_role = lambda _: (True, False)
    run(screen, db).step()
    saved = db.load_scan("match")
    screen.events.clear()
    mark = screen.marks["乙"]
    mark[2:7, 10:29] = 255 - mark[2:7, 10:29]
    token = signature(mark)
    assert 0 < (int(token, 16) ^ int(saved["units"]["B1"]["portrait"], 16)).bit_count() <= 24
    result = run(screen, db).step()
    assert not screen.events
    assert next(p.portrait for p in result.state.pieces if p.slot == "B1") == token
    assert db.load_scan("match") == saved


@pytest.mark.parametrize("fault", ["ambiguous", "mismatch", "no_role", "different_role"])
def test_scan_near_match_requires_unique_portrait_and_visible_role(fault):
    from tasks.weekly.currency_advisor.scan_cache import ScanCache
    from tasks.weekly.currency_advisor.snapshot import Piece

    screen = Screen()
    if fault != "no_role":
        screen.card_role = lambda _: (fault != "different_role", fault == "different_role")
    cache = ScanCache()
    unit = Piece("B1", "乙", 1, 0, "F", cost=1, portrait="ab" * 32)
    entries = {"B1": (unit, None)}
    if fault == "ambiguous":
        entries["B2"] = (Piece("B2", "甲", 1, 0, "F", cost=1, portrait="a9" + "ab" * 31), None)
    cache.update(screen.stage, screen.page.name, entries, set())
    token = "54" * 32 if fault == "mismatch" else "aa" + "ab" * 31
    assert cache.lookup(screen, screen.slots()[1], "B1", token, 1) is None


def test_r4_cached_sale_rechecks_live_price(game):
    screen, db = game
    run(screen, db).step()
    screen.sell_price += 1
    with pytest.raises(AdvisorError):
        run(screen, db, {"s": 1}).step()
    assert SELL not in screen.events and not db.pending()


@pytest.mark.parametrize("panel", [ui.Page.DETAIL, ui.Page.PARTNER_DETAIL])
def test_r4_masked_stage_retry_after_known_open_only(game, panel):
    from tasks.weekly.currency_advisor import detail
    from tasks.weekly.currency_advisor.adapter import Interaction

    screen, _ = game
    stage = screen.stage
    screen.page, screen.selected, screen.stage = panel, "B1", None
    screen.value = lambda *args: "伙伴"

    def click(point, check):
        screen.events.append(point)
        if len(screen.events) == 2:
            screen.stage, screen.page = stage, ui.Page.BOARD

    screen.click = click
    io = Interaction(screen, lambda: screen, None, lambda: None)
    with pytest.raises(AdvisorError):
        detail.close(io, stage, screen, resume=True)
    assert not screen.events
    assert detail.close(io, stage, screen, slot="B1").page == ui.Page.BOARD
    assert screen.events == list(detail.DISMISS)


def test_r4_recovered_detail_handles_overflow(game):
    screen, db = game
    overflow(screen)
    screen.page, screen.selected = ui.Page.DETAIL, "B1"
    view = ("DETAIL", screen.stage)
    backend = EdgeBackend(screen, lambda: screen, expected_view=view)
    provider = LocalAdvisor(lambda q: dict(t=q.turn, ms=0, rg=0, ops=[]))
    runtime = Runtime(backend, provider, PauseController(), db, "match", single_step=True)
    result = runtime.step(expected_view=view)
    assert result.state.page == "BENCH_FULL" and screen.page == ui.Page.BENCH_FULL
    assert SELL not in screen.events and not db.pending()


def test_r4_diagnostics_link_transaction_and_receipt(game):
    import json
    from tasks.weekly.currency_advisor.telemetry import Stats

    screen, db = game
    lines = []
    runtime = Runtime(EdgeBackend(screen, lambda: screen), LocalAdvisor(
        lambda q: dict(t=q.turn, ms=0, rg=0, ops=[{"s": 1}])), PauseController(), db, "match",
        wait=Wait(0, 0, 3), emit=Stats(lines.append))
    assert runtime.step().status == "verified"
    tx = db.history("match", screen.stage)[0]
    events = [item for item in map(json.loads, lines) if item.get("tx") == tx.id]
    assert [item["status"] for item in events if item["event"] == "action"] == ["planned", "attempted", "verified"]
    receipt, = [item for item in events if item["event"] == "receipt"]
    assert receipt["polls"] == 2 and receipt["op"] == "s" and receipt["page"] == "BOARD"
    assert all("乙" not in line and "portrait" not in line and "match" not in line for line in lines)


def _investment_info(first="爆晶矿·金", second="长期主义", hp=77, stage="2-2"):
    labels = (("备战阶段", 471, 46), ("购买经验", 298, 863), ("出战", 1818, 750), ("商店", 1624, 982),
              ("投资环境", 961, 198), ("策略大师", 858, 246), ("投资策略", 960, 378),
              (first, 864, 426), (second, 858, 566), ("长期主义", 858, 598))
    frame = ui.Frame(Screen.image, tuple(ui.Label(s, (x, y)) for s, x, y in labels if s))
    frame.__dict__.update(page=ui.Page.CHOICE, choice="投资环境", stage=stage, squad_health=hp,
                          gold=62, level=7, experience=(4, 52))
    return frame


def _pending_strategy(db, *, broken=False, first="爆晶矿·金", duplicate=False):
    def choice(kind, *options):
        return dict(page="CHOICE", stage="choice/CHOICE/" + kind, choice_kind=kind, choices=list(options))

    def record(before, action, after):
        tx = db.plan("match", before["stage"], 1, action, before)
        db.transition(tx, "attempted")
        db.transition(tx, "verified" if after else "unknown", after=after)

    kind = "请选择投资策略"
    garden = dict(stage="2-2", page="GARDEN", hp=77, choice_kind="奇兽花园")
    record(choice("投资环境", "策略大师"), {"pick": 1}, garden)
    record(choice(kind, first), {"pick": 1}, garden)
    initial = choice(kind, "长期主义", "退化", "李生素数")
    final = choice(kind, "长期主义", "长期主义" if duplicate else "退化", "团队力量·金")
    record(garden, {"pick": 2}, final if broken else initial)
    record(initial, {"reroll": "right"}, final)
    record(final, {"pick": 1}, None)


@pytest.mark.parametrize("change", [{}, {"hp": 76}, {"stage": "2-3"}, {"first": "退化"}, {"second": "退化"}])
def test_recover_strategy_info_requires_matching_stable_panel(game, change):
    from tasks.weekly.currency_advisor.executor import recover

    screen, db = game
    _pending_strategy(db)
    frames = iter([_investment_info()] * 3 + [_investment_info(**change)] * 6)
    backend = EdgeBackend(screen, lambda: next(frames))
    outcome = recover(backend, db, "match", lambda: None, Wait(0, 0, 3))
    assert not screen.events
    if change:
        assert outcome == "unknown" and db.pending().status == "unknown"
    else:
        assert outcome == "verified" and db.pending() is None
        assert db.history("match", "choice/CHOICE/请选择投资策略")[-1].after["allowed"] == []


@pytest.mark.parametrize("change", [{"broken": True}, {"first": "长期主义"}, {"duplicate": True}])
def test_strategy_panel_rejects_ambiguous_history(game, change):
    from tasks.weekly.currency_advisor import investment

    _, db = game
    _pending_strategy(db, **change)
    pending = db.pending()
    assert investment.expected_panel(db.history("match", pending.stage, all_stages=True), pending) is None


def test_investment_info_ignores_body_and_rejects_extra_rows():
    from tasks.weekly.currency_advisor import investment

    assert investment.info_panel(_investment_info(second="")) is None
    for point in ((865, 566), (865, 706)):
        frame = _investment_info()
        frame.labels += (ui.Label("退化", point),)
        assert investment.info_panel(frame) is None


def test_recover_strategy_one_matching_read_keeps_lock(game):
    from tasks.weekly.currency_advisor.executor import recover

    screen, db = game
    _pending_strategy(db)
    frames = iter([_investment_info(hp=76)] * 3 + [_investment_info()] * 3)
    backend = EdgeBackend(screen, lambda: next(frames))
    assert recover(backend, db, "match", lambda: None, Wait(0, 0, 2)) == "unknown"
    assert db.pending().status == "unknown" and not screen.events


@pytest.mark.parametrize("fault", ["none", "both_match", "bench_only", "wrong_face", "original_changed",
                                   "gear", "copy_gear", "cost", "role", "extra_move", "source_occupied",
                                   "other_name", "different_stage", "unreadable"])
def test_equipped_back_to_bench_needs_same_copy_and_unique_move(monkeypatch, fault):
    from dataclasses import asdict, replace
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece
    from tasks.weekly.currency_wars_strategy import Slot

    rng = np.random.default_rng(109)
    face, different = rng.integers(0, 256, (2, 61, 60, 3), dtype=np.uint8)
    source = Piece("R3", "爻光", 1, 1, "R", equipment=("和平手枪",), cost=3, portrait=eb.signature(different))
    copy = Piece("B7", "爻光", 1, 0, "R", cost=3, portrait=eb.signature(face))
    if fault == "other_name":
        copy = replace(copy, name="其他")
    roster = eb.Roster()
    roster.restore(dict(stage="2-4", pieces=[asdict(source), asdict(copy)]))
    slots = {
        "R3": Slot("back", 2, (889, 667), fault == "source_occupied"),
        "B3": Slot("bench", 2, (690, 912), True),
        "B7": Slot("bench", 6, (1190, 912), True),
    }
    if fault == "extra_move":
        slots["B4"] = Slot("bench", 3, (815, 912), True)
    monkeypatch.setattr(eb, "available", lambda _: slots)
    monkeypatch.setattr(eb, "_matches", lambda f, s, u, m:
                        fault == "both_match" or fault == "bench_only" and u.slot == "B7")
    frame = SimpleNamespace(
        page=ui.Page.BOARD, stage="2-5" if fault == "different_stage" else "2-4",
        card_equipment=lambda s: (1 if fault == "copy_gear" else 0) if s.index == 6 else
        (None if fault == "unreadable" else 0 if fault == "gear" else 1),
        card_stars=lambda s, **kw: 1, card_cost=lambda s: 2 if fault == "cost" else 3,
        card_role=lambda s: (fault == "role", True),
        slot_mark=lambda p: face if p == (691, 912) and fault != "wrong_face" else different,
        slot_portrait_score=lambda p, mark: 0.5 if fault == "original_changed" else 0.96,
    )
    result = roster.identify(frame, slots["B3"])
    if fault in ("none", "both_match", "bench_only"):
        assert result == replace(source, slot="B3")
    else:
        assert result is None


@pytest.mark.parametrize("equipment,expected", [
    (("天基轨道炮",), True),
    (("未知成品",), False),
    ((), False),
])
def test_equipped_copy_accepts_back_underread_named_equipment_only(monkeypatch, equipment, expected):
    from dataclasses import asdict, replace
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece
    from tasks.weekly.currency_wars_strategy import Slot

    rng = np.random.default_rng(111)
    face, different = rng.integers(0, 256, (2, 61, 60, 3), dtype=np.uint8)
    source = Piece("R1", "翡翠", 1, 0, "R", equipment=equipment, cost=5, portrait=eb.signature(different))
    copy = Piece("B3", "翡翠", 1, 0, "R", cost=5, portrait=eb.signature(face))
    roster = eb.Roster()
    roster.restore(dict(stage="3-6", pieces=[asdict(source), asdict(copy)]))
    slots = {
        "R1": Slot("back", 0, (605, 667), False),
        "B2": Slot("bench", 1, (565, 912), True),
        "B3": Slot("bench", 2, (690, 912), True),
    }
    monkeypatch.setattr(eb, "available", lambda _: slots)
    monkeypatch.setattr(eb, "_matches", lambda f, s, u, m: u.slot == "B3")
    frame = SimpleNamespace(
        page=ui.Page.BOARD, stage="3-6",
        card_equipment=lambda s: 1 if s.index == 1 else 0,
        card_stars=lambda s, **kw: 1,
        card_cost=lambda s: 5,
        card_role=lambda s: (False, True),
        slot_mark=lambda p: face if p[0] in (564, 565, 566, 690) else different,
        slot_portrait_score=lambda p, mark: 0.99,
    )
    result = roster.identify(frame, slots["B2"])
    if expected:
        assert result == replace(source, slot="B2", gear=1)
    else:
        assert result is None


@pytest.mark.parametrize("fault", ["none", "far_distance", "other_close", "copy_moved", "copy_gear",
                                   "cost", "stars", "gear", "role", "overflow", "wrong_page"])
def test_restored_back_retaining_bench_portrait_requires_same_slot_and_facts(monkeypatch, fault):
    from dataclasses import asdict, replace
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece
    from tasks.weekly.currency_wars_strategy import Slot

    rng = np.random.default_rng(108)
    face = rng.integers(0, 256, (61, 60, 3), dtype=np.uint8)
    area = np.zeros((96, 92, 3), dtype=np.uint8)
    area[25:86, 16:76] = face
    sig = eb.signature(face)
    far_sig = format(int(sig, 16) ^ ((1 << 33) - 1), "064x")
    close_sig = format(int(sig, 16) ^ ((1 << 28) - 1), "064x")
    target = Piece("R4", "千冶·刃", 1, 0, "FR", cost=4, portrait=far_sig if fault == "far_distance" else sig)
    pieces = [asdict(target)]
    slots = {"R4": Slot("back", 3, (1031, 667), True)}
    if fault == "other_close":
        pieces.append(asdict(Piece("B6", "那刻夏", 1, 0, "F", cost=1, portrait=close_sig)))
    elif fault in ("copy_moved", "copy_gear"):
        pieces.append(asdict(Piece("B7", "千冶·刃", 1, 0, "FR", cost=4, portrait=close_sig)))
        if fault == "copy_gear":
            slots["B7"] = Slot("bench", 6, (1190, 912), True)
    roster = eb.Roster()
    roster.restore(dict(stage="2-4", page="BENCH_FULL" if fault == "overflow" else "BOARD", pieces=pieces))
    monkeypatch.setattr(eb, "_back_as_bench", lambda a, x: a)
    monkeypatch.setattr(eb, "_matches", lambda f, s, u, m: False)
    monkeypatch.setattr(eb, "available", lambda _: slots)
    frame = SimpleNamespace(
        page=ui.Page.SHOP if fault == "wrong_page" else ui.Page.BOARD,
        stage="2-4",
        crop=lambda box: area,
        card_stars=lambda s, **kw: 2 if fault == "stars" and s.zone == "back" else 1,
        card_equipment=lambda s: 1 if (fault == "gear" and s.zone == "back") or (fault == "copy_gear" and s.zone == "bench") else 0,
        card_cost=lambda s: 3 if fault == "cost" else 4,
        card_role=lambda s: (True, fault != "role"),
    )
    result = roster.identify(frame, slots["R4"])
    if fault == "none":
        assert result == target
    else:
        assert result is None


@pytest.mark.parametrize("fault", [None, "other_unit", "src_still_occupied", "bench_changed",
                                   "gold_changed", "heading_missing", "blocked", "empty_roster"])
def test_dragon_bond_move_receipt_verifies_only_danheng_bench_to_front(fault):
    from dataclasses import asdict
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot
    from tasks.weekly.currency_wars_strategy import Slot

    danheng = Piece("B5", "丹恒·饮月" if fault != "other_unit" else "万敌", 1, 0, "F", cost=5, portrait="ab" * 32)
    other = Piece("B4", "长夜月", 1, 0, "FR", cost=1, portrait="cd" * 32)
    before = Snapshot(
        "2-5", 45, 77, 8, (4, 72), (7, 8),
        (("bench", 4, 1, 0), ("bench", 5, 1, 0)), None, None,
        pieces=(danheng, other),
        empty=("F4", "B6"),
        page="BOARD",
    ).facts()
    base_choice = Snapshot("2-5", 45, 77, None, None, None, None, None, None,
                           page="DRAGON_BOND", choices=("召唤", "治疗", "连击", "反击"),
                           choice_kind="双龙吟", allowed=("pick",))
    roster = eb.Roster()
    if fault != "empty_roster":
        roster.restore(before)
    bench = [
        Slot("bench", 3, (815, 912), True),
        Slot("bench", 4, (940, 912), fault == "src_still_occupied", blocked=fault == "blocked"),
        Slot("bench", 5, (1065, 912), False),
    ]
    frame = SimpleNamespace(
        stage="2-5", shop_open=False,
        dragon_bond_heading=(True, fault != "heading_missing"),
        gold=44 if fault == "gold_changed" else 45,
        level=8, experience=(4, 72),
        locked_bench_slots=(),
        bench_slots=lambda: bench,
        card_stars=lambda s, **kw: 2 if fault == "bench_changed" and s.index == 3 else 1,
        card_equipment=lambda s: 0,
    )
    after = roster.dragon_bond_view(frame, base_choice)
    if fault == "empty_roster":
        assert after == base_choice
        return
    outcome = eb.receipt(Op("mv", ("B5", "F4")), before, after)
    assert outcome == ("verified" if fault is None else "unknown")


def test_maybe_discard_console_throttles_and_swallows_errors(monkeypatch):
    from tasks.weekly.currency_advisor import adapter

    clock = [1000.0]
    calls = []
    monkeypatch.setattr(adapter, "monotonic", lambda: clock[0])
    monkeypatch.setattr(adapter, "_last_console_discard", 0.0)

    def execute_cdp_cmd(cmd, params):
        calls.append((cmd, params))
        if len(calls) == 2:
            raise RuntimeError("cdp failed")

    cloud_game = SimpleNamespace(execute_cdp_cmd=execute_cdp_cmd)
    adapter._maybe_discard_console(cloud_game)
    assert len(calls) == 1 and calls[0] == ("Runtime.discardConsoleEntries", {})

    # 150 秒内节流不重复触发
    clock[0] += adapter.CONSOLE_DISCARD_INTERVAL - 1
    adapter._maybe_discard_console(cloud_game)
    assert len(calls) == 1

    # 超过 150 秒再次触发且异常不向上传播
    clock[0] += 2
    adapter._maybe_discard_console(cloud_game)
    assert len(calls) == 2


def test_sale_normalizes_truncated_trailblazer_and_cache(game):
    from copy import copy
    from time import time
    from tasks.weekly.currency_advisor.scan_cache import ScanCache

    screen, db = game
    screen.sell_price = 3
    names = iter(["键山", "键山", "键山雏", "键山雏"])
    prices = iter([None, 3, 3])
    checks = []
    runtime = run(screen, db, {"s": 1})
    runtime.game.emit = lambda event, **data: checks.append(data) if data.get("op") == "sale_check" else None

    def capture():
        if screen.page != ui.Page.DETAIL or screen.selected != "B1":
            return screen
        frame = copy(screen)
        name = next(names, "键山雏")
        frame.employee_name = lambda **kw: name
        frame.equipped_names = lambda: ()
        if screen.events.count(CELLS["B1"]) == 2:
            frame.sell_price = next(prices, 3)
        return frame

    runtime.game.reader.capture = capture
    assert runtime.step().status == "verified"
    assert screen.events.count(SELL) == 1
    assert checks[-1]["status"] == "verified" and not db.pending()
    assert db.history("match", screen.stage)[0].before["pieces"][1]["name"] == "开拓者"

    cache = ScanCache()
    cache.bind({
        "stage": "3-1", "page": "BOARD", "time": time(),
        "units": {"B5": dict(slot="B5", name="键山", stars=1, gear=0, roles="FR", sale=3,
                             equipment=[], cost=3, portrait="ab" * 32)},
    }, None)
    slot = ui.Slot("bench", 4, (940, 912), True)
    frame = SimpleNamespace(stage="3-1", page=ui.Page.BOARD, card_cost=lambda s: 3,
                            card_equipment=lambda s: 0, card_role=lambda s: (True, True))
    cached = cache.lookup(frame, slot, "B5", "ab" * 32, 1)
    assert cached is not None and cached.name == "开拓者"


@pytest.mark.parametrize(("names", "expected_ok", "expected_trigger"), [
    ([None, "乙", "乙"], True, "verified"),
    ([None, None, "乙"], False, "identity"),
    ([None, "丙", "丙"], False, "identity"),
])
def test_sale_tolerates_first_poll_unreadable_name_but_rejects_second(game, names, expected_ok, expected_trigger):
    from copy import copy
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    screen.sell_price = 1
    samples = iter(names)
    checks = []
    runtime = run(screen, db, {"s": 1})
    runtime.game.emit = lambda event, **data: checks.append(data) if data.get("op") == "sale_check" else None

    def capture():
        if screen.page != ui.Page.DETAIL or screen.events.count(CELLS["B1"]) != 2:
            return screen
        frame = copy(screen)
        name = next(samples, names[-1])
        frame.employee_name = lambda **kw: name
        return frame

    runtime.game.reader.capture = capture
    if expected_ok:
        assert runtime.step().status == "verified"
        assert screen.events.count(SELL) == 1
        assert checks[0]["status"] == "reread" and checks[0]["trigger"] == "identity_unreadable"
        assert checks[-1]["status"] == expected_trigger
    else:
        with pytest.raises(NotSent):
            runtime.step()
        assert SELL not in screen.events
        assert checks[-1]["status"] == "rejected" and checks[-1]["trigger"] == expected_trigger
    assert not db.pending()


@pytest.mark.parametrize(("frames", "expected_ok", "expected_status", "expected_polls"), [
    (["gear", "ok", "ok"], True, "verified", 3),
    (["gear", "gear", "ok"], False, "rejected", 2),
])
def test_sale_tolerates_first_poll_transient_equipment_but_rejects_second(
    game, frames, expected_ok, expected_status, expected_polls
):
    from copy import copy
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    screen.sell_price = 1
    samples = iter(frames)
    checks = []
    runtime = run(screen, db, {"s": 1})
    runtime.game.emit = lambda event, **data: checks.append(data) if data.get("op") == "sale_check" else None

    def capture():
        if screen.page != ui.Page.DETAIL or screen.events.count(CELLS["B1"]) != 2:
            return screen
        frame = copy(screen)
        if next(samples, frames[-1]) == "gear":
            frame.equipped_slots = lambda: (np.array([[[0]], [[255]]]),)
        return frame

    runtime.game.reader.capture = capture
    if expected_ok:
        assert runtime.step().status == "verified"
        assert screen.events.count(SELL) == 1
        assert checks[0]["status"] == "reread" and checks[0]["trigger"] == "equipment"
        assert checks[-1]["status"] == expected_status and checks[-1]["polls"] == expected_polls
    else:
        with pytest.raises(NotSent):
            runtime.step()
        assert SELL not in screen.events and not db.pending()
        assert checks[-1]["status"] == expected_status and checks[-1]["trigger"] == "equipment"
        assert checks[-1]["polls"] == expected_polls


@pytest.mark.parametrize(("golds", "expected_ok"), [
    ([None, 10], True),
    ([None, None], False),
])
def test_detail_open_tolerates_single_frame_precheck_flicker(game, golds, expected_ok):
    from copy import copy
    from tasks.weekly.currency_advisor.executor import NotSent

    screen, db = game
    screen.sell_price = 1
    samples = iter(golds)
    runtime = run(screen, db, {"s": 1})

    seen = 0

    def capture():
        nonlocal seen
        pending = db.pending()
        if (screen.page != ui.Page.BOARD or screen.events.count(CELLS["B1"]) != 1
                or pending is None or pending.status != "attempted"):
            return screen
        seen += 1
        if seen == 1:
            return screen
        frame = copy(screen)
        frame.gold = next(samples, golds[-1])
        return frame

    runtime.game.reader.capture = capture
    if expected_ok:
        assert runtime.step().status == "verified"
        assert screen.events.count(SELL) == 1
    else:
        with pytest.raises(NotSent):
            runtime.step()
        assert SELL not in screen.events and not db.pending()


def test_ranger_move_receipt_verifies_busitu_deploy_and_rejects_mismatches():
    from dataclasses import replace
    from tasks.weekly.currency_advisor import edge_board
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Snapshot

    op = Op("mv", ("B8", "R7"))
    before = {
        "page": "BOARD",
        "stage": "3-6",
        "gold": 57,
        "level": 10,
        "exp": None,
        "capacity": [9, 10],
        "empty": ["R7", "B7"],
        "occupied": [["bench", 1, 2, 0], ["bench", 8, 1, 0]],
        "pieces": [{"slot": "B8", "name": "不死途", "stars": 1, "gear": 0, "roles": "R"}],
    }
    after = Snapshot(
        "3-6", 57, None, 10, None, None, (("bench", 1, 2, 0),), None, None,
        page="RANGER", empty=("B7", "B8"), choices=("万敌", "大黑塔"),
        choice_kind="巡海游侠任命", allowed=("pick",),
    )
    assert edge_board.receipt(op, before, after) == "verified"

    before_lv9 = {**before, "level": 9, "exp": [20, 84]}
    after_lv9 = replace(after, level=9, exp=(20, 84))
    assert edge_board.receipt(op, before_lv9, after_lv9) == "verified"

    wrong_unit = {**before, "pieces": [{"slot": "B8", "name": "克拉拉", "stars": 1, "gear": 0, "roles": "R"}]}
    assert edge_board.receipt(op, wrong_unit, after) == "unknown"
    assert edge_board.ranger_move_issue(op, wrong_unit, after)[0] == "ranger_unit"

    unchanged_bench = replace(after, occupied=(("bench", 1, 2, 0), ("bench", 8, 1, 0)), empty=("B7",))
    assert edge_board.receipt(op, before, unchanged_bench) == "unknown"
    assert edge_board.ranger_move_issue(op, before, unchanged_bench)[0] == "ranger_bench"

    gold_changed = replace(after, gold=55)
    assert edge_board.receipt(op, before, gold_changed) == "unknown"
    assert edge_board.ranger_move_issue(op, before, gold_changed)[0] == "ranger_resources"


def test_craft_prompt_infers_product_from_ingredients_when_preview_name_missing(game):
    from tasks.weekly.currency_advisor import adapter, edge_items
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    screen, _ = game
    prompt_frame = SimpleNamespace(
        image=screen.image,
        page=ui.Page.INVENTORY_CRAFT,
        stage="3-1",
        gold=35,
        squad_health=92,
        level=9,
        experience=(12, 84),
        capacity=(9, 9),
        preparation_banner=False,
        a820=True,
        inventory_craft_prompt=((1706, 404), (1821, 403),
                                ui.Equipment(None, ("折叠小刀", "蓝钻"))),
    )
    state = adapter.read_visible(prompt_frame)
    assert state.page == "INVENTORY_CRAFT" and state.allowed == ()
    assert state.recipes == (("折叠小刀", "蓝钻", "连击星徽"),)

    # 验证 send() 内部的 prompt 等待兜底：recipe.name 为 None 时可由材料反推连击星徽并点击确认
    events = []
    before = Snapshot("3-1", 35, 92, 9, (12, 84), (9, 9), (("front", 4, 1, 0),), None, None,
                      pieces=(Piece("F4", "甲", 1, 0, "F"),),
                      inventory=("折叠小刀", "蓝钻"),
                      recipes=(("折叠小刀", "蓝钻", "连击星徽"),), page="BOARD")
    stock_state = ["initial"]

    class FakeIO:
        def check(self): pass
        def emit(self, *args, **kwargs): pass
        def ensure_target(self, f, key, b):
            return ui.Slot("front", 3, (1200, 420), True)
        def drag(self, a, b):
            events.append(("drag", a, b))
            stock_state[0] = "prompt"
        def wait(self, predicate, **_kwargs):
            if stock_state[0] == "prompt":
                assert predicate(prompt_frame) is True
                return prompt_frame
            after = SimpleNamespace(page=ui.Page.BOARD, stage="3-1", a820=True)
            assert predicate(after) is True
            return after
        def click(self, point):
            events.append(("click", point))
            stock_state[0] = "crafted"

    old_inv = edge_items.inventory
    old_tools = edge_items._tools
    edge_items._tools = lambda f: {}
    edge_items.inventory = lambda f: (
        (((1800, 300), "折叠小刀"), ((1800, 380), "蓝钻"))
        if stock_state[0] == "initial" else (((1800, 300), "连击星徽"),)
    )
    try:
        edge_items.send(Op("craft", ("折叠小刀", "蓝钻", "F4")), before,
                        SimpleNamespace(page=ui.Page.BOARD, stage="3-1", a820=True), FakeIO())
    finally:
        edge_items.inventory = old_inv
        edge_items._tools = old_tools
    assert ("click", (1821, 403)) in events
    assert len([e for e in events if e[0] == "drag"]) == 2


@pytest.mark.parametrize(("recipes", "gold", "stage", "expected"), [
    ((("折叠小刀", "蓝钻", "连击星徽"),), 35, "3-1", "no_effect"),
    ((("折叠小刀", "折叠小刀", "其他"),), 35, "3-1", "unknown"),
    ((("折叠小刀", "蓝钻", "连击星徽"),), 34, "3-1", "unknown"),
    ((("折叠小刀", "蓝钻", "连击星徽"),), 35, "3-2", "unknown"),
])
def test_craft_recover_closes_no_effect_on_matching_inventory_craft_overlay(game, recipes, gold, stage, expected):
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.executor import Wait
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    _, db = game
    before = Snapshot("3-1", 35, 92, 9, (12, 84), (9, 9), (("front", 4, 1, 0),), None, None,
                      pieces=(Piece("F4", "甲", 1, 0, "F"),),
                      inventory=("折叠小刀", "蓝钻"),
                      recipes=(("折叠小刀", "蓝钻", "连击星徽"),), page="BOARD").facts()
    tx = db.plan("match", "3-1", 78, {"craft": ["折叠小刀", "蓝钻", "F4"]}, before)
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", after=None, reason="dispatch")
    overlay = Snapshot(stage, gold, 92, 9, (12, 84), (9, 9), None, None, None,
                       recipes=recipes, page="INVENTORY_CRAFT", allowed=())
    backend = EdgeBackend(SimpleNamespace(), lambda: overlay)
    backend.reader = lambda: overlay
    backend.observe = lambda: overlay
    rt = Runtime(backend, SimpleNamespace(), PauseController(), db, "match", wait=Wait(0, 0, 5))
    status = rt.recover(rollback_swap=True)
    assert status == expected
    assert (db.pending() is None) == (expected == "no_effect")


@pytest.mark.parametrize("op_code", ["craft", "eq"])
@pytest.mark.parametrize(("mutation", "expected"), [
    ("drop_unrelated", "no_effect"),
    ("bag_missing", "unknown"),
    ("target_gear_changed", "unknown"),
    ("target_gear_none", "unknown"),
    ("target_missing", "unknown"),
    ("gold_changed", "unknown"),
    ("stage_changed", "unknown"),
])
def test_craft_and_eq_recover_auto_close_no_effect_on_unchanged_board(game, op_code, mutation, expected):
    import json
    from dataclasses import replace
    from tasks.weekly.currency_advisor import UnstableFrame
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.executor import Wait
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot
    from tasks.weekly.currency_advisor.telemetry import Stats

    _, db = game
    f4 = Piece("F4", "丹恒·饮月", 1, 1, "F", cost=5, portrait="aa" * 32)
    other = Piece("B1", "甲", 1, 0, "R", cost=1, portrait="bb" * 32)
    before_snap = Snapshot("3-1", 35, 92, 9, (12, 84), (9, 9), (("front", 4, 1, 1),), None, None,
                           pieces=(f4, other),
                           inventory=("折叠小刀", "蓝钻", "冶金炉"),
                           tools=(("冶金炉", 3),),
                           recipes=(("折叠小刀", "蓝钻", "连击星徽"),),
                           bag_space=10, page="BOARD")
    action = {"craft": ["折叠小刀", "蓝钻", "F4"]} if op_code == "craft" else {"eq": ["折叠小刀", "F4"]}
    tx = db.plan("match", "3-1", 78, action, before_snap.facts())
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", after=None, reason="dispatch")

    if mutation == "drop_unrelated":
        after_snap = replace(before_snap, pieces=(f4,))
    elif mutation == "bag_missing":
        after_snap = replace(before_snap, inventory=("蓝钻", "冶金炉"))
    elif mutation == "target_gear_changed":
        after_snap = replace(before_snap, pieces=(replace(f4, gear=2), other))
    elif mutation == "target_gear_none":
        after_snap = replace(before_snap, pieces=(replace(f4, gear=None), other))
    elif mutation == "target_missing":
        after_snap = replace(before_snap, pieces=(other,))
    elif mutation == "gold_changed":
        after_snap = replace(before_snap, gold=34)
    else:
        after_snap = replace(before_snap, stage="3-2")

    calls = [0]
    logs = []

    def observe():
        calls[0] += 1
        if expected == "no_effect" and calls[0] == 2:
            raise UnstableFrame("偶发闪动")
        return after_snap

    backend = EdgeBackend(SimpleNamespace(), lambda: after_snap)
    backend.reader = observe
    backend.observe = observe
    rt = Runtime(backend, SimpleNamespace(), PauseController(), db, "match",
                 wait=Wait(0, 0, 6), emit=Stats(logs.append))
    status = rt.recover(rollback_swap=True)
    assert status == expected
    assert (db.pending() is None) == (expected == "no_effect")
    if expected == "no_effect":
        rec = next(e for e in map(json.loads, logs) if e["event"] == "receipt")
        assert rec["status"] == "no_effect" and rec["polls"] == 5
        assert rec["trigger"] == f"{op_code}_values_unchanged"


@pytest.mark.parametrize("case", ["refused", "stale", "single", "duplicate"])
def test_eq_condition_refused_requires_fresh_evidence_and_scoped_history(game, case):
    from dataclasses import replace
    from itertools import count
    from tasks.weekly.currency_advisor.planner import History
    from tests.test_tasks.test_advisor_runtime import Advisor

    screen, db = game
    item = "碎星斩舰刀"
    screen.items = [item]
    drags = []
    screen.drag = lambda start, end, check: drags.append((start, end))
    if case != "duplicate":
        ids = count()
        screen.image = SimpleNamespace(size=(1920, 1080), tobytes=lambda: str(next(ids)).encode())
    flags = iter([case == "stale", True, case != "single", False, False])
    screen.equipment_refused = lambda: next(flags, False)
    plan = [{"eq": [item, "F1"]}]
    advisor = Advisor(plan, plan, [])
    rt = Runtime(EdgeBackend(screen, lambda: screen), advisor, PauseController(), db, "match", wait=Wait(0, 0, 6))
    result = rt.step()
    assert result.status == "no_effect" and db.pending() is None
    records = db.history("match", screen.stage)
    assert (records[-1].reason == "eq_condition_refused") == (case == "refused")
    if case == "refused":
        history = History.read(records)
        target = next(p for p in result.state.pieces if p.slot == "F1")
        assert history.equip_refused(screen.stage, item, target)
        assert not history.equip_refused(screen.stage, item, replace(target, name="乙"))
        assert not history.equip_refused(screen.stage, item, replace(target, gear=1))
        assert not history.equip_refused("1-3", item, target)
        assert rt.step().status == "skipped"
        assert "不符合穿戴条件" in advisor.requests[1]["prompt"]
    assert len(drags) == 1


def test_eq_live_dropped_drag_auto_closes_no_effect_without_replay(game):
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.controller import Runtime
    from tasks.weekly.currency_advisor.executor import Wait
    from tasks.weekly.currency_advisor.provider import LocalAdvisor

    screen, db = game
    screen.items = ["折叠小刀"]
    drags = []
    orig_drag = screen.drag

    def drop_drag(start, end, check):
        drags.append((start, end))

    screen.drag = drop_drag
    rt = Runtime(EdgeBackend(screen, lambda: screen),
                 LocalAdvisor(lambda q: {"t": q.turn, "ms": 0, "rg": 0, "ops": [{"eq": ["折叠小刀", "F1"]}]}),
                 PauseController(), db, "match", wait=Wait(0, 0, 6))
    result = rt.step()
    screen.drag = orig_drag
    assert result.status == "no_effect"
    assert db.pending() is None
    assert len(drags) == 1


@pytest.mark.parametrize("dst", ["R3", "F4"])
@pytest.mark.parametrize("fault", [None, "other_unit", "src_still_occupied", "bench_changed",
                                   "gold_changed", "blocked", "empty_roster", "wrong_role"])
def test_svarog_move_receipt_verifies_only_clara_bench_to_field(dst, fault):
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot
    from tasks.weekly.currency_wars_strategy import Slot

    roles = "F" if fault == "wrong_role" and dst == "R3" else "R" if fault == "wrong_role" and dst == "F4" else "FR"
    clara = Piece("B5", "克拉拉" if fault != "other_unit" else "万敌", 1, 0, roles, cost=5, portrait="ab" * 32)
    other = Piece("B4", "绯英", 1, 0, "FR", cost=2, portrait="cd" * 32)
    before = Snapshot(
        "3-1", 35, 92, 9, (12, 84), (8, 9),
        (("bench", 4, 1, 0), ("bench", 5, 1, 0)), None, None,
        pieces=(clara, other),
        empty=(dst, "B6"),
        page="BOARD",
    ).facts()
    base_choice = Snapshot("3-1", 35, 92, None, None, None, None, None, None,
                           page="SVAROG_MODIFICATION", choices=("反击模组", "导弹模组", "响指模组"),
                           choice_kind="机心巧匠改装", allowed=("pick",))
    roster = eb.Roster()
    if fault != "empty_roster":
        roster.restore(before)
    bench = [
        Slot("bench", 3, (815, 912), True),
        Slot("bench", 4, (940, 912), fault == "src_still_occupied", blocked=fault == "blocked"),
        Slot("bench", 5, (1065, 912), False),
    ]
    frame = SimpleNamespace(
        stage="3-1", shop_open=False,
        gold=34 if fault == "gold_changed" else 35,
        level=9, experience=(12, 84),
        locked_bench_slots=(),
        bench_slots=lambda: bench,
        card_stars=lambda s, **kw: 2 if fault == "bench_changed" and s.index == 3 else 1,
        card_equipment=lambda s: 0,
    )
    after = roster.svarog_view(frame, base_choice)
    if fault == "empty_roster":
        assert after == base_choice
        return
    outcome = eb.receipt(Op("mv", ("B5", dst)), before, after)
    assert outcome == ("verified" if fault is None else "unknown")


def test_identify_ignores_cross_slot_collision_with_different_cost(monkeypatch):
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    f3_unit = Piece("F3", "海瑟音", 2, 1, "FR", equipment=("轮滑鞋",), cost=2, portrait="aa" * 32)
    r5_unit = Piece("R5", "丹恒·腾荒", 2, 1, "R", equipment=("未知成品",), cost=5, portrait="bb" * 32)
    roster = eb.Roster()
    roster.stage = "3-6"
    roster.overflow = False
    roster.entries = {"F3": (f3_unit, object()), "R5": (r5_unit, object())}

    # 模拟 F3 和 R5 的肖像都被 _matches 命中，但 B6 卡面费用为 2，应过滤掉 5 费的 R5。
    monkeypatch.setattr(eb, "_matches", lambda frame, slot, unit, mark: True)
    slot = ui.Slot("bench", 5, (1065, 912), True)
    frame = SimpleNamespace(
        stage="3-6",
        page=ui.Page.BOARD,
        card_stars=lambda s, **kw: 2,
        card_cost=lambda s: 2,
        card_equipment=lambda s: 1,
    )
    got = roster.identify(frame, slot)
    assert got is not None and got.name == "海瑟音" and got.slot == "B6" and got.cost == 2


def test_matches_bench_as_front_recovers_front_to_bench_move_from_signature():
    import cv2
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    rng = np.random.default_rng(7)
    bench_area = rng.integers(0, 255, (96, 92, 3), dtype=np.uint8)
    # 放大高对比度纹理，保证 signature 的灰度标准差 >= 12。
    bench_area = cv2.resize(rng.integers(0, 256, (12, 12, 3), dtype=np.uint8), (92, 96),
                            interpolation=cv2.INTER_LINEAR)
    source_x = ui.FRONT_X[2]
    aligned = eb._bench_as_front(bench_area, source_x)
    front_sig = eb.signature(aligned[25:86, 16:76])
    assert front_sig

    unit = Piece("F3", "海瑟音", 2, 1, "FR", cost=2, portrait=front_sig)
    wrong = Piece("F3", "海瑟音", 2, 1, "FR", cost=2, portrait="00" * 32)
    slot = ui.Slot("bench", 5, (1065, 912), True)
    frame = SimpleNamespace(
        page=ui.Page.BOARD,
        slot_mark=lambda point: bench_area[25:86, 16:76],
        crop=lambda box: bench_area,
    )
    assert eb._matches(frame, slot, unit, None) is True
    assert eb._matches(frame, slot, wrong, None) is False


@pytest.mark.parametrize("case", ["dropped", "twice", "late", "frozen", "different", "bench", "transaction"])
def test_scan_detail_recovers_only_unchanged_live_field(game, case):
    from copy import copy
    from tasks.weekly.currency_advisor import edge_board
    from tasks.weekly.currency_advisor.adapter import Interaction

    screen, _ = game
    slot = screen.slots()[1 if case == "bench" else 0]
    clicks = []
    polls = 0

    def capture():
        nonlocal polls
        fresh = copy(screen)
        if clicks:
            polls += 1
        if (case == "late" and polls >= 4) or (case == "dropped" and len(clicks) == 2):
            fresh.page = ui.Page.DETAIL
        if case == "different" and polls == 3:
            fresh.gold += 1
        if case != "frozen":
            fresh.image = SimpleNamespace(size=(1920, 1080), tobytes=lambda: str(polls).encode())
        return fresh

    screen.click = lambda point, check: clicks.append(point)
    io = Interaction(screen, capture, None, lambda: None)
    if case in ("dropped", "late"):
        assert edge_board._detail(io, screen, slot, scanning=True).page == ui.Page.DETAIL
    else:
        with pytest.raises(AdvisorError, match="未确认打开"):
            edge_board._detail(io, screen, slot, scanning=case != "transaction")
    assert clicks == [slot.point] * (2 if case in ("dropped", "twice") else 1)


def test_scan_detail_retries_when_equipment_count_flickers_none(game):
    from copy import copy
    from tasks.weekly.currency_advisor import edge_board
    from tasks.weekly.currency_advisor.adapter import Interaction

    screen, _ = game
    slot = screen.slots()[0]
    clicks = []
    polls = 0

    def capture():
        nonlocal polls
        fresh = copy(screen)
        if clicks:
            polls += 1
        if polls == 2:
            fresh.card_equipment = lambda s: None
        if len(clicks) >= 2 and polls >= 5:
            fresh.page = ui.Page.DETAIL
        fresh.image = SimpleNamespace(size=(1920, 1080), tobytes=lambda p=polls: str(p).encode())
        return fresh

    screen.click = lambda point, check: clicks.append(point)
    io = Interaction(screen, capture, None, lambda: None)
    opened = edge_board._detail(io, screen, slot, scanning=True)
    assert opened.page == ui.Page.DETAIL and clicks == [slot.point, slot.point]


def test_detail_close_tolerates_name_ocr_variation_between_frames(game):
    from copy import copy
    from tasks.weekly.currency_advisor import detail
    from tasks.weekly.currency_advisor.adapter import Interaction

    screen, _ = game
    screen.page, screen.selected = ui.Page.DETAIL, "B1"
    reads = 0

    def capture():
        nonlocal reads
        reads += 1
        fresh = copy(screen)
        if reads > 1 and screen.page == ui.Page.DETAIL:
            fresh.employee_name = lambda **kw: "乙(变体)"
        return fresh

    def click(point, check):
        screen.events.append(point)
        screen.page = ui.Page.BOARD

    screen.click = click
    io = Interaction(screen, capture, None, lambda: None)
    closed = detail.close(io, screen.stage, screen, slot="B1")
    assert closed.page == ui.Page.BOARD and screen.events == [detail.DISMISS[0]]


def test_detail_open_raises_view_changed_when_bench_box_opens_choice():
    from tasks.weekly.currency_advisor import ViewChanged, edge_board as eb

    slot = ui.Slot("bench", 7, (1315, 912), True)
    board = SimpleNamespace(
        page=ui.Page.BOARD, stage="3-7", gold=53, capacity=(10, 10),
        shop_open=False, preparation_banner=False,
        slots=lambda: [slot],
        field_count_matches=lambda slots: True,
        locked_bench_slots=(),
        slot_mark=lambda point: np.zeros((61, 60, 3), dtype=np.uint8),
        slot_portrait_matches=lambda point, mark: True,
    )
    choice = SimpleNamespace(page=ui.Page.CHOICE, stage="3-7")
    events = []

    class FakeIO:
        def frame(self):
            return board

        def emit(self, event, **data):
            events.append((event, data))

        def inspect(self, point):
            events.append(("inspect", point))

        def wait(self, predicate, *, message, op, slot):
            assert predicate(choice) is True
            return choice

    with pytest.raises(ViewChanged, match="选项页"):
        eb._detail(FakeIO(), board, slot)


def test_matches_uses_front_as_bench_with_live_mark_on_tilted_front_slot():
    import cv2
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    rng = np.random.default_rng(13)
    mark = cv2.resize(rng.integers(0, 256, (16, 16, 3), dtype=np.uint8), (60, 61),
                      interpolation=cv2.INTER_LINEAR)
    other_mark = cv2.resize(rng.integers(0, 256, (16, 16, 3), dtype=np.uint8), (60, 61),
                            interpolation=cv2.INTER_LINEAR)
    # 模拟备席头像按最左前台格 F1 (x=745) 的透视矩阵前向投影。
    canvas = np.zeros((96, 92, 3), dtype=np.uint8)
    canvas[25:86, 16:76] = mark
    x = 745
    tilt = (x - 960) / 3000
    transform = np.float32([[1.07, tilt, 46.25 - 46 * 1.07 - 52 * tilt], [0, 0.98, 54.5 - 56 * 0.98]])
    front_area = cv2.warpAffine(canvas, transform, (92, 96))

    slot = ui.Slot("front", 0, (x, ui.FRONT_Y), True)
    unit = Piece("B2", "景元", 1, 0, "FR", cost=1, portrait="aa" * 32)
    other = Piece("B3", "黑天鹅", 1, 0, "R", cost=1, portrait="bb" * 32)
    frame = SimpleNamespace(
        page=ui.Page.BOARD,
        slot_portrait_matches=lambda point, prev: False,
        crop=lambda box: front_area,
    )
    assert eb._matches(frame, slot, unit, mark) is True
    assert eb._matches(frame, slot, other, other_mark) is False


def test_identify_resolves_unique_equipped_front_copy_among_same_name_bench_copies(monkeypatch):
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    f2 = Piece("F2", "托帕&账账", 1, 1, "FR", equipment=("折叠小刀",), cost=1, portrait="aa" * 32)
    b4 = Piece("B4", "托帕&账账", 3, 0, "FR", equipment=("折叠小刀",), cost=1, portrait="bb" * 32)
    b5 = Piece("B5", "托帕&账账", 1, 0, "FR", cost=1, portrait="cc" * 32)
    roster = eb.Roster()
    roster.stage = "1-6"
    roster.overflow = False
    roster.entries = {"F2": (f2, object()), "B4": (b4, object()), "B5": (b5, object())}

    s_f2 = ui.Slot("front", 1, (935, ui.FRONT_Y), False)
    s_b1 = ui.Slot("bench", 0, (440, 912), True)  # 未开启武装箱 (stars=None)
    s_b4 = ui.Slot("bench", 3, (815, 912), True)
    s_b5 = ui.Slot("bench", 4, (940, 912), True)
    s_b6 = ui.Slot("bench", 5, (1065, 912), True)  # 未开启武装箱 (stars=None)
    s_b9 = ui.Slot("bench", 8, (1440, 912), True)

    monkeypatch.setattr(eb, "_matches", lambda frame, slot, unit, mark: True)

    def make_frame(f2_occ=False, b5_occ=True):
        slots = [
            ui.Slot("front", 1, s_f2.point, f2_occ),
            s_b1, s_b4,
            ui.Slot("bench", 4, s_b5.point, b5_occ),
            s_b6, s_b9,
        ]
        stars_map = {s_b4.point: 3, s_b5.point: 1, s_b9.point: 1}
        gear_map = {s_b4.point: 0, s_b5.point: 0, s_b9.point: 1}
        return SimpleNamespace(
            stage="1-6",
            page=ui.Page.BOARD,
            shop_open=False,
            preparation_banner=False,
            slots=lambda: slots,
            field_count_matches=lambda s: True,
            locked_bench_slots=(),
            card_stars=lambda s, **kw: stars_map.get(s.point),
            card_cost=lambda s: 1,
            card_role=lambda s: (True, True),
            card_equipment=lambda s: gear_map.get(s.point, 0),
        )

    got = roster.identify(make_frame(), s_b9)
    assert got is not None and got.slot == "B9" and got.name == "托帕&账账"
    assert got.stars == 1 and got.gear == 1 and got.equipment == ("折叠小刀",)
    # 原位 F2 仍被占用或其余同名卡 B5 消失时必须拒认。
    assert roster.identify(make_frame(f2_occ=True), s_b9) is None
    assert roster.identify(make_frame(b5_occ=False), s_b9) is None


def test_moved_copy_handles_front_to_bench_with_unopened_bench_boxes(monkeypatch):
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    f3 = Piece("F3", "花火", 1, 0, "F", cost=2, portrait="aa" * 32)
    b2 = Piece("B2", "花火", 1, 0, "F", cost=2, portrait="bb" * 32)
    roster = eb.Roster()
    roster.stage = "1-6"
    roster.overflow = False
    roster.entries = {"F3": (f3, object()), "B2": (b2, object())}

    s_f3 = ui.Slot("front", 2, (1125, ui.FRONT_Y), False)
    s_b1 = ui.Slot("bench", 0, (440, 912), True)  # 未开启武装箱 (stars=None)
    s_b2 = ui.Slot("bench", 1, (565, 912), True)
    s_b9 = ui.Slot("bench", 8, (1440, 912), True)
    monkeypatch.setattr(eb, "_matches", lambda frame, slot, unit, mark: True)
    frame = SimpleNamespace(
        stage="1-6",
        page=ui.Page.BOARD,
        shop_open=False,
        preparation_banner=False,
        slots=lambda: [s_f3, s_b1, s_b2, s_b9],
        field_count_matches=lambda s: True,
        locked_bench_slots=(),
        card_stars=lambda s, **kw: None if s.point == s_b1.point else 1,
        card_cost=lambda s: 2,
        card_role=lambda s: (True, False),
        card_equipment=lambda s: 0,
    )
    got = roster.identify(frame, s_b9)
    assert got is not None and got.slot == "B9" and got.name == "花火" and got.gear == 0


def test_matches_bench_as_front_handles_far_left_and_far_right_bench_x():
    import cv2
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    rng = np.random.default_rng(29)
    bench_area = cv2.resize(rng.integers(0, 256, (14, 14, 3), dtype=np.uint8), (92, 96),
                            interpolation=cv2.INTER_LINEAR)
    source_x = ui.FRONT_X[1]
    wrong = Piece("F2", "托帕&账账", 1, 1, "FR", cost=1, portrait="00" * 32)
    frame = SimpleNamespace(
        page=ui.Page.BOARD,
        slot_mark=lambda point: bench_area[25:86, 16:76],
        crop=lambda box: bench_area,
    )
    for index, bench_x in ((0, 440), (8, 1440)):
        aligned = eb._bench_as_front(bench_area, source_x, bench_x)
        front_sig = eb.signature(aligned[25:86, 16:76])
        assert front_sig
        unit = Piece("F2", "托帕&账账", 1, 1, "FR", cost=1, portrait=front_sig)
        slot = ui.Slot("bench", index, (bench_x, 912), True)
        assert eb._matches(frame, slot, unit, None) is True
        assert eb._matches(frame, slot, wrong, None) is False


def test_verified_sale_evicts_roster_entry_so_subsequent_move_ignores_sold_copy(monkeypatch):
    from tasks.weekly.currency_advisor import AdvisorError, edge_board as eb
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.executor import Executor, Wait
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    f2 = Piece("F2", "托帕&账账", 1, 1, "FR", equipment=("折叠小刀",), cost=1, portrait="aa" * 32)
    b4 = Piece("B4", "托帕&账账", 3, 0, "FR", cost=1, portrait="bb" * 32)
    b5 = Piece("B5", "托帕&账账", 1, 0, "FR", sale=1, cost=1, portrait="cc" * 32)

    backend = EdgeBackend(device=None, capture_frame=lambda: None)
    backend.roster.entries = {"F2": (f2, object()), "B4": (b4, object()), "B5": (b5, object())}
    backend.commit_verified(Op("mv", ("F2", "B1")))
    assert set(backend.roster.entries) == {"F2", "B4", "B5"}
    backend.commit_verified(Op("s", 5))
    assert set(backend.roster.entries) == {"F2", "B4"}

    before = Snapshot(
        stage="1-6", gold=23, hp=88, level=5, exp=(0, 20), capacity=(5, 5),
        occupied=(), shop=None, refresh_cost=None, pieces=(f2, b4, b5), empty=("B1",),
        page="BOARD", allowed=("s", "mv"),
    )
    after_verified = Snapshot(
        stage="1-6", gold=24, hp=88, level=5, exp=(0, 20), capacity=(5, 5),
        occupied=(), shop=None, refresh_cost=None, pieces=(f2, b4), empty=("B1", "B5"),
        page="BOARD", allowed=("s", "mv"),
    )

    def make_executor(outcome, after_state):
        committed = []
        transitions = []

        class FakeGame:
            def read(self):
                return before

            def dispatch(self, op, state, check):
                return None

            def verify(self, op, obs_before, obs_after):
                return outcome

            def commit_verified(self, op):
                committed.append(op)

        class FakeJournal:
            def plan(self, match, stage, turn, action, facts):
                return 1

            def transition(self, tx, status, after=None, reason=""):
                transitions.append(status)

            def history(self, match, stage):
                return ()

        monkeypatch.setattr("tasks.weekly.currency_advisor.executor._observe",
                            lambda *args, **kwargs: (outcome, after_state))
        return Executor(FakeGame(), FakeJournal(), "m", check=lambda: None, wait=Wait(grace=0, interval=0, polls=1)), committed, transitions

    ex_ok, committed_ok, _ = make_executor("verified", after_verified)
    ex_ok._step(Op("s", 5), before, 1, 10, 0)
    assert committed_ok == [Op("s", 5)]

    ex_noop, committed_noop, _ = make_executor("no_effect", before)
    ex_noop._step(Op("s", 5), before, 1, 10, 0)
    assert committed_noop == []

    ex_unk, committed_unk, _ = make_executor("unknown", before)
    with pytest.raises(AdvisorError):
        ex_unk._step(Op("s", 5), before, 1, 10, 0)
    assert committed_unk == []

    roster = eb.Roster()
    roster.stage = "1-6"
    roster.overflow = False
    roster.entries = {"F2": (f2, object()), "B4": (b4, object()), "B5": (b5, object())}
    s_f2 = ui.Slot("front", 1, (935, ui.FRONT_Y), False)
    s_b1 = ui.Slot("bench", 0, (440, 912), True)
    s_b4 = ui.Slot("bench", 3, (815, 912), True)
    s_b5 = ui.Slot("bench", 4, (940, 912), False)
    monkeypatch.setattr(eb, "_matches", lambda frame, slot, unit, mark: True)
    frame = SimpleNamespace(
        stage="1-6",
        page=ui.Page.BOARD,
        shop_open=False,
        preparation_banner=False,
        slots=lambda: [s_f2, s_b1, s_b4, s_b5],
        field_count_matches=lambda s: True,
        locked_bench_slots=(),
        card_stars=lambda s, **kw: {s_b1.point: 1, s_b4.point: 3}.get(s.point),
        card_cost=lambda s: 1,
        card_role=lambda s: (True, True),
        card_equipment=lambda s: 1 if s.point == s_b1.point else 0,
    )
    assert roster.identify(frame, s_b1) is None
    roster.evict("B5")
    got = roster.identify(frame, s_b1)
    assert got is not None and got.slot == "B1" and got.name == "托帕&账账"
    assert got.stars == 1 and got.gear == 1 and got.equipment == ("折叠小刀",)


def test_hack_move_receipt_and_front_swap_recovery(tmp_path):
    from dataclasses import replace
    from tasks.weekly.currency_advisor import edge_board
    from tasks.weekly.currency_advisor.executor import Wait, recover
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Snapshot

    op = Op("mv", ("B8", "F2"))
    before = {
        "page": "BOARD",
        "stage": "1-6",
        "gold": 24,
        "level": 5,
        "exp": [6, 20],
        "capacity": [4, 5],
        "empty": ["F2", "B3", "B5", "B6", "B9"],
        "occupied": [["bench", 1, 1, 1], ["bench", 2, 1, 0], ["bench", 4, 3, 0],
                     ["bench", 7, None, 0], ["bench", 8, 1, 0]],
        "pieces": [{"slot": "B8", "name": "银狼LV.999", "stars": 1, "gear": 0, "roles": "F"}],
    }
    after = Snapshot(
        "1-6", 24, None, 5, (6, 20), None,
        (("bench", 1, 1, 1), ("bench", 2, 1, 0), ("bench", 4, 3, 0), ("bench", 7, None, 0)),
        None, None, page="HACK", empty=("B3", "B5", "B6", "B8", "B9"),
        choices=("破解芯片LV.1 / 弱化节点", "炫酷墨镜LV.1 / 额外强化"),
        choice_kind="骇入效果", allowed=("pick",),
    )
    assert edge_board.receipt(op, before, after) == "verified"

    before_lv10 = {**before, "level": 10, "exp": None}
    after_lv10 = replace(after, level=10, exp=None)
    assert edge_board.receipt(op, before_lv10, after_lv10) == "verified"

    wrong_unit = {**before, "pieces": [{"slot": "B8", "name": "克拉拉", "stars": 1, "gear": 0, "roles": "F"}]}
    assert edge_board.receipt(op, wrong_unit, after) == "unknown"
    assert edge_board.hack_move_issue(op, wrong_unit, after)[0] == "hack_unit"

    unchanged_bench = replace(
        after,
        occupied=(*after.occupied, ("bench", 8, 1, 0)),
        empty=("B3", "B5", "B6", "B9"),
    )
    assert edge_board.receipt(op, before, unchanged_bench) == "unknown"
    assert edge_board.hack_move_issue(op, before, unchanged_bench)[0] == "hack_bench"

    gold_changed = replace(after, gold=22)
    assert edge_board.receipt(op, before, gold_changed) == "unknown"
    assert edge_board.hack_move_issue(op, before, gold_changed)[0] == "hack_resources"

    back_target = Op("mv", ("B8", "R3"))
    assert edge_board.receipt(back_target, {**before, "empty": [*before["empty"], "R3"]}, after) == "unknown"
    assert edge_board.hack_move_issue(back_target, {**before, "empty": [*before["empty"], "R3"]}, after)[0] == "hack_context"

    swap_before = {**before, "page": "BOARD"}
    with Ledger(tmp_path / "db", "main") as db:
        db.begin_swap({"match": "m", "stage": "1-6", "turn": 143, "before": swap_before,
                       "incoming": "B8", "outgoing": "F2", "spare": "B1"})
        tx1 = db.plan("m", "1-6", 143, {"mv": ["F2", "B1"]}, swap_before)
        db.transition(tx1, "attempted")
        db.transition(tx1, "verified", after=before)
        tx2 = db.plan("m", "1-6", 143, {"mv": ["B8", "F2"]}, before)
        db.transition(tx2, "attempted")
        db.transition(tx2, "unknown", after=after.facts())

        class FakeBackend:
            def read(self):
                return after

            def verify(self, op_, obs_before, obs_after):
                return edge_board.receipt(op_, obs_before, obs_after)

        assert recover(FakeBackend(), db, "m", check=lambda: None, wait=Wait(0, 0, 4)) == "verified"
        assert db.pending() is None
        assert db.interrupted_swap() is None


def test_identify_resolves_unique_moved_duplicate_into_slot_vacated_by_other_unit(monkeypatch):
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece

    f1_old = Piece("F1", "景元", 1, 1, "FR", equipment=("幸运星",), cost=1, portrait="aa" * 32)
    b1 = Piece("B1", "托帕&账账", 1, 1, "FR", equipment=("折叠小刀",), cost=1, portrait="bb" * 32)
    b4 = Piece("B4", "托帕&账账", 3, 0, "FR", cost=1, portrait="cc" * 32)
    roster = eb.Roster()
    roster.stage = "1-6"
    roster.overflow = False
    roster.entries = {"F1": (f1_old, object()), "B1": (b1, object()), "B4": (b4, object())}

    s_f1 = ui.Slot("front", 0, (745, ui.FRONT_Y), True)
    s_b1 = ui.Slot("bench", 0, (440, 912), True)
    s_b4 = ui.Slot("bench", 3, (815, 912), False)
    monkeypatch.setattr(
        eb, "_matches",
        lambda frame, slot, unit, mark: (slot.point == s_f1.point and unit.name == "托帕&账账")
        or (slot.point == s_b1.point and unit.slot == "B1"),
    )

    def make_frame(*, b4_occ=False, b1_occ=True):
        slots = [s_f1, ui.Slot("bench", 0, s_b1.point, b1_occ), ui.Slot("bench", 3, s_b4.point, b4_occ)]
        stars = {s_f1.point: 3, s_b1.point: 1, s_b4.point: 3}
        gear = {s_f1.point: 0, s_b1.point: 1, s_b4.point: 0}
        return SimpleNamespace(
            stage="1-6",
            page=ui.Page.BOARD,
            shop_open=False,
            preparation_banner=False,
            slots=lambda: slots,
            field_count_matches=lambda s: True,
            locked_bench_slots=(),
            card_stars=lambda s, **kw: stars.get(s.point),
            card_cost=lambda s: 1,
            card_role=lambda s: (True, True),
            card_equipment=lambda s: gear.get(s.point, 0),
        )

    got = roster.identify(make_frame(), s_f1)
    assert got is not None and got.slot == "F1" and got.name == "托帕&账账"
    assert got.stars == 3 and got.gear == 0
    assert roster.identify(make_frame(b4_occ=True), s_f1) is None
    assert roster.identify(make_frame(b1_occ=False), s_f1) is None


def test_halo_target_matches_larger_target_portrait_in_live_and_restored_modes():
    import cv2
    from PIL import Image
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.edge_perception import Frame as EdgeFrame
    from tasks.weekly.currency_advisor.snapshot import Piece

    rng = np.random.default_rng(317)
    mark_f1 = cv2.resize(rng.integers(0, 256, (10, 10, 3), dtype=np.uint8), (60, 61),
                         interpolation=cv2.INTER_LINEAR)
    mark_f2 = cv2.resize(rng.integers(0, 256, (10, 10, 3), dtype=np.uint8), (60, 61),
                         interpolation=cv2.INTER_LINEAR)

    canvas = np.full((1080, 1920, 3), 24, dtype=np.uint8)
    # 模拟 1080p HALO_FRONT (约 42x46) 与略大的中央 HALO_TARGET (约 50x49)。
    front_f1 = cv2.resize(mark_f1, (42, 46), interpolation=cv2.INTER_AREA)
    front_f2 = cv2.resize(mark_f2, (42, 46), interpolation=cv2.INTER_AREA)
    for (fx, fy), patch in ((ui.HALO_FRONT[0], front_f1), (ui.HALO_FRONT[1], front_f2)):
        canvas[fy - 23:fy + 23, fx - 21:fx + 21] = patch
    tx, ty = ui.HALO_TARGET
    target_f2 = cv2.resize(mark_f2, (50, 49), interpolation=cv2.INTER_AREA)
    canvas[ty - 25:ty + 24, tx - 25:tx + 25] = target_f2

    frame = EdgeFrame(Image.fromarray(canvas), ())
    assert frame.halo_portrait_scores((ui.HALO_TARGET,), mark_f2)[0] >= ui.HALO_PORTRAIT_MIN_SCORE
    assert frame.halo_portrait_scores((ui.HALO_TARGET,), mark_f1)[0] < ui.HALO_PORTRAIT_MIN_SCORE

    # 用 HALO_TARGET 逆投影生成与账本一致的前台摘要，模拟真实 1080p 缩放+倾斜关系。
    area = frame.crop((tx - 46, ty - 56, tx + 46, ty + 40))
    tilt_f2 = (ui.FRONT_X[1] - 960) / 3000
    transform = np.float32([[1.17, tilt_f2, 30 - 1.17 * 45.5 - tilt_f2 * 47.5],
                            [0, 1.25, 24 - 1.25 * 47.5]])
    sig_f2 = eb.signature(cv2.warpAffine(area, transform, (60, 61)))
    sig_f1 = eb.signature(mark_f1)
    assert sig_f1 and sig_f2

    u1 = Piece("F1", "托帕&账账", 3, 1, "FR", cost=1, portrait=sig_f1)
    u2 = Piece("F2", "银狼LV.999", 1, 0, "F", cost=3, portrait=sig_f2)

    roster_live = eb.Roster()
    roster_live.entries = {"F1": (u1, mark_f1), "F2": (u2, mark_f2)}
    assert roster_live.halo_target(frame) == "F2"

    roster_restored = eb.Roster()
    roster_restored.entries = {"F1": (u1, None), "F2": (u2, None)}
    assert roster_restored.halo_target(frame) == "F2"

    bad_u2 = Piece("F2", "银狼LV.999", 1, 0, "F", cost=3, portrait="00" * 32)
    roster_restored.entries = {"F1": (u1, None), "F2": (bad_u2, None)}
    assert roster_restored.halo_target(frame) == ""


def test_recover_marks_empty_halo_target_no_effect_after_hero_pick_reconnect(tmp_path):
    from tasks.weekly.currency_advisor import edge_choices
    from tasks.weekly.currency_advisor.executor import Wait, _observe, recover
    from tasks.weekly.currency_advisor.ledger import Ledger
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Snapshot

    def make_empty_halo(gold=40):
        return SimpleNamespace(
            page=ui.Page.HALO,
            stage="1-9",
            halo_gold=gold,
            squad_health=80,
            halo_target_present=lambda: False,
            has=lambda text, area=None: text == "尚未选择主角角色和光环",
            find=lambda text, area=None: (
                ui.Label("返回备战界面", (1772, 66)) if text == "返回备战界面"
                else ui.Label("确认", (968, 954)) if text == "确认"
                else None
            ),
            halo_title_label=lambda i: ui.Label(("全阶共鸣", "与死神赛跑")[i], ui.HALO_OPTION_POINTS[i]),
            enabled_button=lambda label: None,
            halo_skip=lambda: None,
        )

    snap = edge_choices.read_choice(make_empty_halo(40))
    assert snap.page == "HALO" and snap.allowed == () and snap.choices == ()
    assert snap.choice_counts == (("halo_target_empty", 1),) and snap.gold == 40

    before = {
        "page": "BOARD",
        "stage": "1-9",
        "choice_kind": "主角人选",
        "choices": ["F1 托帕&账账", "F2 银狼LV.999"],
        "gold": 40,
        "pieces": [{"slot": "F2", "name": "银狼LV.999", "stars": 1, "gear": 0, "roles": "F"}],
    }

    class FakeBackend:
        def __init__(self, state):
            self.state = state

        def read(self):
            return self.state

        def verify(self, op_, obs_before, obs_after):
            return edge_choices.receipt(op_, obs_before, obs_after)

    # 恢复模式下同节点同金币且明确为空目标位，连续 3 帧后核销为 no_effect。
    with Ledger(tmp_path / "ok", "main") as db:
        tx = db.plan("m", "1-9", 153, {"pick": 2}, before)
        db.transition(tx, "attempted")
        db.transition(tx, "unknown", after=None, reason="dispatch")
        assert recover(FakeBackend(snap), db, "m", check=lambda: None, wait=Wait(0, 0, 5)) == "no_effect"
        assert db.pending() is None

    # 金币不一致或缺少 halo_target_empty 标记时必须保留锁。
    for bad_snap in (
        edge_choices.read_choice(make_empty_halo(38)),
        Snapshot("1-9", 40, 80, None, None, None, None, None, None,
                 choices=(), rerolls=(), page="HALO", allowed=(),
                 choice_kind="主角光环", choice_counts=()),
    ):
        with Ledger(tmp_path / f"bad_{id(bad_snap)}", "main") as db:
            tx = db.plan("m", "1-9", 153, {"pick": 2}, before)
            db.transition(tx, "attempted")
            db.transition(tx, "unknown", after=None, reason="dispatch")
            assert recover(FakeBackend(bad_snap), db, "m", check=lambda: None, wait=Wait(0, 0, 5)) == "unknown"
            assert db.pending() is not None

    # 实机派发观察（recovery_stage=None）不自动将空目标位判为 no_effect。
    status, _ = _observe(FakeBackend(snap), Op("pick", 2), before, lambda: None, Wait(0, 0, 4), recovery_stage=None)
    assert status == "unknown"


def test_live_item_receipt_uses_detail_panel_fallback_once_and_never_in_recover():
    from dataclasses import replace
    from tasks.weekly.currency_advisor import edge_items
    from tasks.weekly.currency_advisor.executor import Wait, _observe
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    prior_piece = Piece("F1", "托帕&账账", 3, 2, "FR", equipment=("反重力皮靴", "战场进化手册"), cost=1, portrait="aa" * 32)
    before = Snapshot(
        stage="1-9", gold=46, hp=86, level=6, exp=(10, 40), capacity=(6, 6),
        occupied=(), shop=None, refresh_cost=None, pieces=(prior_piece,),
        empty=("B8",), inventory=("光能电池", "幸运星"),
        recipes=(("光能电池", "幸运星", "冷笑话引擎"),),
        page="BOARD", allowed=("craft",),
    ).facts()
    consumed_blind = Snapshot(
        stage="1-9", gold=46, hp=86, level=6, exp=(10, 40), capacity=(6, 6),
        occupied=(), shop=None, refresh_cost=None,
        pieces=(replace(prior_piece, gear=None, equipment=()),),
        empty=("B8",), inventory=(), recipes=(), page="BOARD", allowed=(),
    )
    inspected_ok = replace(
        consumed_blind,
        pieces=(replace(prior_piece, gear=3, equipment=("反重力皮靴", "战场进化手册", "冷笑话引擎")),),
    )

    class FallbackBackend:
        def __init__(self):
            self.calls = 0

        def read(self):
            return consumed_blind

        def verify(self, op, obs_before, obs_after):
            return edge_items.receipt(op, obs_before, obs_after)

        def inspect_item_receipt(self, op, obs_before, check):
            self.calls += 1
            return inspected_ok

    op = Op("craft", ("光能电池", "幸运星", "F1"))
    live = FallbackBackend()
    status, got = _observe(live, op, before, lambda: None, Wait(0, 0, 5), recovery_stage=None)
    assert status == "verified" and live.calls == 1 and got == inspected_ok

    # 只读恢复模式绝不触发详情点击回退。
    rec = FallbackBackend()
    status_rec, _ = _observe(rec, op, before, lambda: None, Wait(0, 0, 5), recovery_stage="1-9")
    assert status_rec == "unknown" and rec.calls == 0


def test_roster_note_move_preserves_entries_and_updates_move_sets():
    from tasks.weekly.currency_advisor.adapter import EdgeBackend
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece

    f1 = Piece("F1", "托帕&账账", 1, 0, "FR", cost=1, portrait="aa" * 32)
    backend = EdgeBackend(device=None, capture_frame=lambda: None)
    backend.roster.entries = {"F1": (f1, object())}
    backend.commit_verified(Op("mv", ("F1", "B2")))
    assert set(backend.roster.entries) == {"F1"}
    assert backend.roster.vacated == {"F1"} and backend.roster.placed == {"B2"}
    backend.commit_verified(Op("mv", ("B2", "F1")))
    assert backend.roster.vacated == set() and backend.roster.placed == set()


def test_generic_bench_overlay_move_receipt_accepts_dance_and_rejects_tampered():
    from dataclasses import replace
    from tasks.weekly.currency_advisor import edge_board
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    before = {
        "page": "BOARD",
        "stage": "2-3",
        "gold": 25,
        "level": 6,
        "exp": [12, 40],
        "capacity": [5, 6],
        "occupied": [["bench", 3, 1, 0], ["bench", 4, 2, 0]],
        "empty": ["F2", "B1", "B2", "B5"],
        "pieces": [{"slot": "B3", "name": "黑塔", "stars": 1, "gear": 0, "roles": "FR"}],
    }
    after = Snapshot(
        "2-3", 25, 80, 6, (12, 40), None, (("bench", 4, 2, 0),), None, None,
        empty=("B1", "B2", "B3", "B5"), page="DANCE",
        choices=("选项A", "选项B"), choice_kind="共舞", allowed=("pick",),
    )
    op = Op("mv", ("B3", "F2"))
    assert edge_board.receipt(op, before, after) == "verified"

    bad_bench = replace(after, occupied=(("bench", 3, 1, 0), ("bench", 4, 2, 0)), empty=("B1", "B2", "B5"))
    assert edge_board.receipt(op, before, bad_bench) == "unknown"
    assert edge_board.bench_overlay_move_issue(op, before, bad_bench)[0] == "overlay_bench"

    bad_gold = replace(after, gold=24)
    assert edge_board.bench_overlay_move_issue(op, before, bad_gold)[0] == "overlay_resources"


def test_lease_timeout_reason_and_graceful_mid_plan_replan(tmp_path):
    from dataclasses import replace
    from time import monotonic
    from tasks.weekly.currency_advisor import LeaseTimeout
    from tasks.weekly.currency_advisor.executor import Executor, Wait
    from tasks.weekly.currency_advisor.protocol import Advice, Op
    from tasks.weekly.currency_advisor.session import Lease
    from tasks.weekly.currency_advisor.snapshot import Snapshot

    # Lease.check() 抛出 LeaseTimeout（AdvisorError 子类）。
    expired = Lease.acquire(PauseController(), -1)
    assert issubclass(LeaseTimeout, AdvisorError)
    with pytest.raises(LeaseTimeout):
        expired.check()

    def xp_state(gold, exp_cur):
        return Snapshot(
            stage="2-4", gold=gold, hp=81, level=7, exp=(exp_cur, 52), capacity=(7, 7),
            occupied=(), shop=None, refresh_cost=None, pieces=(), empty=("B8",),
            page="BOARD", allowed=("xp",), xp_cost=4,
        )

    plan = Advice(32, 0, (Op("xp", 8),))
    start = xp_state(43, 36)
    step1 = xp_state(39, 40)

    # 1) 首步派发前超时：记 rejected/timeout（非 precondition），并继续抛出 LeaseTimeout。
    with Ledger(tmp_path / "first_timeout", "main") as db:
        class FirstTimeoutGame:
            def read(self):
                raise LeaseTimeout("等待顾问或动作回执超时")

            def dispatch(self, op, state, check):
                raise AssertionError("should not dispatch")

            def verify(self, op, before, after):
                return "unknown"

        ex = Executor(FirstTimeoutGame(), db, "m", check=lambda: None, wait=Wait(0, 0, 2))
        with pytest.raises(LeaseTimeout):
            ex.run(plan, start, 1)
        rec = db.history("m", "2-4")[0]
        assert (rec.status, rec.reason) == ("rejected", "timeout")

    # 2) 已成功执行 1 步后剩余租约低于 step_reserve：优雅返回 replan，不再规划 rejected 交易。
    with Ledger(tmp_path / "budget_replan", "main") as db:
        events = []

        class StepGame:
            def __init__(self):
                self.dispatched = 0

            def read(self):
                return step1 if self.dispatched else start

            def dispatch(self, op, state, check):
                self.dispatched += 1

            def verify(self, op, before, after):
                return "verified" if after.gold == before["gold"] - 4 else "unknown"

        game = StepGame()
        ex = Executor(game, db, "m", check=lambda: None, wait=Wait(0, 0, 3),
                      emit=lambda ev, **kw: events.append((ev, kw)),
                      remaining=lambda: 10.0, step_reserve=35.0)
        res = ex.run(plan, start, 1)
        assert res.status == "replan" and res.spent == 4 and game.dispatched == 1
        assert len(db.history("m", "2-4")) == 1
        assert any(ev == "replan" and kw.get("trigger") == "lease_budget" for ev, kw in events)

    # 3) 已成功执行 1 步后，下一步派发前 LeaseTimeout 且无 pending：记 rejected/timeout 并优雅返回 replan。
    with Ledger(tmp_path / "mid_timeout", "main") as db:
        events = []

        class MidTimeoutGame:
            def __init__(self):
                self.reads = 0
                self.dispatched = 0

            def read(self):
                self.reads += 1
                if self.reads >= 4:
                    raise LeaseTimeout("等待顾问或动作回执超时")
                return step1 if self.dispatched else start

            def dispatch(self, op, state, check):
                self.dispatched += 1

            def verify(self, op, before, after):
                return "verified" if after.gold == before["gold"] - 4 else "unknown"

        game = MidTimeoutGame()
        ex = Executor(game, db, "m", check=lambda: None, wait=Wait(0, 0, 3),
                      emit=lambda ev, **kw: events.append((ev, kw)))
        res = ex.run(plan, start, 1)
        assert res.status == "replan" and res.spent == 4 and db.pending() is None
        recs = db.history("m", "2-4")
        assert [(r.status, r.reason) for r in recs] == [("verified", ""), ("rejected", "timeout")]
        assert any(ev == "replan" and kw.get("trigger") == "lease_timeout" for ev, kw in events)

    # 4) 派发后 LeaseTimeout 且存在 pending 锁：绝不吞掉超时，必须向上抛出。
    with Ledger(tmp_path / "pending_timeout", "main") as db:
        class PendingTimeoutGame:
            def __init__(self):
                self.dispatched = 0

            def read(self):
                return step1 if self.dispatched else start

            def dispatch(self, op, state, check):
                self.dispatched += 1
                if self.dispatched >= 2:
                    raise LeaseTimeout("等待顾问或动作回执超时")

            def verify(self, op, before, after):
                return "verified" if after.gold == before["gold"] - 4 else "unknown"

        game = PendingTimeoutGame()
        ex = Executor(game, db, "m", check=lambda: None, wait=Wait(0, 0, 3))
        with pytest.raises(LeaseTimeout):
            ex.run(plan, start, 1)
        assert db.pending() is not None


def test_shop_buy_receipt_verifies_hack_overlay_and_rejects_mismatched():
    from dataclasses import replace
    from tasks.weekly.currency_advisor.backend import economic_receipt
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Snapshot

    before = {
        "page": "SHOP",
        "stage": "2-6",
        "gold": 21,
        "level": 8,
        "exp": [15, 72],
        "shop": [
            {"column": 1, "name": "知更鸟", "cost": 2, "stars": 1},
            {"column": 2, "name": "银狼LV.999", "cost": 3, "stars": 1},
        ],
    }
    after = Snapshot(
        "2-6", 18, None, 8, (15, 72), None, (("bench", 1, 1, 1),), None, None,
        empty=("B4", "B6"), page="HACK",
        choices=("炫酷墨镜LV.2 / 提高隐藏分档位", "数据拷贝仪LV.2 / 获得更多银狼LV.999"),
        choice_kind="骇入效果", allowed=("pick",),
    )
    assert economic_receipt(Op("b", 2), before, after) == "verified"
    assert economic_receipt(Op("b", 1), before, after) == "unknown"
    assert economic_receipt(Op("b", 2), before, replace(after, gold=21)) == "unknown"
    assert economic_receipt(Op("b", 2), before, replace(after, gold=19)) == "unknown"
    assert economic_receipt(Op("b", 2), before, replace(after, level=9)) == "unknown"
    assert economic_receipt(Op("b", 2), before, replace(after, choices=())) == "unknown"


def test_hack_confirm_supports_replace_label_after_selection():
    from tasks.weekly.currency_advisor import edge_events

    btn = ui.Label("确认更换", (1492, 600))

    def make_frame(unselected):
        return SimpleNamespace(
            page=ui.Page.HACK,
            hack_unselected_prompt=lambda: unselected,
            find=lambda *names, area=None: btn if "确认更换" in names else None,
            enabled_button=lambda label: label,
        )

    assert edge_events._confirm(make_frame(True)) is None
    assert edge_events._confirm(make_frame(False)) == btn


def test_shop_buy_special_crate_verifies_item_choice_overlay():
    from dataclasses import replace
    from tasks.weekly.currency_advisor.backend import economic_receipt
    from tasks.weekly.currency_advisor.protocol import Op
    from tasks.weekly.currency_advisor.snapshot import Snapshot

    before = {
        "page": "SHOP",
        "stage": "2-7",
        "gold": 41,
        "level": 8,
        "exp": [17, 72],
        "shop": [
            {"column": 1, "name": "万敌", "cost": 2, "stars": 1},
            {"column": 5, "name": "阿哈·简易武装箱", "cost": 6, "stars": 1},
        ],
    }
    after = Snapshot(
        "2-7", 35, 54, 8, (17, 72), None, None, None, None,
        page="CHOICE", choices=("轮滑鞋", "光能电池", "和平手枪"),
        choice_kind="阿哈·简易武装箱", allowed=("pick",),
    )
    assert economic_receipt(Op("b", 5), before, after) == "verified"
    assert economic_receipt(Op("b", 1), before, after) == "unknown"
    assert economic_receipt(Op("b", 5), before, replace(after, gold=36)) == "unknown"
    assert economic_receipt(Op("b", 5), before, replace(after, choices=())) == "unknown"


@pytest.mark.parametrize("scores,expected", [((0.96, 0.72), "甲"), ((0.89, 0.88), None),
                                               ((0.82, 0.70), None), ((0.99, float("nan")), None)])
def test_r9x_portrait_tiebreak_requires_distinct_live_match(scores, expected):
    from tasks.weekly.currency_advisor.edge_board import Roster
    from tasks.weekly.currency_advisor.snapshot import Piece

    roster = Roster()
    roster.stage = "1-2"
    roster.entries = {slot: (Piece(slot, name, 1, 0), index)
                      for index, (slot, name) in enumerate((("B1", "甲"), ("B2", "乙")))}
    frame = SimpleNamespace(stage=roster.stage, page=ui.Page.BOARD, card_stars=lambda *a, **kw: 1,
                            card_equipment=lambda slot: 0, slot_portrait_matches=lambda *a: True,
                            slot_portrait_score=lambda point, mark: scores[mark])
    match = roster.identify(frame, ui.Slot("front", 0, CELLS["F1"], True))
    assert (match.name if match else None) == expected


@pytest.mark.parametrize("case", ["live", "recover", "gold_changed", "obscured"])
def test_r12_black_market_move_never_replays_or_verifies_by_dismissal(game, case):
    from tasks.weekly.currency_advisor.executor import _observe
    from tasks.weekly.currency_advisor.protocol import Op

    screen, _ = game
    screen.page = ui.Page.BLACK_MARKET
    screen.click = lambda point, check: screen.events.append(point)
    if case == "obscured":
        screen.texts = lambda area: [ui.Label("购买", (1550, 700))]
    before = dict(stage=screen.stage, page="BOARD", gold=9 if case == "gold_changed" else 10)
    backend = EdgeBackend(screen, lambda: screen)
    with pytest.raises(AdvisorError, match="保留交易锁"):
        _observe(backend, Op("mv", ("B1", "F1")), before, lambda: None, Wait(0, 0, 4),
                 recovery_stage=screen.stage if case == "recover" else None)
    assert screen.events == ([(1550, 700)] if case == "live" else [])


@pytest.mark.parametrize("case", ["ok", "max", "missing", "one_missing", "stage", "gold", "level", "exp", "bench", "source", "blocked", "blank", "page", "record"])
def test_live12_market_recovery_requires_two_matching_frames(game, case):
    from tasks.weekly.currency_advisor.executor import _observe
    from tasks.weekly.currency_advisor.protocol import Op
    from copy import copy

    screen, _ = game
    screen.stage, screen.page, screen.gold = None, ui.Page.BLACK_MARKET, 40
    screen.level, screen.experience = 9, (6, 84)
    screen.click = lambda point, check: screen.events.append(point)
    occupied = {1, 2, 4, 6, 8}
    def slots(indices, blocked=False):
        return tuple(ui.Slot("bench", i-1, (0, 0), i in indices, blocked=blocked) for i in range(1, 10))
    screen.bench_slots = lambda: slots(occupied)
    second = copy(screen)
    if case == "stage": second.stage = "3-5"
    if case == "gold": second.gold = 39
    if case == "level": second.level = 8
    if case == "exp": second.experience = (10, 84)
    if case == "bench": second.bench_slots = lambda: slots(occupied - {1})
    if case == "source": second.bench_slots = lambda: slots(occupied | {3})
    if case == "blocked": second.bench_slots = lambda: slots(occupied, True)
    if case == "blank": second.texts = lambda area: [ui.Label("出战", (1550, 700))]
    if case == "page": second.page = ui.Page.BOARD
    before = dict(stage="3-4", page="BOARD", gold=40, level=9, exp=[6,84],
                  occupied=[["bench", i, None if i == 8 else 1, 0] for i in occupied | {3}],
                  pieces=[dict(slot="B3", name="翡翠")], empty=["R4","B5","B7","B9"])
    if case in ("max", "missing", "one_missing"):
        before["level"] = screen.level = second.level = 9 if case == "missing" else 10
        before["exp"] = screen.experience = None
        if case != "one_missing":
            second.experience = None
    frames = iter([screen, screen, second] + [screen]*5)
    backend = EdgeBackend(screen, frames.__next__)
    with pytest.raises(AdvisorError, match="保留交易锁"):
        _observe(backend, Op("mv", ("B3", "R4")), before, lambda: None, Wait(0, 0, 4),
                 recovery_stage="3-5" if case == "record" else "3-4")
    assert screen.events == ([(1550, 700)] if case in ("ok", "max") else [])


@pytest.mark.parametrize("entry", ["preview", "halo_empty", "halo_other_hero", "halo_filled"])
def test_halo_resume_target_cleared_falls_back_to_normal_hero_repick(monkeypatch, entry):
    from tasks.weekly.currency_advisor import adapter as adapter_mod

    unit = {"slot": "F1", "name": "景元", "stars": 1, "portrait": "ab" * 32}
    record = SimpleNamespace(
        status="verified", action={"pick": 1}, stage="2-7",
        before={"choice_kind": "主角人选", "page": "BOARD", "stage": "2-7", "gold": 52,
                "capacity": [8, 8], "choices": ["F1 景元"], "pieces": [unit]},
        after={"page": "HALO", "halo_target": "F1", "stage": "2-7", "pieces": [unit]},
    )
    ret_btn = ui.Label("返回主角选择", (1772, 66))
    back_btn = ui.Label("返回备战界面", (1772, 66))
    confirm_btn = ui.Label("确认", (968, 954))

    def preview_frame():
        return SimpleNamespace(
            page=ui.Page.BOARD, stage="2-7", halo_preview=lambda: True, preparation_banner=False,
            gold=52, capacity=(8, 8), card_stars=lambda slot, separate_glow=True: 1,
            find=lambda text, area=None: ret_btn if text == "返回主角选择" else None,
        )

    def halo_frame(*, target_key):
        present = target_key is not None
        return SimpleNamespace(
            page=ui.Page.HALO, stage="2-7", halo_target_present=lambda: present,
            has=lambda text, area=None: text == "尚未选择主角角色和光环" and not present,
            find=lambda text, area=None: (
                back_btn if text == "返回备战界面" else confirm_btn if text == "确认" else None
            ),
            halo_title_label=lambda i: ui.Label(("意志传承", "幸运勇者")[i], ui.HALO_OPTION_POINTS[i]),
            enabled_button=lambda label: None,
            _target_key=target_key,
        )

    preview = preview_frame()
    current = {"frame": preview if entry == "preview" else halo_frame(
        target_key=None if entry == "halo_empty" else "F2" if entry == "halo_other_hero" else "F1"
    )}
    events = []

    class FakeIO:
        def __init__(self, device, observe, roster, check, *, emit=None):
            self.roster = roster

        def frame(self):
            return current["frame"]

        def inspect(self, point):
            events.append(("inspect", point))
            current["frame"] = halo_frame(target_key=None)

        def click(self, point):
            events.append(("click", point))
            if point == back_btn.point:
                current["frame"] = preview

        def wait(self, predicate, **kwargs):
            assert predicate(current["frame"])
            return current["frame"]

    scanned = []
    roster = SimpleNamespace(
        stage="2-7", entries={"F1": (SimpleNamespace(portrait="ab" * 32), object())},
        restore=lambda facts: None,
        halo_target=lambda f: getattr(f, "_target_key", ""),
        scan=lambda io, frame, front_only=False: scanned.append((frame.page, front_only)),
    )
    monkeypatch.setattr(adapter_mod, "Interaction", FakeIO)
    monkeypatch.setattr(adapter_mod.edge_board, "available", lambda f: {"F1": SimpleNamespace(occupied=True)})
    monkeypatch.setattr(adapter_mod.edge_board, "_matches", lambda *args: True)

    backend = EdgeBackend(object(), lambda: current["frame"])
    backend.roster = roster
    backend.bind_hero_history(lambda: [record])

    if entry == "halo_other_hero":
        with pytest.raises(AdvisorError, match="光环页主角未与选人回执匹配"):
            backend.prepare(lambda: None)
        assert events == [] and scanned == []
        return

    backend.prepare(lambda: None)
    if entry == "halo_filled":
        assert events == [] and scanned == []
        assert backend._verified_hero == "F1"
        return

    assert backend.returned_hero is None and backend._verified_hero is None
    assert backend.roster is roster and scanned == [(ui.Page.BOARD, True)]
    assert current["frame"].page == ui.Page.BOARD and current["frame"].halo_preview()
    expected_events = ([("inspect", ret_btn.point)] if entry == "preview" else []) + [("click", back_btn.point)]
    assert events == expected_events

def _investment_market_screen(screen, label="已选择投资策略：精密拆装·彩", close_fails=False):
    """模拟 3-2 投资策略页选择后进入黑市，关闭黑市后回到带投资结果标签的棋盘。"""
    state = {"marked": False, "close_fails": close_fails}
    screen.stage = None
    screen.gold = 72
    screen.level = 8
    screen.experience = (20, 72)
    screen.investment_groups = ((0,), (1,), (2,))
    screen.investment_card_point = lambda i: (400 + 400 * i, 490)
    screen.investment_refresh_points = ((400, 750), (1200, 750))
    screen.investment_refresh_count = lambda p: 0
    screen.investment_titles = lambda: ("精密拆装·彩", "手枪发烧友", "彩虹矿+")
    screen.uncollected_investment_columns = frozenset()
    screen.investment_confirm = lambda **kw: ui.Label("确认", (960, 940)) if state["marked"] else None
    screen.texts = lambda area: (
        (ui.Label(label, (600, 500)),)
        if screen.page == ui.Page.BOARD and area == (100, 90, 1820, 980) and label
        else ()
    )
    base_find = screen.find
    screen.find = lambda *labels, area: (
        ui.Label("已选择", (400, 200))
        if state["marked"] and "已选择" in labels and area[0] <= 400 < area[2]
        else base_find(*labels, area=area)
    )
    base_click = screen.click

    def click(point, check):
        check()
        if point == (400, 490) and screen.page == ui.Page.CHOICE:
            screen.events.append(point)
            state["marked"] = True
            return
        if point == (960, 940) and screen.page == ui.Page.CHOICE:
            screen.events.append(point)
            state["marked"] = False
            screen.page = ui.Page.BLACK_MARKET
            screen.stage = None
            return
        if point == (1550, 700) and screen.page == ui.Page.BLACK_MARKET:
            screen.events.append(point)
            if not state["close_fails"]:
                screen.page = ui.Page.BOARD
                screen.stage = "3-2"
            return
        base_click(point, check)

    screen.click = click
    return state


def test_investment_pick_live_black_market_closes_once_and_verifies(game):
    screen, db = game
    screen.page = ui.Page.CHOICE
    screen.choice = "请选择投资策略"
    _investment_market_screen(screen)
    result = run(screen, db, {"pick": 1}).step()
    assert result.status == "verified" and result.state.page == "BOARD"
    assert screen.events == [(400, 490), (960, 940), (1550, 700)]
    assert not db.pending()


@pytest.mark.parametrize("mode", ["verified", "wrong_label", "close_fails", "non_investment", "old_label"])
def test_investment_pick_black_market_recover(game, mode):
    from tasks.weekly.currency_advisor.executor import recover

    label = {"wrong_label": "已选择投资策略：手枪发烧友",
             "old_label": "已选择投资策略：精密拆装·彩"}.get(mode, "已选择投资策略：精密拆装·彩")
    screen, db = game
    screen.page = ui.Page.BLACK_MARKET
    _investment_market_screen(screen, label=label, close_fails=mode == "close_fails")
    choice_kind = "简易武装箱" if mode == "non_investment" else "请选择投资策略"
    choices = ["轮滑鞋", "和平手枪", "生命之花"] if mode == "non_investment" else ["精密拆装·彩", "手枪发烧友", "彩虹矿+"]
    before = dict(page="CHOICE", stage="choice/CHOICE/" + choice_kind, choice_kind=choice_kind,
                  choices=choices, gold=None, hp=None)
    if mode == "old_label":
        before["investment_results"] = ["已选择投资策略：精密拆装·彩"]
        # 原选择结果已存在于交易前标签中，不能把旧标签重复当本次证据。
        before["choices"] = ["精密拆装·彩", "手枪发烧友", "彩虹矿+"]
    tx = db.plan("match", before["stage"], 1062, {"pick": 1}, before)
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", reason="dispatch")

    backend = EdgeBackend(screen, lambda: screen)
    events = []
    outcome = recover(backend, db, "match", lambda: None, Wait(0, 0, 4),
                      emit=lambda name, **fields: events.append((name, fields)))

    expected_clicks = [] if mode == "non_investment" else [(1550, 700)]
    assert screen.events == expected_clicks
    if mode == "verified":
        assert outcome == "verified" and not db.pending()
        assert db.history("match", before["stage"])[-1].after["page"] == "BOARD"
    else:
        assert outcome == "unknown" and db.pending().id == tx
        assert not [fields for name, fields in events if name == "recover_poll" and fields["status"] == "unstable"]


@pytest.mark.parametrize("fault", ["ok", "gear_noise", "shop", "no_wrench", "no_dice", "old_dice", "duplicate_frame",
                                   "changed_board", "wrong_stage", "broken_chain", "other_pick", "conflict"])
def test_precision_reward_pair_resume_only(game, fault):
    from dataclasses import asdict, replace
    from unittest.mock import Mock
    from tasks.weekly.currency_advisor.checkpoints import Progress
    from tasks.weekly.currency_advisor.match import MatchFlow, View
    from tasks.weekly.currency_advisor.observation import PartialObservation
    from tasks.weekly.currency_advisor.session import Lease
    from tests.test_tasks.test_advisor_runtime import board, runtime, Advisor

    screen, db = game
    db.save_run(asdict(Progress("series", "match", "normal", "single", phase="playing",
                                stage="3-2", last_node="3-1")))
    dice, wrench = "随便骰子·特权", "精密拆装扳手"
    old = board(stage="3-1", page="BOARD", shop=None, occupied=(("front", 1, 2, 1),),
                inventory=("量产型装甲", "未知成品", "冶金炉"), tools=(("冶金炉", 4),), bag_space=10)
    baseline = replace(old, inventory=old.inventory+(dice,)) if fault == "old_dice" else old
    kind = "请选择投资策略"
    choice = dict(page="CHOICE", stage="choice/CHOICE/"+kind, choice_kind=kind,
                  choices=["精密拆装·彩", "手枪发烧友", "彩虹矿+"], investment_results=[])
    for turn, (before, action, after) in enumerate([
            (baseline.facts(), {"fight": True}, {"page":"BATTLE"}),
            (choice, {"reroll":"right"}, {} if fault == "broken_chain" else choice),
            (choice, {"pick":2 if fault == "other_pick" else 1}, None)], 1):
        tx = db.plan("match", before["stage"], turn, action, before)
        db.transition(tx, "attempted")
        db.transition(tx, "unknown" if after is None else "verified", after=after, reason="dispatch")

    current = replace(old, stage="3-2", tools=old.tools+((wrench,-1),), tool_details=((wrench,wrench),),
                      inventory=old.inventory+(dice,wrench), bag_space=9)
    current = replace(current, **{
        "gear_noise": dict(occupied=(("front", 1, 2, 2),),
                           tools=(("拆装扳手", 5), (wrench, -1), ("冶金炉", 4)),
                           inventory=("量产型装甲", "未知成品", dice, "拆装扳手", wrench, "冶金炉")),
        "shop":dict(page="SHOP"), "no_wrench":dict(tools=old.tools),
        "no_dice":dict(inventory=old.inventory+(wrench,)), "changed_board":dict(occupied=()),
        "wrong_stage":dict(stage="3-3"), "conflict":dict(investment_results=("已选择投资策略：手枪发烧友",)),
    }.get(fault, {}))
    driver = Mock()
    driver.observe.return_value = View("SHOP", current.stage)
    backend = EdgeBackend(screen, lambda: screen)
    backend.read_receipt = Mock(side_effect=[PartialObservation(current, frame_digest=str(
        0 if fault == "duplicate_frame" else i)) for i in range(3)])
    rt = runtime(backend, Advisor(), db)
    flow = MatchFlow(driver, db, lambda _: rt, Lease.acquire(PauseController(), 30),
                     series="series", mode="normal", kind="resume")
    if fault in ("ok", "gear_noise"):
        flow._reconcile(rt)
        assert not db.pending() and db.history("match", choice["stage"])[-1].status == "verified"
        assert db.load_context("match")["investments"] == ["精密拆装·彩"]
        assert backend.read_receipt.call_count == 2
    else:
        with pytest.raises(AdvisorError, match="未决"):
            flow._reconcile(rt)
        assert db.pending().id == tx
    assert driver.close_shop.call_count == int(fault not in ("wrong_stage","old_dice","broken_chain","other_pick"))
    assert not screen.events


def _encounter_market_screen(screen, *, close_to="board", non_blank=False):
    state = {"confirmed": False}
    screen.stage = "3-5"
    screen.encounter_levels = ((1, ui.Label("遭遇其一", (667, 390))), (3, ui.Label("遭遇其三", (1253, 390))))
    screen.encounter_refresh_count = 0
    screen.choice_confirm = lambda: ui.Label("选择", (1083, 899)) if state["confirmed"] else None
    base_crop = screen.crop

    def crop(area):
        if non_blank and screen.page == ui.Page.BLACK_MARKET:
            h, w = area[3] - area[1], area[2] - area[0]
            return np.arange(h * w * 3, dtype=np.uint8).reshape((h, w, 3))
        return base_crop(area)

    screen.crop = crop
    base_click = screen.click

    def click(point, check):
        check()
        if point == (667, 390) and screen.page == ui.Page.CHOICE:
            screen.events.append(point)
            state["confirmed"] = True
            return
        if point == (1083, 899) and screen.page == ui.Page.CHOICE:
            screen.events.append(point)
            state["confirmed"] = False
            screen.page = ui.Page.BLACK_MARKET
            screen.stage = None
            return
        if point == (1550, 700) and screen.page == ui.Page.BLACK_MARKET:
            screen.events.append(point)
            if close_to == "board":
                screen.page = ui.Page.BOARD
                screen.stage = "3-5"
            elif close_to == "encounter":
                screen.page = ui.Page.CHOICE
                screen.choice = "遭遇节点"
                screen.stage = "3-5"
            return
        base_click(point, check)

    screen.click = click
    return state


def test_encounter_pick_live_black_market_closes_once_and_verifies(game):
    screen, db = game
    screen.page = ui.Page.CHOICE
    screen.choice = "遭遇节点"
    _encounter_market_screen(screen, close_to="board")
    result = run(screen, db, {"pick": 1}).step()
    assert result.status == "verified" and result.state.page == "BOARD"
    assert screen.events == [(667, 390), (1083, 899), (1550, 700)]
    assert not db.pending()


@pytest.mark.parametrize("mode", ["verified", "still_encounter", "close_fails", "non_blank"])
def test_encounter_pick_black_market_recover(game, mode):
    from tasks.weekly.currency_advisor.executor import recover

    screen, db = game
    screen.page = ui.Page.BLACK_MARKET
    close_to = {"verified": "board", "still_encounter": "encounter"}.get(mode, "stay")
    _encounter_market_screen(screen, close_to=close_to, non_blank=mode == "non_blank")
    before = dict(page="CHOICE", stage="choice/CHOICE/遭遇节点", choice_kind="遭遇节点",
                  choices=["遭遇其一", "遭遇其三"], gold=None, hp=None)
    tx = db.plan("match", before["stage"], 1083, {"pick": 1}, before)
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", reason="dispatch")

    backend = EdgeBackend(screen, lambda: screen)
    events = []
    outcome = recover(backend, db, "match", lambda: None, Wait(0, 0, 4),
                      emit=lambda name, **fields: events.append((name, fields)))

    expected_clicks = [] if mode == "non_blank" else [(1550, 700)]
    assert screen.events == expected_clicks
    if mode == "verified":
        assert outcome == "verified" and not db.pending()
        assert db.history("match", before["stage"])[-1].after["page"] == "BOARD"
    else:
        assert outcome == "unknown" and db.pending().id == tx


@pytest.mark.parametrize("fault", ["none", "max", "missing_exp", "restart", "partial_restart", "identity", "other_close", "lift", "gold",
                                   "other_slot", "cost", "gear", "role", "source", "missing_stationary"])
def test_recover_swap_after_bench_deployment_with_lifted_target(tmp_path, monkeypatch, fault):
    """真实账本状态机，模拟备席视角的前台原位摘要、上抬后台和已撤回的旧成员。"""
    from dataclasses import replace
    from tasks.weekly.currency_advisor import adapter, edge_board as eb
    from tasks.weekly.currency_advisor.executor import recover
    from tasks.weekly.currency_advisor.snapshot import Piece, Snapshot

    rng = np.random.default_rng(2222)
    front, back = [rng.integers(0, 256, (96, 92, 3), dtype=np.uint8) for _ in range(2)]

    def digest(area, dx, dy, noise):
        token = eb.signature(area[25+dy:86+dy, 16+dx:76+dx])
        return format(int(token, 16) ^ ((1 << noise) - 1), "064x")

    fixed = Piece("F3", "雪衣", 1, 0, "F", cost=5, portrait=digest(front, 3, 0, 25))
    incoming = Piece("B3", "翡翠", 1, 0, "R", sale=5, cost=5, portrait=digest(back, 0, -4, 28))
    outgoing = Piece("R4", "桂乃芬", 1, 1, "FR", cost=1, portrait="af"*32)
    if fault == "other_close":
        outgoing = replace(outgoing, portrait=digest(back, 0, -4, 35))
    original = Snapshot("3-4", 40, 47, 9, (6, 84), (2, 2),
                        (("front", 3, 1, 0), ("back", 4, 1, 1), ("bench", 3, 1, 0)), None, None,
                        pieces=(fixed, incoming, outgoing), empty=("B2",), page="BOARD")
    if fault in ("max", "missing_exp"):
        original = replace(original, level=10 if fault == "max" else 9, exp=None)
    spare = replace(outgoing, slot="B2")
    mid = replace(original, pieces=(fixed, incoming, spare), capacity=(1, 2), empty=("R4",),
                  occupied=(("front", 3, 1, 0), ("bench", 2, 1, 1), ("bench", 3, 1, 0)))
    end = replace(original, pieces=(fixed, replace(incoming, slot="R4", sale=None), spare), empty=("B3",),
                  occupied=(("front", 3, 1, 0), ("bench", 2, 1, 1), ("back", 4, 1, 0)))
    if fault == "identity": back[:] = 0
    if fault == "missing_stationary": front[:] = 0
    if fault == "gold": end = replace(end, gold=39)
    if fault == "other_slot": end = replace(end, occupied=(*end.occupied, ("bench", 4, 1, 0)))
    slots = {"F3": ui.Slot("front", 2, (1030, 405), True),
             "R4": ui.Slot("back", 3, (960, 667), True),
             "B3": ui.Slot("bench", 2, (700, 910), fault == "source")}
    frame = SimpleNamespace(
        page=ui.Page.BOARD, stage="3-4", image=np.zeros((2, 2), dtype=np.uint8),
        _card_lift=lambda s: 12 if s.zone == "back" and fault != "lift" else 0,
        crop=lambda box: {(984, 349): front, (914, 599): back}.get(box[:2], np.zeros_like(back)),
        card_stars=lambda s, **kw: 1, card_role=lambda s: (s.zone == "front" or fault == "role", s.zone == "back"),
        card_cost=lambda s: 4 if fault == "cost" else 5, card_equipment=lambda s: int(fault == "gear"),
    )
    monkeypatch.setattr(eb, "available", lambda f: slots)
    monkeypatch.setattr(eb, "_matches", lambda *args: False)
    monkeypatch.setattr(eb, "_front_as_bench", lambda area, x: area)
    monkeypatch.setattr(eb, "_back_as_bench", lambda area, x: area)

    def decode(frame, roster):
        units = [roster.identify(frame, slots[k]) for k in ("F3", "R4")]
        return replace(end, pieces=tuple(u for u in units if u) + (spare,))

    monkeypatch.setattr(adapter, "read_visible", decode)
    with Ledger(tmp_path / "state", "test") as journal:
        journal.begin_swap(dict(match="m", stage="3-4", turn=7, incoming="B3", outgoing="R4",
                                spare="B2", before=original.facts()))
        for src, dst, before, after in [("R4", "B2", original, mid), ("B3", "R4", mid, end)]:
            tx = journal.plan("m", "3-4", 7, {"mv": [src, dst]}, before.facts())
            journal.transition(tx, "attempted")
            known = src == "R4" or fault in ("restart", "partial_restart")
            if src == "B3" and fault == "partial_restart":
                after = replace(after, pieces=after.pieces[1:])
            journal.transition(tx, "verified" if known else "unknown", after=after.facts() if known else None)
        game = EdgeBackend(None, lambda: frame)
        result = recover(game, journal, "m", lambda: None, Wait(0, 0, 4))
        assert len(journal.history("m", "3-4")) == 2
        if fault in ("none", "max", "restart", "partial_restart"):
            assert result == "verified" and not journal.pending() and not journal.interrupted_swap()
            assert {p.slot: p.name for p in game.read().pieces} == {"R4": "翡翠", "F3": "雪衣", "B2": "桂乃芬"}
        else:
            assert result == "unknown" and journal.interrupted_swap()
            assert bool(journal.pending()) == (fault != "missing_stationary")


@pytest.mark.parametrize("case", ["common", "alternate", "disjoint", "changed", "blocked"])
def test_market_requires_same_blank_in_both_frames(game, case):
    from copy import copy
    screen, _ = game
    screen.page = ui.Page.BLACK_MARKET
    second = copy(screen)
    if case == "changed":
        second.page = ui.Page.BOARD
    first_safe, second_safe = {
        "common": ({700, 755}, {700, 755}), "alternate": ({700, 755}, {755}),
        "disjoint": ({700}, {755}), "changed": ({700}, {700}), "blocked": (set(), set()),
    }[case]

    def labels(safe, area):
        x, y = (area[0] + area[2]) // 2, (area[1] + area[3]) // 2
        return [] if x == 1550 and y in safe else [ui.Label("遮挡", (x, y))]

    screen.texts = lambda area: labels(first_safe, area)
    second.texts = lambda area: labels(second_safe, area)
    screen.click = lambda point, check: screen.events.append(point)
    backend = EdgeBackend(screen, iter([screen, second]).__next__)
    events = []
    backend.emit = lambda event, **fields: events.append((event, fields))
    backend.dismiss_encounter_market(dict(page="CHOICE", stage="choice/CHOICE/遭遇节点",
                                         choice_kind="遭遇节点"), lambda: None)
    expected = {"common": [(1550, 700)], "alternate": [(1550, 755)]}.get(case, [])
    assert screen.events == expected
    assert events[-1][1]["status"] == ("click" if expected else "skipped")


@pytest.mark.parametrize("start", ["market", "board", "previous", "wrong"])
def test_encounter_resume_uses_post_battle_stage(game, start):
    from tasks.weekly.currency_advisor.executor import recover

    screen, db = game
    _encounter_market_screen(screen)
    screen.page = ui.Page.BLACK_MARKET if start == "market" else ui.Page.BOARD
    screen.stage = {"previous": "3-4", "wrong": "3-6", "market": None}.get(start, "3-5")
    before = dict(page="CHOICE", stage="choice/CHOICE/遭遇节点", choice_kind="遭遇节点",
                  choices=["遭遇其一", "遭遇其三"], gold=None, hp=None)
    db.save_run(dict(match="match", phase="playing", stage="3-5", last_node="3-4"))
    tx = db.plan("match", before["stage"], 1240, {"pick": 1}, before)
    db.transition(tx, "attempted")
    db.transition(tx, "unknown", after={"page": "BLACK_MARKET"})
    result = recover(EdgeBackend(screen, lambda: screen), db, "match", lambda: None, Wait(0, 0, 4))
    assert screen.events == ([(1550, 700)] if start == "market" else [])
    assert len(db.history("match", before["stage"])) == 1
    if start in ("market", "board"):
        assert result == "verified" and not db.pending()
    else:
        assert result == "unknown" and db.pending().id == tx


@pytest.mark.parametrize("x,shift", [(534, 50), (960, 44), (1386, 38)])
def test_back_role_uses_perspective_for_both_indicators(x, shift):
    from PIL import Image
    from tasks.weekly.currency_advisor.edge_perception import Frame
    pixels = np.zeros((1080, 1920, 3), dtype=np.uint8)
    pixels[613:620, x+shift-4:x+shift+3] = 255
    pixels[623:631, x+shift-2:x+shift+5] = 255
    frame = Frame(Image.fromarray(pixels), ())
    assert frame.card_role(ui.Slot("back", 0, (x, 667), True)) == (True, True)


def test_compensated_same_slot_lift_checks_original_portrait():
    from tasks.weekly.currency_advisor import edge_board as eb
    from tasks.weekly.currency_advisor.snapshot import Piece
    rng = np.random.default_rng(2252)
    normal, lifted = rng.integers(0, 256, (2, 61, 60, 3), dtype=np.uint8)
    unit = Piece("F4", "花火", 2, 0, "F", portrait=eb.signature(lifted))
    slot = ui.Slot("front", 3, (1173, 405), True)
    frame = SimpleNamespace(page=ui.Page.BOARD, slot_mark=lambda pt: lifted if pt == (1173, 393) else normal,
                            _card_lift=lambda s: 12)
    assert eb._matches(frame, slot, unit, None)
    frame._card_lift = lambda s: 0
    assert not eb._matches(frame, slot, unit, None)
