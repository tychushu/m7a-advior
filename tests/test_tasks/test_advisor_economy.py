"""live-11 的报价和候补均取自各自节点，额外分支只做离线比较。"""
from dataclasses import replace
from types import SimpleNamespace
import json

import pytest

from tasks.weekly.currency_advisor.economy import summarize, totals, roll_costs, review
from tasks.weekly.currency_advisor.planner import History, validate
from tasks.weekly.currency_advisor.protocol import Advice, Op, request
from tasks.weekly.currency_advisor.snapshot import Card, Piece
from tests.test_tasks.test_advisor_runtime import board, Game, Advisor, runtime, journal


def state(**kw):
    members = (Piece("F1", "星期日", 1, 0, "FR", cost=2), Piece("F2", "砂金", 1, 0, "FR", cost=4),
               Piece("B1", "星期日", 1, 0, "FR", 2), Piece("B2", "符玄", 1, 0, "R", 3),
               Piece("B3", "砂金", 1, 0, "FR", 4), Piece("B4", "桂乃芬", 1, 0, "FR", 1),
               Piece("B5", "云璃", 1, 0, "FR", 2))
    return replace(board(stage="2-2", level=7, exp=(12, 52), gold=32, xp_cost=4, capacity=(7, 7),
                         pieces=members, empty=("R4","B6"), occupied=(("front",1,1,0),),
                         page="BOARD", shop=None, free_refreshes=0), **kw)


@pytest.mark.parametrize("xp,price", [(12,40),(14,40),(16,36),(18,36),(20,32),(30,24),(32,20)])
def test_upgrade_rounded_up(xp, price):
    data = summarize(state(exp=(xp,52)), [], History(), None)
    assert data["to"] == 8 and data["cost"] == price and data["clicks"] == price // 4


def test_sell_preserves_deployable_unit():
    s = state()
    data = summarize(s, [], History(), None)
    assert data["gap"] == 8 and data["sale"] == 12 and data["short"] == 0
    assert data["keep"] and set(data["keep"]).isdisjoint(data["example_sell"])
    assert not {"B1", "B3"}.intersection(data["add"])
    validate(Advice(40,0,tuple([Op("s",int(x[1:])) for x in data["example_sell"]]+[Op("xp",8)])), s, History())
    h = History(bought={"砂金"}, illegal_zones={("符玄", "R")})
    data = summarize(s, [], h, None)
    assert data["sale"] == 8 and "B2" not in data["add"] and "example_sell" not in data


def test_no_false_affordability_or_guess():
    s = state(gold=22, exp=(14,52))
    s = replace(s, pieces=tuple(replace(p,sale=n) for p,n in zip(s.pieces,(None,None,5,3,4,3,1))))
    data = summarize(s, [], History(), None)
    assert data["sale"] == 16 and data["short"] > 0 and "example_sell" not in data
    assert "cost" not in summarize(replace(s,xp_cost=None), [], History(), None)
    assert "cost" not in summarize(s, [], History(), None, quick=True)
    assert not summarize(replace(s,occupied=None), [], History(), None)
    assert "add" not in summarize(replace(s,capacity=(6,7)), [], History(), None)


def test_verified_only_with_reward_and_free_refresh():
    def row(k, g, h, status="verified", price=2):
        return SimpleNamespace(action={k:1}, status=status, before=dict(gold=g,refresh_cost=price,xp_cost=4),
                               after=dict(gold=h))
    records=[row("rf",25,53),row("rf",53,53,price=0),row("xp",53,50),row("b",50,47),row("s",47,50)]
    records += [row("rf",50,48,status) for status in ("no_effect","partial","unknown","rejected")]
    assert totals(records) == dict(rolls=2,roll=2,xp=4,buy=3,sell=3)


def test_shop_and_target_costs():
    s = state(page="SHOP",gold=14,shop=(Card(5,"火花",1,1),Card(3,"砂金",4,1),Card(1,"符玄",3,1)))
    s = replace(s,pieces=s.pieces+(Piece("R3","不死途",1,0,"R",cost=5),))
    data = summarize(s,[],History(),None)
    assert data["merge"] == [3] and data["pair"] == [1] and data["spot"] == [5,3,1]
    plan = Advice(11,3,(Op("b",5),Op("rf",(5,"不死途","符玄"))))
    assert roll_costs(plan,s) == (5,10,3,{"不死途":4,"符玄":5})
    assert "不死途约4刷" in review(plan,s,data,None)
    assert not roll_costs(plan,replace(s,refresh_cost=0,free_refreshes=2))


def test_reward_shop_existing_option_and_contract():
    s = state(page="SHOP",gold=18,exp=(18,52),shop=(Card(5,"开拓者",3,1),),
              tools=(("投影仪",8),),tool_details=(("投影仪","员工投影仪"),))
    data = summarize(s,[],History(),None)
    assert data["spot"] == [5] and "F1" in data["project"] and "F2" not in data["project"]
    assert "现货" in review(Advice(12,6,(Op("rf",(6,"不死途")),)),s,data,None)
    assert summarize(replace(s,empty=("R4",)),[],History(),None)["project"] == []


def test_budget_survives_replan_and_restart(journal):
    g = Game()
    g.state = state(page="SHOP",gold=15,shop=(Card(1,"甲",2,1),))
    advisor = Advisor([{"rf":[1,"目标"]}])
    run = runtime(g,advisor,journal)
    run.session.plans_left = 12
    run.step()
    assert len(g.inputs) == 1
    saved = journal.load_context("match")["_budget"]
    assert saved["roll_cap"] == 2
    advisor = Advisor([{"rf":[2,"新"]}], [])
    run = runtime(g,advisor,journal)
    run.session.plans_left = 11
    run.step()
    assert len(advisor.requests)==2 and len(g.inputs)==1
    data=json.loads(advisor.requests[0]["prompt"].splitlines()[-1])["context"]
    assert "_budget" not in data and data["eco"]["roll"]==2 and data["eco"]["left"]==0
    assert "已刷2金" in advisor.requests[1]["prompt"]
    g.state=replace(g.state,stage="2-4",exp=(14,52))
    advisor=Advisor([])
    run=runtime(g,advisor,journal)
    run.session.plans_left=12
    run.step()
    eco=json.loads(advisor.requests[0]["prompt"].splitlines()[-1])["context"]["eco"]
    assert eco["previous"][0]=="2-2" and eco["watch"][0]=="2-2" and eco["roll"]==0


def test_keep_alternative_and_partial_xp():
    s = state()
    eco = summarize(s, [], History(), None)
    slots = eco["keep_sell"]["B2"]
    assert "B2" not in slots
    ops = tuple(Op("s", int(x[1:])) for x in slots) + (Op("xp", 8),)
    validate(Advice(40, 0, ops), s, History())
    assert "拆散" in review(Advice(40, 0, ops), s, eco, None)
    assert not review(Advice(40, 0, ops), s, dict(eco, split=[]), None)
    assert "部分经验" in review(Advice(32, 0, ops), s, eco, None)
    assert "无法确认" in review(Advice(40, 0, (Op("xp", 9),)), s, eco, None)
