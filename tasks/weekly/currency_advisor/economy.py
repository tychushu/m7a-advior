"""备战经济只给出可比较的报价和预算，不产生输入或预支未来收入。"""

from collections import Counter
from itertools import combinations

from .edge_items import PROJECTORS
from .planner import mergeable


def totals(records):
    """按实际交易重建，伴随奖励不抵扣刷新报价。"""
    values = dict(rolls=0, roll=0, buy=0, sell=0, xp=0)
    for r in records:
        if r.status != "verified" or not r.after:
            continue
        code = next(iter(r.action))
        if code == "rf" and type(r.before.get("refresh_cost")) is int:
            values["rolls"] += 1
            values["roll"] += r.before["refresh_cost"]
        elif code == "xp" and type(r.before.get("xp_cost")) is int:
            values["xp"] += r.before["xp_cost"]
        elif code in ("b", "s"):
            old, new = r.before.get("gold"), r.after.get("gold")
            if type(old) is int and type(new) is int:
                if code == "s":
                    values["sell"] += max(0, new-old)
                else:
                    values["buy"] += max(0, old-new)
    return values


def _level(state, history):
    # knowledge/rules.md 经济：常态每次买 4 经验；费用取当次报价，仅估到下一级。
    if not (state.exp and state.level and 0 < state.level < 10 and state.xp_cost
            and state.xp_cost > 0 and 0 <= state.exp[0] < state.exp[1]):
        return {}
    clicks = (state.exp[1] - state.exp[0] + 3) // 4
    price = clicks * state.xp_cost
    gap = max(0, price - state.gold)
    level = dict(to=state.level+1, clicks=clicks, cost=price, gap=gap)
    field = {p.name for p in state.pieces if not p.slot.startswith("B")}
    bench = [p for p in state.pieces if p.slot.startswith("B") and p.name]
    sell = [p for p in bench if p.gear == 0 and not p.equipment and p.sale and p.sale > 0
            and p.name not in history.bought and "s" in state.allowed]
    level["sale"] = sum(p.sale for p in sell)
    if not state.capacity or state.capacity[0] != state.capacity[1] or "xp" not in state.allowed:
        return level
    zones = {slot[0] for slot in state.empty if slot.startswith(("F", "R"))}
    keep = [p for p in bench if p.name not in field and "mv" in state.allowed
            and any(z in p.roles and (p.name, z) not in history.illegal_zones for z in zones)]
    level["add"] = [p.slot for p in keep]
    if not keep:
        return level
    level["short"] = max(0, gap - max(level["sale"] - (p.sale if p in sell else 0) for p in keep))
    if not gap or level["short"] or len(sell) > 9:
        return level
    # 只列举一条可保留候补的组合；优先少卖，等张数优先少拆在场对子和少超卖。
    alternatives = {}
    for size in range(1, len(sell)+1):
        options = []
        for group in combinations(sell, size):
            income = sum(p.sale for p in group)
            remaining = [p.slot for p in keep if p not in group]
            if income >= gap and remaining:
                options.append((sum(p.name in field for p in group), income,
                                sorted((p.slot for p in group), reverse=True), remaining))
        for _, income, slots, remaining in sorted(options):
            for slot in remaining:
                alternatives.setdefault(slot, slots)
        if options and "keep" not in level:
            _, income, slots, remaining = min(options)
            level.update(example_sell=slots, income=income, keep=remaining)
        if len(alternatives) == len(keep):
            break
    others = {k:v for k,v in alternatives.items() if k not in level.get("keep", ())}
    if others:
        level["keep_sell"] = others
    return level


def shop_window(stage, records):
    """用已核实的升级或满席腾位划分商店访问窗口，重启后仍可重建。"""
    for r in reversed(records):
        if r.status != "verified" or not r.after:
            continue
        if ("b" in r.action and stage == "3-7" and r.after.get("page") == "SHOP"
                and (r.after.get("gold") or 0) > 0):
            return [stage, r.id, "terminal_buy"]
        if ("xp" in r.action and r.before.get("level") and r.after.get("level")
                and r.before["level"] < r.after["level"]):
            return [stage, r.id, "level_up"]
        if ("s" in r.action and "empty" in r.before
                and not any(k.startswith("B") for k in r.before["empty"])
                and any(k.startswith("B") for k in r.after.get("empty", ()))):
            return [stage, r.id, "bench_open"]
    return [stage, 0, "terminal"] if stage == "3-7" else None


def targets(state, history):
    """只估算一星卡补到二星，按当前可见单价预留全部缺卡成本。"""
    ones = [p for p in state.pieces if p.stars == 1 and p.name]
    field = {p.name for p in ones if not p.slot.startswith("B")}
    counts = Counter(p.name for p in ones)
    rows = []
    for name, count in counts.items():
        if count not in (1, 2) or name in history.sold or (count == 1 and name not in field):
            continue
        prices = {p.cost for p in ones if p.name == name and p.cost}
        prices.update(c.cost for c in state.shop or () if c.name == name and c.stars == 1)
        if len(prices) != 1:
            continue
        need = 3 - count
        total = need * prices.pop()
        cap = None
        if "rf" in state.allowed and state.refresh_cost and state.gold >= total:
            cap = (state.gold - total) // state.refresh_cost
        rows.append([name, need, total, cap])
    rows.sort(key=lambda r: (r[1], r[0] not in field, r[2]))
    return rows[:8]


def summarize(state, records, history, saved, *, quick=False):
    if state.gold is None or state.occupied is None or state.page not in ("BOARD", "SHOP"):
        return {}
    result = totals(records)
    if state.level == 10:
        result["max"] = True
    pairs = Counter((p.name, p.stars) for p in state.pieces if p.stars < 3)
    at_risk = [p.slot for p in state.pieces if p.slot.startswith("B") and p.sale and not p.equipment
               and p.gear == 0 and p.name not in history.bought and pairs[p.name, p.stars] == 2]
    if at_risk and "s" in state.allowed:
        result["split"] = at_risk
    if state.shop is not None:
        result["rf"] = ("blocked" if "rf" not in state.allowed else "free_once" if state.free_label
                        else "free" if state.refresh_cost == 0 else "paid")
        result["free_used"] = sum(r.status == "verified" and "rf" in r.action
                                  and r.before.get("refresh_cost") == 0 for r in records)
        if "rf" in state.allowed:
            result["targets"] = targets(state, history)
    if not quick:
        result.update(_level(state, history))
    if records:
        initial = next((r.before.get("gold") for r in records if r.before.get("gold") is not None), None)
        if initial is not None:
            result["start"] = initial
    if saved and saved["stage"] == state.stage:
        result["left"] = max(0, saved["roll_cap"] - result["roll"])
        result["floor"] = saved["reserve"]
    elif saved and state.level != 10 and state.level == saved["level"]:
        result["previous"] = [saved["stage"], saved["reserve"], saved["level"] + 1]
    if state.shop:
        held = Counter((p.name, p.stars) for p in state.pieces)
        result["merge"] = [c.column for c in state.shop if mergeable(state.pieces, c)]
        result["pair"] = [c.column for c in state.shop if held[c.name, c.stars] == 1 and c.stars < 3]
        result["spot"] = [c.column for c in state.shop if "b" in state.allowed and c.cost <= state.gold
                          and c.name not in history.sold and (state.shop_version, c.column) not in history.consumed
                          and (any(k.startswith("B") for k in state.empty) or c.column in result["merge"])]
    if not quick and "员工投影仪" == dict(state.tool_details).get("投影仪"):
        ceiling = next(n for name, _, n in PROJECTORS if name == "员工投影仪")
        result["project"] = [p.slot for p in state.pieces if p.cost is not None and 0 < p.cost <= ceiling and p.gear is not None
                             and "use" in state.allowed and dict(state.tools).get("投影仪", 0) > 0
                             and any(k.startswith("B") for k in state.empty)]
    return result


def _funds(plan, state):
    wallet, spent = state.gold, 0
    for op in plan.ops[:-1]:
        if op.code == "s":
            price = next((p.sale for p in state.pieces if p.slot == f"B{op.arg}"), None)
            if not price:
                return None
            wallet += price
        elif op.code == "b":
            price = next((c.cost for c in state.shop or () if c.column == op.arg), None)
            if not price:
                return None
            spent += price
            wallet -= price
        elif op.code == "xp":
            break
    return wallet, spent


def roll_costs(plan, state):
    """估算有界刷新，前序买卖采用已核实报价。无法定价的前缀交给执行器逐笔核价。"""
    if not plan.ops or plan.ops[-1].code != "rf" or not state.refresh_cost or state.gold is None:
        return None
    if state.refresh_cost < 0 or state.free_refreshes not in (None, 0):
        return None
    if any(op.code == "xp" for op in plan.ops):
        return None
    funds = _funds(plan, state)
    if funds is None:
        return None
    wallet, spent = funds
    count, *targets = plan.ops[-1].arg
    fee = state.refresh_cost
    cap = max(0, min(plan.spend_limit-spent, wallet-plan.reserve)) // fee
    budget = min(cap, count) * fee
    costs = {}
    for name in targets:
        prices = {p.cost for p in state.pieces if p.name == name and p.cost}
        prices.update(c.cost for c in state.shop or () if c.name == name and c.stars == 1)
        if len(prices) == 1:
            costs[name] = max(0, (wallet-prices.pop()) // fee)
    return cap, budget, wallet-budget, costs


def review(plan, state, eco, saved):
    target = next((op.arg for op in plan.ops if op.code == "xp"), None)
    if target and eco:
        funds = _funds(plan, state)
        if not funds or "cost" not in eco or target != eco["to"]:
            return "当前报价无法确认完整升级费用，请核对目标，若只预存经验请比较保留现金的收益。"
        wallet, spent = funds
        available = min(wallet-plan.reserve, plan.spend_limit-spent)
        if available < eco["cost"]:
            return (f"升到{target}级预计需{eco['cost']}金，本计划仅可用{available}金，"
                    "只能预存部分经验。请比较保留现金或调整预算，仍需预存可确认原计划。")
    splits = [f"B{op.arg}" for op in plan.ops if op.code == "s" and f"B{op.arg}" in eco.get("split", ())]
    if splits and target:
        return f"出售{splits}会拆散同星对子。请比较补一张升星与升级后实际补入成员的收益，仍值得可确认原计划。"
    estimate = roll_costs(plan, state)
    if not estimate or not eco:
        return ""
    cap, budget, remaining, costs = estimate
    issues = []
    if plan.ops[-1].arg[0] > cap:
        issues.append(f"含前序买卖最多可刷{cap}次")
    if "left" in eco and (budget > eco["left"] or remaining < eco["floor"]):
        issues.append(f"本节点已刷{eco['roll']}金，首份搜牌预算余{eco['left']}金，原计划留{eco['floor']}金")
    if eco.get("short") == 0 and budget and remaining < eco["cost"]:
        issues.append("原盘可比较升人口补人，请先核算卖牌、拆对子和放弃现货的代价")
    if saved and saved["stage"] != state.stage and saved["level"] == state.level and remaining < saved["reserve"]:
        issues.append("将低于上一节点首份搜牌计划的留金，请比较下级缺口")
    limits = [f"{name}约{n}刷" for name,n in costs.items() if n < budget // state.refresh_cost]
    if limits:
        issues.append("按已见报价留足买卡钱时：" + "、".join(limits[:3]))
    if not plan.ops[:-1] and eco.get("spot") and (set(eco.get("merge", ())) & set(eco["spot"]) or budget > remaining):
        issues.append("先比较本店直接升星或可替代现货，再决定是否放弃")
    for name, need, total, _ in eco.get("targets", ()):
        if need > 1 and name in plan.ops[-1].arg[1:] and remaining < total and not plan.ops[:-1]:
            issues.append(f"{name}补二星还差{need}张，估计需{total}金，最多约{max(0, (state.gold-total)//state.refresh_cost)}刷")
            break
    if not issues:
        return ""
    gap = max(0, eco["cost"] - remaining) if "cost" in eco else None
    impact = f"，离升人口还差{gap}金" if gap is not None else ""
    return "；".join(issues) + f"。刷完预计余{remaining}金{impact}。比较立即止血、升人口与留金；评估后仍需搜牌可确认原计划。"
