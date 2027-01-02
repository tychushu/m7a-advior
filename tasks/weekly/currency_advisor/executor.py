"""执行与对账共享同一回执判据。只有派发入口可以发出输入。"""

from collections import Counter
from dataclasses import dataclass, fields, replace
from time import monotonic, sleep

from . import AdvisorError, DispatchTimeout, InvalidPlan, LeaseTimeout, StalePlan, UnstableFrame, ViewChanged
from .planner import History, mergeable, price, validate
from ..currency_wars_equipment import FULL_LOADOUT_ITEMS
from .ports import (Backend, Check, EquipAttempt, EquipmentCheck, GardenRestoration, InvestmentCheck, ItemReceiptCheck,
                    Journal, MoveReceiptCheck, MultiView, RailRestoration, ReceiptReader, Restoration, Selection)
from .protocol import Advice, Op
from .snapshot import Snapshot
from .telemetry import silent


class NotSent(AdvisorError):
    """仅供后端在确定还没有派发任何相关输入时抛出。"""


class DispatchChanged(NotSent):
    """最后一次读图已变化，尚未进入动作处理器。"""


@dataclass(frozen=True)
class Wait:
    grace: float = 0.35
    interval: float = 0.2
    polls: int = 16

    def __post_init__(self):
        if not (0 <= self.grace <= 5 and 0 <= self.interval <= 3 and 1 <= self.polls <= 100):
            raise ValueError("无效的回执等待参数")


@dataclass(frozen=True)
class Result:
    status: str
    state: Snapshot
    spent: int = 0
    reason: str = ""
    interrupted: Op | None = None


def read_before_input(game, check, wait):
    """计划已取得但尚未派发时，短暂读帧不稳只补读一次，调用方仍须比对完整快照。"""
    try:
        return game.read()
    except UnstableFrame:
        check()
        sleep(wait.interval)
        check()
        return game.read()


XP_NO_EFFECT_LIVE_POLLS = 4
XP_NO_EFFECT_RECOVER_POLLS = 3
XP_NO_EFFECT_LIVE_SECONDS = 8.0


def _xp_unchanged(before: dict, state: Snapshot | None) -> bool:
    """核心 XP 事实在同节点棋盘下完全一致时为真，忽略无关 pieces/occupied 抖动。"""
    if state is None:
        return False
    if not before.get("stage") or state.stage != before["stage"]:
        return False
    if before.get("page") not in ("BOARD", "BENCH_FULL") or state.page != before["page"]:
        return False
    if None in (state.gold, state.level, state.exp, state.xp_cost,
                before.get("gold"), before.get("level"), before.get("exp"), before.get("xp_cost")):
        return False
    if (state.gold != before["gold"] or state.level != before["level"]
            or list(state.exp) != list(before["exp"]) or state.xp_cost != before["xp_cost"]):
        return False
    if state.capacity is not None and before.get("capacity") is not None:
        if list(state.capacity) != list(before["capacity"]):
            return False
    return True


def _item_unchanged(op: Op, before: dict, state: Snapshot | None) -> bool:
    """eq/craft 在同节点 BOARD 下核心资源、背包物品与目标角色均完全一致时为真。"""
    if state is None or op.code not in ("eq", "craft"):
        return False
    if before.get("page") != "BOARD" or state.page != "BOARD":
        return False
    if not before.get("stage") or state.stage != before["stage"]:
        return False
    if None in (state.gold, state.level, state.exp, before.get("gold"), before.get("level"), before.get("exp")):
        return False
    if (state.gold != before["gold"] or state.level != before["level"]
            or list(state.exp) != list(before["exp"])):
        return False
    if state.capacity is not None and before.get("capacity") is not None:
        if list(state.capacity) != list(before["capacity"]):
            return False
    old_stock = Counter(x for x in before["inventory"] if x not in dict(before.get("tools", ())))
    new_stock = Counter(x for x in state.inventory if x not in dict(state.tools))
    if old_stock != new_stock:
        return False
    if state.bag_space is not None and before.get("bag_space") is not None and state.bag_space != before["bag_space"]:
        return False
    slot = op.arg[-1]
    prior = next((p for p in before["pieces"] if p["slot"] == slot), None)
    current = next((p for p in state.pieces if p.slot == slot), None)
    if (prior is None or current is None or current.name != prior["name"]
            or current.stars != prior["stars"] or prior["gear"] is None or current.gear != prior["gear"]):
        return False
    if prior.get("portrait") and current.portrait != prior["portrait"]:
        return False
    if tuple(prior.get("equipment", ())) != current.equipment or slot in state.empty:
        return False
    required = Counter(op.arg[:-1])
    if required - old_stock or "未知成品" in required:
        return False
    return True


def _reforge_unchanged(op, before, state):
    """只有唯一可辨认原料仍在且冶金炉类型与余次完全相符，才可判定重铸无效果。"""
    if (op.code != "use" or op.arg[0] != "冶金炉" or state is None
            or before.get("page") != "BOARD" or state.page != "BOARD"
            or not state.stage or state.stage != before.get("stage")):
        return False
    tool, item = op.arg
    charges = dict(state.tools).get(tool)
    facts = state.facts()
    return (charges is not None and charges > 0 and charges == dict(before.get("tools", ())).get(tool)
            and dict(state.tool_details).get(tool) == dict(before.get("tool_details", ())).get(tool) == tool
            and item != "未知成品" and state.inventory.count(item) == 1
            and Counter(state.inventory) == Counter(before["inventory"])
            and None not in (state.gold, state.level, state.exp, state.capacity, state.bag_space)
            and all(facts[k] == before.get(k) for k in ("gold", "level", "exp", "capacity", "bag_space")))


def _garden_unselected_unchanged(before: dict, state: Snapshot | None) -> bool:
    """GARDEN 重连丢弃未确认高亮后回到同节点、同金币、同选项且无预选的初始态时为真。"""
    if state is None:
        return False
    if before.get("page") != "GARDEN" or state.page != "GARDEN":
        return False
    if not before.get("stage") or state.stage != before["stage"]:
        return False
    if state.gold is None or before.get("gold") is None or state.gold != before["gold"]:
        return False
    if before.get("choice_counts") or state.choice_counts or "pick" not in state.allowed:
        return False
    before_choices = tuple(c.rstrip("。.") for c in before.get("choices") or ())
    after_choices = tuple(c.rstrip("。.") for c in state.choices or ())
    return bool(before_choices) and before_choices == after_choices


def _halo_hero_unselected_unchanged(before: dict, state: Snapshot | None) -> bool:
    """主角人选重连丢弃未确认拖拽后，HALO 回到同节点、同金币且目标位为空（「尚未选择主角角色和光环」）时为真。"""
    if state is None:
        return False
    if before.get("page") != "BOARD" or before.get("choice_kind") != "主角人选":
        return False
    if state.page != "HALO" or state.choice_kind != "主角光环":
        return False
    if not before.get("stage") or state.stage != before["stage"]:
        return False
    if state.gold is None or before.get("gold") is None or state.gold != before["gold"]:
        return False
    if state.halo_target or state.choices or "pick" in state.allowed:
        return False
    return dict(state.choice_counts).get("halo_target_empty") == 1


def _auto_no_effect_unchanged(op: Op, before: dict, state: Snapshot | None) -> bool:
    if op.code == "use":
        return _reforge_unchanged(op, before, state)
    if op.code == "xp":
        return _xp_unchanged(before, state)
    if op.code in ("eq", "craft"):
        return _item_unchanged(op, before, state)
    if op.code == "pick":
        return _garden_unselected_unchanged(before, state) or _halo_hero_unselected_unchanged(before, state)
    return False


def _auto_no_effect_trigger(op: Op, before: dict, state: Snapshot | None) -> str:
    if op.code == "use":
        return "reforge_unchanged"
    if op.code == "xp":
        return _xp_diagnostic(before, state)
    if op.code in ("eq", "craft"):
        return f"{op.code}_snapshot_unchanged" if state is not None and state.facts() == before else f"{op.code}_values_unchanged"
    if op.code == "pick":
        return ("halo_hero_unselected_unchanged" if _halo_hero_unselected_unchanged(before, state)
                else "garden_unselected_unchanged")
    return ""


def _xp_diagnostic(before, state):
    """仅描述一次读数，不能证明交易未生效或授权重试。"""
    if state is None:
        return "xp_unstable"
    if state.stage != before["stage"] or state.page != before["page"]:
        return "xp_context_changed"
    if None in (state.gold, state.level, state.exp, before["gold"], before["level"], before["exp"]):
        return "xp_incomplete"
    if (state.gold, state.level, state.exp) != (before["gold"], before["level"], tuple(before["exp"])):
        return "xp_values_changed"
    return "xp_snapshot_unchanged" if state.facts() == before else "xp_values_unchanged"


def _item_inventory_consumed(op: Op, before: dict, state: Snapshot | None) -> bool:
    """eq/craft 在同节点 BOARD 下背包已按预期扣料且目标格非空时为真。"""
    if state is None or op.code not in ("eq", "craft"):
        return False
    if before.get("page") != "BOARD" or state.page != "BOARD":
        return False
    if not before.get("stage") or state.stage != before["stage"]:
        return False
    slot = op.arg[-1]
    if slot in state.empty:
        return False
    old = Counter(x for x in before["inventory"] if x not in dict(before.get("tools", ())))
    new = Counter(x for x in state.inventory if x not in dict(state.tools))
    if op.code == "eq":
        return old - new == Counter({op.arg[0]: 1}) and not (new - old)
    parts = op.arg[:-1]
    product = next((name for a, b, name in before["recipes"] if sorted((a, b)) == sorted(parts)), None)
    return bool(product) and new == old - Counter(parts)


def _occupancy(rows):
    prefix = {"front": "F", "back": "R", "bench": "B"}
    return {prefix.get(zone, "?") + str(index): (stars, gear) for zone, index, stars, gear in rows or ()}


def _move_level_matches(before, level, exp):
    """满级不显示经验。其余等级需要两边都有相同的经验读数。"""
    if not level or level != before.get("level"):
        return False
    prior = before.get("exp")
    if prior is None or exp is None:
        return level == 10 and prior is None and exp is None
    return len(prior) == 2 and tuple(prior) == tuple(exp)


def _move_occupancy_matches(op, before, state):
    """mv 在同节点 BOARD 下逐格占用、星级、装备与容量均吻合，但目标位肖像尚未被识别时为真。"""
    if state is None or op.code != "mv" or before.get("page") != "BOARD" or state.page != "BOARD":
        return False
    if not before.get("stage") or state.stage != before["stage"]:
        return False
    src, dst = op.arg
    old = next((p for p in before["pieces"] if p["slot"] == src), None)
    if not old or src not in state.empty or dst in state.empty or any(p.slot == dst for p in state.pieces):
        return False
    if (state.gold is None or state.gold != before.get("gold")
            or not _move_level_matches(before, state.level, state.exp)):
        return False
    capacity = before.get("capacity")
    delta = int(src[0] == "B") - int(dst[0] == "B")
    if not capacity or not state.capacity or tuple(state.capacity) != (capacity[0] + delta, capacity[1]):
        return False
    prior, now = _occupancy(before.get("occupied")), _occupancy(state.occupied)
    if prior.get(src) != (old["stars"], old["gear"]) or dst in prior:
        return False
    prior[dst] = prior.pop(src)
    return now == prior


def _equipment_elsewhere(op, before, state):
    """对账专用：扣料与目标槽位均一致，但唯一增加的装备落在另一张卡上。"""
    if op.code != "eq" or not _item_inventory_consumed(op, before, state):
        return ""
    item, slot = op.arg
    if None in (state.gold, state.level, state.exp, before.get("gold"), before.get("level"), before.get("exp")):
        return ""
    if (state.gold != before["gold"] or state.level != before["level"]
            or list(state.exp) != list(before["exp"])):
        return ""
    if (state.bag_space is not None and before.get("bag_space") is not None
            and state.bag_space != before["bag_space"] + 1):
        return ""
    prefix = {"front": "F", "back": "R", "bench": "B"}
    def occupied(rows):
        result = {}
        for zone, index, filled, gear in rows or ():
            if filled:
                result[prefix.get(zone, "?") + str(index)] = gear
        return result
    prior_occ, now_occ = occupied(before.get("occupied")), occupied(state.occupied)
    if set(prior_occ) != set(now_occ) or slot not in now_occ or prior_occ[slot] is None or now_occ[slot] is None:
        return ""
    if prior_occ[slot] != now_occ[slot]:
        return ""
    changed = [(key, prior_occ[key], now_occ[key]) for key in prior_occ
               if prior_occ[key] != now_occ[key]]
    if len(changed) != 1 or changed[0][0] == slot:
        return ""
    other, before_gear, after_gear = changed[0]
    if before_gear is None or after_gear is None:
        return ""
    prior = {p["slot"]: p for p in before["pieces"]}
    current = {p.slot: p for p in state.pieces}
    target_before, target_now = prior.get(slot), current.get(slot)
    if (not target_before or not target_now or target_now.name != target_before["name"]
            or target_now.stars != target_before["stars"] or target_now.gear != target_before["gear"]
            or (target_before.get("portrait") and target_now.portrait
                and target_now.portrait != target_before["portrait"])):
        return ""
    for piece in state.pieces:
        old = prior.get(piece.slot)
        if not old or piece.name != old["name"] or piece.stars != old["stars"]:
            return ""
        if old.get("portrait") and piece.portrait and piece.portrait != old["portrait"]:
            return ""
    # 装备高亮可让该卡暂时无法识别。可见时必须同名，不可见时只依赖逐格占用差异。
    if other in prior and other in current and current[other].gear != after_gear:
        return ""
    if other not in prior and other in current:
        return ""
    expected = 3 if item in FULL_LOADOUT_ITEMS and before_gear == 0 else before_gear + 1
    return other if after_gear == expected else ""


def _observe(game, op, before, check, wait, evidence=None, *, emit=silent, tx=None, recovery_stage=None, panel=None,
             dispatch_reconcile=False, precision_reward=None, supply=None, archived_reward=None, check_refresh=False,
             encounter_stage=None, rollback=None):
    """两次连续一致的业务回执才落定。动画、旧帧或单次 OCR 漏读均不算成功。"""
    start = monotonic()
    previous = current = None
    unchanged_auto = 0
    item_consumed_streak = 0
    item_inspected = False
    move_streak = 0
    move_inspected = False
    market_checked = False
    reward_frame = None
    supply_frame = None
    supply_market = supply is not None and recovery_stage is not None
    previous_bonus_frame = None
    previous_special_frame = None
    refusal_frames = set()
    reforge_frames = set()
    refresh_frames = set()

    def progress(status, state=None):
        if recovery_stage is None:
            return
        fields = {}
        if op.code == "xp" and status in ("unknown", "no_effect"):
            fields["trigger"] = _xp_diagnostic(before, state)
        elif state is not None and op.code == "eq":
            item, slot = op.arg
            target = next((p for p in state.pieces if p.slot == slot), None)
            fields.update(slot=slot, trigger=(_auto_no_effect_trigger(op, before, state) if status == "no_effect" else
                          "target_empty" if slot in state.empty else
                          "target_unconfirmed" if target is None else
                          "gear_unreadable" if target.gear is None else "target_identified"),
                          gear_before=next((p["gear"] for p in before["pieces"] if p["slot"] == slot), None),
                          gear_now=target.gear if target else None,
                          item_delta=state.inventory.count(item) - before["inventory"].count(item))
        elif state is not None and op.code == "craft":
            slot = op.arg[-1]
            target = next((p for p in state.pieces if p.slot == slot), None)
            fields.update(slot=slot,
                          gear_before=next((p["gear"] for p in before["pieces"] if p["slot"] == slot), None),
                          gear_now=target.gear if target else None)
            if status == "no_effect" and _item_unchanged(op, before, state):
                fields["trigger"] = _auto_no_effect_trigger(op, before, state)
        elif state is not None and op.code == "mv":
            _, slot = op.arg
            identified = any(p.slot == slot for p in state.pieces)
            fields.update(slot=slot, trigger="target_empty" if slot in state.empty else
                          "target_identified" if identified else "target_unconfirmed")
            if state.page in ("GARDEN", "PREP_COLLAPSED"):
                fields["page"] = state.page
                if state.page == "GARDEN" and slot.startswith("F"):
                    fields["trigger"] = "garden_hidden"
            from .edge_board import BENCH_OVERLAY_PAGES, bench_overlay_move_issue
            if state.page == "RAIL_SHOP" and status == "unknown":
                from .edge_board import rail_move_issue
                if issue := rail_move_issue(op, before, state):
                    fields.update(trigger=issue[0], slot=issue[1], page=state.page)
            if state.page in BENCH_OVERLAY_PAGES:
                if status == "unknown":
                    if issue := bench_overlay_move_issue(op, before, state):
                        fields.update(trigger=issue[0], slot=issue[1], page=state.page)
                elif status == "candidate":
                    fields.update(trigger="overlay_verified", page=state.page)
        emit("recover_poll", tx=tx, op=op.code, polls=index + 1, status=status,
             elapsed_ms=round((monotonic() - start) * 1000), **fields)

    for index in range(wait.polls):
        check()
        sleep(wait.interval if index else wait.grace)
        check()
        obs = None
        try:
            if panel:
                current = game.read_investment_check()
            elif isinstance(game, ReceiptReader):
                obs = game.read_receipt(op, before)
                current = obs.snapshot
            else:
                current = game.read()
        except UnstableFrame as exc:
            if (exc.diagnosis == "move_black_market" and op.code == "mv"
                    and (recovery_stage is None or recovery_stage == before.get("stage"))
                    and not market_checked and hasattr(game, "dismiss_move_market")):
                market_checked = True
                game.dismiss_move_market(before, check, recovery_move=op.arg if recovery_stage else None)
            reward_frame = supply_frame = None
            progress("unstable")
            refusal_frames.clear()
            reforge_frames.clear()
            refresh_frames.clear()
            previous = None
            unchanged_auto = 0
            item_consumed_streak = 0
            move_streak = 0
            continue
        check()
        if supply and current.page == "BLACK_MARKET":
            supply_market = True
            if not market_checked and hasattr(game, "dismiss_supply_market"):
                market_checked = True
                game.dismiss_supply_market(supply, check)
            previous = supply_frame = None
            progress("unknown", current)
            continue
        if supply_market:
            # 仅对同局可追溯的单选补给跨节点核销，不能复用通用 pick 转场判据。
            key = supply.board_key(current)
            if key and obs and obs.frame_digest:
                if supply_frame and supply_frame[0] == key and supply_frame[1] != obs.frame_digest:
                    progress("verified", current)
                    emit("receipt", op="pick", status="verified", tx=tx, stage=current.stage,
                         page=current.page, polls=index + 1, trigger="supply_reward_pair",
                         elapsed_ms=round((monotonic() - start) * 1000), tier=3)
                    return "verified", current
                supply_frame = key, obs.frame_digest
                progress("candidate", current)
            else:
                supply_frame = None
                progress("unknown", current)
            continue
        if current.page == "BLACK_MARKET" and op.code == "pick" and not market_checked:
            from .investment import KINDS as INVESTMENT_KINDS
            if before.get("choice_kind") in INVESTMENT_KINDS and hasattr(game, "dismiss_investment_market"):
                market_checked = True
                game.dismiss_investment_market(before, check)
                reward_frame = None
                previous = None
                continue
            if before.get("choice_kind") == "遭遇节点" and hasattr(game, "dismiss_encounter_market"):
                market_checked = True
                game.dismiss_encounter_market(before, check)
                previous = None
                continue
        if (encounter_stage and current.page in ("BOARD", "SHOP", "PREP_COLLAPSED")
                and current.stage != encounter_stage):
            progress("unknown", current)
            previous = None
            continue
        observed = before | {"_selection": evidence} if isinstance(evidence, Selection) else before
        if op.code == "rf" and before.get("free_label"):
            from .receipt_reader import free_label_receipt
            outcome = "verified" if free_label_receipt(before, obs) else "unknown"
        elif current.page == "INVESTMENT_INFO":
            actual = (current.stage, current.hp, *current.investment_results)
            outcome = "verified" if panel == actual else "unknown"
        elif obs is not None and obs.unknown_fields and op.code in ("b", "rf") and before.get("page") == "SHOP":
            from .receipt_reader import verify_scoped_shop_receipt
            scoped = verify_scoped_shop_receipt(op, before, obs)
            outcome = scoped if scoped is not None else game.verify(op, observed, current)
        else:
            outcome = game.verify(op, observed, current)
        if rollback and outcome == "unknown" and _restored_underread(rollback, before, current):
            outcome = "verified"
        if precision_reward and outcome == "unknown":
            from .investment import precision_reward_matches
            if obs and obs.frame_digest and precision_reward_matches(precision_reward, current):
                key = (current.gold, current.hp, current.exp, current.tools, current.inventory, current.occupied)
                if reward_frame and reward_frame[0] == key and reward_frame[1] != obs.frame_digest:
                    progress("verified", current)
                    emit("receipt", op="pick", status="verified", tx=tx, stage=current.stage,
                         page=current.page, polls=index + 1, trigger="precision_reward_pair",
                         elapsed_ms=round((monotonic() - start) * 1000), tier=3)
                    return "verified", current
                reward_frame = (key, obs.frame_digest)
                progress("candidate", current)
                previous = None
                continue
        reward_frame = None
        bonus = ""
        if outcome == "unknown" and obs is not None and obs.frame_digest and op.code in ("xp", "rf"):
            from .receipt_reader import verify_reward_receipt
            archived = (archived_reward is not None and not obs.reward_notice
                        and current.facts() == archived_reward)
            proof = replace(obs, reward_notice="secondhand_market") if archived else obs
            if verify_reward_receipt(op, before, proof):
                bonus = "secondhand_market_recovered" if archived else obs.reward_notice
                outcome = "verified"
        if check_refresh and op.code == "rf" and recovery_stage is not None:
            from .receipt_reader import unchanged_paid_refresh
            if outcome == "unknown" and obs and unchanged_paid_refresh(before, obs):
                refresh_frames.add(obs.frame_digest)
                if len(refresh_frames) >= 4:
                    progress("no_effect", current)
                    emit("receipt", op="rf", tx=tx, status="no_effect", polls=index+1,
                         page=current.page, stage=current.stage, trigger="paid_refresh_unchanged",
                         elapsed_ms=round((monotonic()-start)*1000), tier=2)
                    return "no_effect", current
            else:
                refresh_frames.clear()
        if outcome in ("verified", "partial") and current.facts() == before:
            outcome = "unknown"
        other_slot = ""
        if op.code == "eq" and outcome == "unknown" and current is not None:
            other_slot = _equipment_elsewhere(op, before, current)
            if other_slot:
                outcome = "partial"
        if outcome == "partial" and op.code not in ("craft", "pick", "eq"):
            outcome = "unknown"
        if ((op.code in ("xp", "eq", "craft", "use") or (op.code == "pick" and recovery_stage is not None))
                and outcome == "unknown" and _auto_no_effect_unchanged(op, before, current)):
            unchanged_auto += 1
            # 短暂提示可能早于稳定窗口消失。只作归因，不代替库存、角色和时间核验。
            if obs and obs.equipment_refused and obs.frame_digest:
                refusal_frames.add(obs.frame_digest)
            if op.code == "use" and obs and obs.frame_digest:
                reforge_frames.add(obs.frame_digest)
            fast_auto = recovery_stage is not None or dispatch_reconcile
            min_polls = XP_NO_EFFECT_RECOVER_POLLS if fast_auto else XP_NO_EFFECT_LIVE_POLLS
            min_seconds = 0.0 if fast_auto or wait.interval == 0 else XP_NO_EFFECT_LIVE_SECONDS
            if (unchanged_auto >= min_polls and monotonic() - start >= min_seconds
                    and (op.code != "use" or len(reforge_frames) >= min_polls)):
                trigger = _auto_no_effect_trigger(op, before, current)
                if len(refusal_frames) >= 2 and isinstance(evidence, EquipAttempt):
                    evidence.refused = True
                    trigger = "eq_condition_refused"
                progress("no_effect", current)
                emit("receipt", op=op.code, tx=tx, status="no_effect", polls=index + 1, page=current.page,
                     stage=current.stage, elapsed_ms=round((monotonic() - start) * 1000), trigger=trigger, tier=2)
                return "no_effect", current
        else:
            unchanged_auto = 0
            refusal_frames.clear()
            reforge_frames.clear()
        if (recovery_stage is None and not item_inspected and outcome == "unknown"
                and isinstance(game, ItemReceiptCheck) and _item_inventory_consumed(op, before, current)):
            item_consumed_streak += 1
            needed_polls = min(3, wait.polls)
            if item_consumed_streak >= needed_polls:
                item_inspected = True
                inspected = game.inspect_item_receipt(op, before, check)
                if inspected is not None:
                    checked = game.verify(op, observed, inspected)
                    if checked == "verified" and inspected.facts() != before:
                        emit("receipt", op=op.code, tx=tx, status="verified", polls=index + 1,
                             page=inspected.page, stage=inspected.stage,
                             elapsed_ms=round((monotonic() - start) * 1000),
                             trigger="detail_panel_verified", tier=3)
                        return "verified", inspected
        else:
            item_consumed_streak = 0
        if (recovery_stage is None and not move_inspected and outcome == "unknown"
                and isinstance(game, MoveReceiptCheck) and _move_occupancy_matches(op, before, current)):
            move_streak += 1
            if move_streak >= min(3, wait.polls):
                move_inspected = True
                inspected = game.inspect_move_receipt(op, before, check)
                if inspected is not None:
                    checked = game.verify(op, observed, inspected)
                    if checked == "verified" and inspected.facts() != before:
                        emit("receipt", op=op.code, tx=tx, status="verified", polls=index + 1,
                             page=inspected.page, stage=inspected.stage,
                             elapsed_ms=round((monotonic() - start) * 1000),
                             trigger="detail_panel_move_verified", tier=3)
                        return "verified", inspected
        else:
            move_streak = 0
        progress("candidate" if outcome != "unknown" else "unknown", current)
        if obs is not None:
            from .observation import receipt_projection
            key = (outcome, receipt_projection(op, before, obs))
        else:
            key = (outcome, current)
        if op.code == "craft" and current.page == "INVENTORY_CRAFT":
            key = (*key, current.gold, current.recipes)
        if op.code == "rf" and before.get("free_label") and outcome == "verified":
            key = (*key, current.free_label, current.level, current.empty, current.shop, current.sold_out)
            if previous_special_frame == obs.frame_digest:
                continue
            previous_special_frame = obs.frame_digest
        if bonus:
            key = (*key, bonus, current.level, current.exp, current.capacity, current.xp_cost,
                   current.empty, current.pieces, obs.reward_bench)
            if previous_bonus_frame == obs.frame_digest:
                previous = None
            previous_bonus_frame = obs.frame_digest
        # 连续投资或原装备计数有冲突时，重复截图不能作为第二份证据。
        if outcome == "verified" and (
                (op.code == "pick" and dict(current.choice_counts).get("golden_menu") == 3)
                or (op.code == "eq" and any(p["slot"] == op.arg[-1] and p["gear"] is not None
                    and len(p.get("equipment", ())) > p["gear"] for p in before["pieces"]))):
            if not obs or not obs.frame_digest or obs.frame_digest == previous_special_frame:
                previous = None
                continue
            previous_special_frame = obs.frame_digest
            key = (*key, current.bag_space, current.capacity)
        if other_slot:
            key = (*key, other_slot)
        if outcome in ("verified", "no_effect", "partial") and previous == key:
            # 现场转场由本轮派发前后连续观察确认。重启后不能把另一个可辨认节点算作本次回执。
            if recovery_stage is not None and current.stage != recovery_stage:
                transition = op.code in ("pick", "fight", "skip")
                if not transition or (current.stage and not recovery_stage.startswith("choice/")
                                      and not current.stage.startswith("choice/")):
                    outcome = "unknown"
            extra = {"trigger": bonus} if bonus else {}
            if op.code == "rf" and before.get("free_label"):
                extra["trigger"] = "free_label_pair"
            if op.code == "eq":
                slot = op.arg[1]
                target = next((p for p in current.pieces if p.slot == slot), None)
                extra = dict(slot=slot, gear_before=next((p["gear"] for p in before["pieces"] if p["slot"] == slot), None),
                             gear_now=target.gear if target else None,
                             item_delta=current.inventory.count(op.arg[0]) - before["inventory"].count(op.arg[0]))
                if outcome == "partial":
                    extra["trigger"] = "eq_other_slot"
            emit("receipt", op=op.code, tx=tx, status=outcome, polls=index + 1, page=current.page,
                 stage=current.stage, elapsed_ms=round((monotonic() - start) * 1000), **extra, tier=2)
            return outcome, current
        previous = key
    fields = {"trigger": _xp_diagnostic(before, current)} if op.code == "xp" else {}
    emit("receipt", op=op.code, tx=tx, status="unknown", polls=wait.polls,
         page=current.page if current else "UNKNOWN", elapsed_ms=round((monotonic() - start) * 1000), **fields)
    if current is None:
        raise AdvisorError("未获取稳定回执，已保留交易锁")
    return "unknown", current


def _recovered_transfer(record, swap, state):
    """原角色详情有装备但图标计数缺失时，交叉核对中断前后两份实测占用及当前完整身份。"""
    if not swap or record.turn != swap["turn"] or record.before != swap["before"]:
        return False
    src, dst = swap["outgoing"], swap["spare"]
    old, seen = record.before, record.after
    if (record.action != {"mv": [src, dst]} or not seen or state.page != "BOARD"
            or old.get("page") != "BOARD" or state.stage != record.stage or state.move_refused
            or src not in state.empty or dst not in old["empty"] or not old["capacity"]
            or state.capacity != (old["capacity"][0] - 1, old["capacity"][1])):
        return False
    prior = next((p for p in old["pieces"] if p["slot"] == src), None)
    target = next((p for p in state.pieces if p.slot == dst), None)
    if (not prior or not target or prior["gear"] is not None or not prior.get("equipment")
            or prior.get("cost") is None or not prior.get("roles") or not prior.get("portrait")
            or target.gear != len(prior["equipment"]) or not target.gear
            or target.equipment and list(target.equipment) != prior["equipment"]):
        return False
    facts = state.facts()
    for k in ("stage", "gold", "level", "exp", "inventory", "tools", "bag_space"):
        if facts[k] is None or facts[k] != old.get(k) or facts[k] != seen.get(k):
            return False
    if any(facts[k] != seen.get(k) for k in ("page", "capacity", "occupied", "empty")):
        return False
    occupied = _occupancy(old["occupied"])
    if occupied.pop(src, None) != (prior["stars"], None) or dst in occupied:
        return False
    occupied[dst] = (prior["stars"], target.gear)
    expected = {p["slot"]: p for p in old["pieces"]}
    expected[dst] = dict(expected.pop(src), slot=dst, gear=target.gear, equipment=list(target.equipment))
    return (_occupancy(state.occupied) == occupied and len(expected) == len(state.pieces)
            and expected == {p["slot"]: p for p in facts["pieces"]})


def _recover_one(game: Backend, journal: Journal, match: str, check: Check, wait=Wait(), *, emit=silent) -> str:
    """只读新画面对账。不重放输入，不凭同一节点号认定为同一局。"""
    record = journal.pending()
    if record is None:
        return "clear"
    if record.match != match or record.status not in ("attempted", "unknown"):
        raise AdvisorError("未决记录与当前对局不符，无法自动恢复")
    code, arg = next(iter(record.action.items()))
    op = Op(code, tuple(arg) if isinstance(arg, list) else arg)
    panel = precision_reward = None
    if op.code == "pick" and record.status == "unknown" and isinstance(game, InvestmentCheck):
        from ..currency_wars_ui import INVESTMENT_CHOICES
        from .investment import expected_panel, precision_reward_baseline
        if record.before.get("choice_kind") in INVESTMENT_CHOICES and not journal.interrupted_swap():
            panel = expected_panel(journal.history(match, record.stage, all_stages=True), record)
            if not panel:
                precision_reward = precision_reward_baseline(journal, record)
    from .supply_receipt import expected_reward
    supply = expected_reward(journal, match, record.id, record.before, op)
    from .refresh_reward import archived_secondhand
    archived = archived_secondhand(journal, record) if op.code == "rf" else None
    check_refresh = False
    if (op.code == "rf" and record.status == "unknown" and record.after == record.before
            and not journal.interrupted_swap() and hasattr(journal, "load_run")):
        run = journal.load_run() or {}
        check_refresh = (run.get("match") == match and run.get("stage") == record.stage
                         and run.get("phase") == "playing")
    # 遭遇选择的交易节点可能只有 choice/...。若整局已记录战后新节点，
    # 不能把上一战的棋盘或其他节点当成本次选择的后继画面。
    encounter_stage = None
    if (op.code == "pick" and record.before.get("choice_kind") == "遭遇节点"
            and record.stage.startswith("choice/") and hasattr(journal, "load_run")):
        run = journal.load_run() or {}
        if (run.get("match") == match and run.get("phase") == "playing" and run.get("last_node")
                and run.get("stage") != run["last_node"]):
            encounter_stage = run.get("stage")
    outcome, current = _observe(game, op, record.before, check, wait, emit=emit, tx=record.id, supply=supply,
                                encounter_stage=encounter_stage,
                                rollback=_rollback_origin(journal, match, record.turn, op),
                                archived_reward=archived, check_refresh=check_refresh,
                                recovery_stage=record.stage, panel=panel, precision_reward=precision_reward)
    transfer = False
    if outcome == "unknown" and op.code == "mv" and _recovered_transfer(record, journal.interrupted_swap(), current):
        check()
        fresh = game.read()
        check()
        if fresh == current and _recovered_transfer(record, journal.interrupted_swap(), fresh):
            outcome, transfer = "verified", True
    if outcome != "unknown" or record.status == "attempted":
        reason = "recover:transfer" if transfer else "recover"
        if outcome == "no_effect" and check_refresh:
            reason = "paid_refresh_unchanged"
        elif outcome == "no_effect" and record.reason.startswith("dispatch:"):
            reason = "recover:" + record.reason[len("dispatch:"):]
        elif op.code == "eq" and outcome == "partial":
            other = _equipment_elsewhere(op, record.before, current)
            reason = f"recover:eq_other_slot:{other}" if other else "recover:eq_other_slot"
        journal.transition(record.id, outcome, after=current.facts(), reason=reason)
    return outcome


def _swap_second(journal, swap, target_prefix):
    """只关联同轮、首步已核实且前后画面衔接的换人第二步。"""
    src, dst, spare = swap["incoming"], swap["outgoing"], swap["spare"]
    if not (src.startswith("B") and dst.startswith(target_prefix) and spare.startswith("B") and src != spare):
        return None
    records = journal.history(swap["match"], swap["stage"])
    if len(records) < 2:
        return None
    first, second = records[-2:]
    if (first.turn == second.turn == swap["turn"] and first.status == "verified"
            and first.action == {"mv": [dst, spare]} and first.before == swap["before"]
            and second.action == {"mv": [src, dst]} and first.after == second.before):
        return second
    return None


def _back_swap_second(journal, swap):
    return _swap_second(journal, swap, "R")


def _front_swap_second(journal, swap):
    return _swap_second(journal, swap, "F")


def _equipment_move(journal, pending):
    """只有紧邻的已核实上场才能证明后台肖像摘要来自哪个备席。"""
    if pending.before.get("page") != "BOARD" or "eq" not in pending.action:
        return None
    history = journal.history(pending.match, pending.stage)
    if len(history) < 2 or history[-1] != pending:
        return None
    move = history[-2]
    if (move.status != "verified" or move.turn != pending.turn or move.after != pending.before
            or "mv" not in move.action):
        return None
    source, target = move.action["mv"]
    if not (source.startswith("B") and target.startswith("R") and pending.action["eq"][-1] == target
            and target in move.before["empty"] and source in pending.before["empty"]):
        return None
    old = next((p for p in move.before["pieces"] if p["slot"] == source), None)
    if old and old.get("portrait") and dict(old, slot=target, sale=None) in pending.before["pieces"]:
        return source, target
    return None


def recover(game: Backend, journal: Journal, match: str, check: Check, wait=Wait(), *,
            confirmed_no_effect: int | None = None, emit=silent) -> str:
    """换人中断后仅在整盘站位已复原或已完成时解除意图，半完成须人工核对。"""
    swap = journal.interrupted_swap()
    if swap and swap["match"] != match:
        raise AdvisorError("待核对的换人属于其他对局")
    pending = journal.pending()
    if pending and pending.match != match:
        raise AdvisorError("未决记录与当前对局不符，无法自动恢复")
    if swap and not pending and confirmed_no_effect is None:
        # 旧进程可能在第一步预检驳回后退出。只认同一意图的最后一笔未派发记录。
        records = journal.history(match, swap["stage"])
        last = records[-1] if records else None
        if (last and last.turn == swap["turn"] and last.status == "rejected" and last.reason == "precondition"
                and last.before == swap["before"] and last.action == {"mv": [swap["outgoing"], swap["spare"]]}):
            check()
            journal.end_swap()
            return "no_effect"
    if isinstance(game, Restoration) and (pending or swap):
        # 补偿已派发后重启时，目标是原始场上格。保留原格肖像和装备详情做参照。
        compensating = (pending and swap and pending.turn == swap["turn"]
                        and pending.action == {"mv": [swap["spare"], swap["outgoing"]]})
        game.restore(pending.before if pending and not compensating else swap["before"])
        # 仅在叠层使用原后台位置校正透视。普通战备页仍按首步完成后的卡位区分同名卡。
        if pending and swap and isinstance(game, RailRestoration) and _back_swap_second(journal, swap) == pending:
            game.restore_rail(swap["before"])
        if (pending and not swap and pending.status == "unknown" and pending.before.get("page") == "BOARD"
                and pending.after and pending.after.get("page") == "GARDEN"
                and pending.after.get("stage") == pending.stage and "mv" in pending.action
                and isinstance(game, GardenRestoration)):
            src, dst = pending.action["mv"]
            if src.startswith("B") and dst.startswith("F"):
                game.restore_garden(dst)
    if confirmed_no_effect is not None:
        if (pending is None or pending.id != confirmed_no_effect or pending.match != match
                or pending.status not in ("unknown", "attempted")):
            raise AdvisorError("人工确认的交易编号或对局不匹配")
        # 人工核对也不能跳过原盘面比对。只能处理明确指定的一笔，绝不自动补点。
        move = _equipment_move(journal, pending) if not swap and isinstance(game, EquipmentCheck) else None
        is_xp = "xp" in pending.action
        for _ in range(2):
            check()
            current = game.read_equipment_check(pending.before, *move) if move else game.read()
            facts = current.facts()
            if is_xp:
                if not _xp_unchanged(pending.before, current):
                    missing = object()
                    changed = sorted(k for k in ("stage", "page", "gold", "level", "exp", "xp_cost", "capacity")
                                     if facts.get(k, missing) != pending.before.get(k, missing))
                    raise AdvisorError("当前盘面与交易前不同，不能确认未生效（差异字段：" + "、".join(changed) + "）")
            elif facts != pending.before:
                # 仅报告已知字段名，不输出肖像、装备或账本内容。
                missing = object()
                changed = sorted(k for k in Snapshot.__dataclass_fields__
                                 if facts.get(k, missing) != pending.before.get(k, missing))
                raise AdvisorError("当前盘面与交易前不同，不能确认未生效（差异字段：" + "、".join(changed) + "）")
            sleep(wait.interval)
        check()
        journal.transition(pending.id, "no_effect", after=pending.before, reason="operator_confirmed")
        status = "no_effect"
    else:
        status = _recover_one(game, journal, match, check, wait, emit=emit)
    if not swap or status == "unknown":
        return status
    # 第二步核销后可能在解除换人锁前重启。用已验证的新格位建立肖像索引，
    # 仍须重新读取两帧，并与原始换人意图逐格比对。
    if isinstance(game, Restoration) and swap["before"].get("page") == "BOARD":
        second = _back_swap_second(journal, swap) or _front_swap_second(journal, swap)
        if (second and second.status == "verified" and second.after
                and second.after.get("page") == "BOARD" and second.after.get("stage") == swap["stage"]):
            # 局部移动回执可缺少未动格。只补其未变占用对应的肖像参照，
            # 不把参照当作当前识别结果，也不向账本回填旧卡。
            refs = {p["slot"]: p for p in second.after["pieces"]}
            prior = _occupancy(second.before.get("occupied"))
            now = _occupancy(second.after.get("occupied"))
            for piece in second.before["pieces"]:
                key = piece["slot"]
                if (key not in second.action["mv"] and key not in refs and piece.get("portrait")
                        and key in prior and prior[key] == now.get(key) == (piece["stars"], piece["gear"])):
                    refs[key] = piece
            game.restore(dict(second.after, pieces=list(refs.values())))
    check()
    state = game.read()
    check()
    from .edge_board import BENCH_OVERLAY_PAGES, BENCH_OVERLAY_SPECS
    if state.page == "RAIL_SHOP" or state.page in BENCH_OVERLAY_PAGES:
        # 不从遮挡区推算人数。只接受已连续核实的第二步原始回执，且当前可见区仍完全一致。
        if state.page == "RAIL_SHOP":
            second = _back_swap_second(journal, swap)
        elif BENCH_OVERLAY_SPECS[state.page][2] == ("F",):
            second = _front_swap_second(journal, swap)
        else:
            second = _front_swap_second(journal, swap) or _back_swap_second(journal, swap)
        if (not second or second.status != "verified" or second.after != state.facts()
                or state.stage != swap["stage"] or state != game.read()):
            return "unknown"
        check()
        journal.end_swap()
        return "verified"
    from .adapter import _same_snapshot
    if (state.stage != swap["stage"] or state.page != swap["before"]["page"] or not state.capacity
            or list(state.capacity) != swap["before"]["capacity"] or not _same_snapshot(state, game.read())):
        return "unknown"
    check()
    positions = {p["slot"]: (p["name"], p["stars"]) for p in swap["before"]["pieces"]}
    actual = {p.slot: (p.name, p.stars) for p in state.pieces}
    if positions == actual and swap["spare"] in state.empty:
        journal.end_swap()
        return "no_effect"
    positions[swap["spare"]] = positions.pop(swap["outgoing"])
    positions[swap["outgoing"]] = positions.pop(swap["incoming"])
    if positions == actual and swap["incoming"] in state.empty:
        journal.end_swap()
        return "verified"
    for slot in sorted(positions.keys() | actual.keys()):
        if positions.get(slot) != actual.get(slot):
            emit("replan", stage=state.stage, page=state.page, slot=slot,
                 trigger="swap_identity_missing" if slot not in actual else "swap_identity_conflict")
    return "unknown"


def record_rejection(journal, match, state, turn, error):
    if error.reason not in ("illegal_move", "target_occupied"):
        return
    if error.operation is not None:
        tx = journal.plan(match, state.stage, turn, error.operation.wire(), state.facts())
        journal.transition(tx, "rejected", reason=error.reason)


def _same_card_map(left, right):
    """按槽位比对卡片身份（名字、星级、费用、角色、肖像），忽略随槽位抖动的装备图标计数与派生列表。"""
    a, b = {p["slot"]: p for p in left}, {p["slot"]: p for p in right}
    if len(left) != len(a) or len(right) != len(b) or a.keys() != b.keys():
        return False
    fields = (("name", "stars", "cost", "roles", "sale"))
    for slot, pa in a.items():
        pb = b[slot]
        if any(pa.get(k) != pb.get(k) for k in fields):
            return False
        la, lb = pa.get("portrait"), pb.get("portrait")
        if la or lb:
            if not la or not lb:
                return False
            try:
                if (int(la, 16) ^ int(lb, 16)).bit_count() > 24:
                    return False
            except ValueError:
                if la != lb:
                    return False
    return True


def _same_board_facts(left, right):
    if left == right:
        return True
    keys = (left.keys() | right.keys()) - {"pieces"}
    if any(left.get(k) != right.get(k) for k in keys):
        return False
    return _same_card_map(left.get("pieces", ()), right.get("pieces", ()))


def _matches_swap_receipt(first, current, intent):
    if _same_board_facts(current, first.after):
        return True
    # 旧版对账可能已核实第一步的移动，但漏记了待上场卡或未移动的原位后台卡。
    # 当前整盘已逐卡对上原换人意图。仅允许旧回执漏记这些原位未变卡，其余字段须完全一致。
    if first.reason != "recover" or current["page"] != "BOARD":
        return False
    zones = {"front": "F", "back": "R", "bench": "B"}
    for state in (first.before, current):
        occupied = state.get("occupied") or ()
        cards = {p["slot"]: (p["stars"], p["gear"]) for p in state["pieces"]}
        if len(occupied) != len(cards) or cards != {
                f"{zones.get(zone, '')}{index}": (stars, gear) for zone, index, stars, gear in occupied}:
            return False
    after_slots = {p["slot"] for p in first.after.get("pieces", ())}
    spare = intent["spare"]
    if spare not in after_slots:
        return False
    current_by_slot = {p["slot"]: p for p in current["pieces"]}
    before_by_slot = {p["slot"]: p for p in first.before["pieces"]}
    omitted = current_by_slot.keys() - after_slots
    if not omitted or omitted & {intent["outgoing"], spare}:
        return False
    for slot in omitted:
        card = current_by_slot[slot]
        if (slot in current["empty"] or card != before_by_slot.get(slot)
                or not card.get("portrait") or card["gear"] is None):
            return False
        if not ((slot == intent["incoming"] and slot.startswith("B")) or slot.startswith("R")):
            return False
    return first.after == dict(current, pieces=[p for p in current["pieces"] if p["slot"] in after_slots])


def _same_withdrawn_card(old, moved):
    """仅允许已经由详情和备席双重确认的件数修正，其余身份字段严格一致。"""
    from .backend import field_underread
    if moved is None:
        return False
    if (old.slot.startswith(("F", "R")) and old.portrait
            and (moved.slot.startswith("B") or moved.slot == old.slot)
            and field_underread(old.gear, old.equipment, moved.gear)):
        moved = replace(moved, gear=old.gear)
    return replace(moved, slot=old.slot) == old


def _rollback_origin(journal, match, turn, op):
    if op.code != "mv" or not op.arg[0].startswith("B"):
        return None
    intent = journal.interrupted_swap()
    if (not intent or intent["match"] != match or intent["turn"] != turn
            or tuple(op.arg) != (intent["spare"], intent["outgoing"])):
        return None
    return intent


def _restored_underread(intent, before, current):
    """仅补偿原换人时允许复现原场上漏计，要求全盘复原且具名装备未变。"""
    from .backend import field_underread
    original = intent["before"]
    dst, src = intent["outgoing"], intent["spare"]
    old = next((p for p in original["pieces"] if p["slot"] == dst), None)
    bench = next((p for p in before["pieces"] if p["slot"] == src), None)
    target = next((p for p in current.pieces if p.slot == dst), None)
    if (not old or not bench or not target or current.move_refused or current.page != "BOARD"
            or current.stage != intent["stage"] or not original.get("occupied")
            or src not in current.empty or dst not in before["empty"] or not old.get("portrait")
            or not field_underread(old["gear"], old.get("equipment"), bench["gear"])
            or target.gear != old["gear"] or list(target.equipment) != old["equipment"]
            or bench.get("equipment") != old["equipment"]
            or not _same_card_map([old], [dict(bench, slot=dst)])):
        return False
    facts = current.facts()
    return (all(facts[k] == original[k] for k in
                ("gold", "level", "exp", "capacity", "inventory", "tools", "bag_space", "occupied", "empty"))
            and _same_card_map(facts["pieces"], original["pieces"]))


class Executor:
    def __init__(self, game: Backend, journal: Journal, match: str, check: Check, *,
                 wait=Wait(), emit=lambda *a, **kw: None, remaining=None,
                 step_reserve: float = 0.0):
        if not match:
            raise AdvisorError("缺少对局标识")
        self.game, self.journal, self.match = game, journal, match
        self.check, self.wait, self.emit = check, wait, emit
        self.remaining, self.step_reserve = remaining, step_reserve

    def _step(self, op, before, turn, budget, reserve):
        self.check()
        facts = before.facts()
        start = monotonic()
        tx = self.journal.plan(self.match, before.stage, turn, op.wire(), facts)

        self.emit("action", op=op.code, status="planned", tx=tx, turn=turn,
                  stage=before.stage, page=before.page)

        def mark(status, state=None, reason=""):
            self.journal.transition(tx, status, after=state.facts() if state else None, reason=reason)
            self.emit("action", op=op.code, status=status, tx=tx, turn=turn,
                      stage=before.stage, page=state.page if state else before.page,
                      elapsed_ms=round((monotonic() - start) * 1000), trigger=reason)

        try:
            fresh = read_before_input(self.game, self.check, self.wait)
            from .adapter import _same_snapshot
            if not _same_snapshot(fresh, before):
                changed = [f.name for f in fields(before) if f.compare
                           and getattr(before, f.name) != getattr(fresh, f.name)]
                self.emit("preflight_changed", op=op.code, tx=tx, page=fresh.page, stage=fresh.stage,
                          diagnosis="changed_" + "_".join(changed))
                # 只交还同节点、尚未派发的计划。延迟出现的事件需由主循环重新观察和决策。
                swap = self.journal.interrupted_swap()
                if not swap and op == Op("pick", 1) and before.page == "TEA":
                    from .edge_tea import dialogue_only_changed
                    if dialogue_only_changed(before, fresh):
                        raise ViewChanged("茶歇对白已变化，未发送点击，重新观察")
                # 仅第一步尚未派发时可以放弃意图。第二步或补偿的预检失败必须保留锁。
                first_move = (swap and swap["match"] == self.match and swap["turn"] == turn
                              and swap["before"] == facts and op == Op("mv", (swap["outgoing"], swap["spare"])))
                if (before.page == "BOARD" and before.stage and fresh.stage == before.stage
                        and (not swap or first_move)
                        and ((op.code in ("eq", "craft", "fight", "s", "mv") and fresh.page == "BOARD")
                             or (op.code == "fight" and fresh.page == "HACK"
                                 and fresh.choices and "pick" in fresh.allowed))):
                    raise ViewChanged("输入前同节点画面变化，需重新规划")
                if op.code == "mv" and op.arg[1] in {p.slot for p in fresh.pieces}:
                    raise InvalidPlan("mv", "target_occupied", op)
                raise StalePlan("输入前盘面已变化")
            self.check()
            validate(Advice(budget, reserve, (op,)), before,
                     History.read(self.journal.history(self.match, before.stage)))
        except BaseException as error:
            reason = (error.reason if isinstance(error, InvalidPlan)
                      else "timeout" if isinstance(error, LeaseTimeout)
                      else "precondition")
            mark("rejected", reason=reason)
            raise
        mark("attempted")
        try:
            self.check()
        except BaseException:
            mark("rejected", reason="control")
            raise
        try:
            evidence = self.game.dispatch(op, before, self.check)
        except NotSent as exc:
            mark("rejected", reason="not_sent")
            if isinstance(exc, DispatchChanged) and not self.journal.interrupted_swap():
                raise ViewChanged("派发前画面已变化，重新规划") from exc
            raise
        except DispatchTimeout as error:
            substage = error.stage
            diag = error.diagnostic
            dispatch_reason = f"dispatch:{substage}:{diag}" if diag else f"dispatch:{substage}"
            self.emit("dispatch_timeout", op=op.code, tx=tx, turn=turn,
                      stage=before.stage, page=before.page, substage=substage, trigger=diag or substage)
            if op.code != "craft" or substage not in ("craft_drag_prompt", "craft_confirm_produce", "craft_equip_drag"):
                mark("unknown", reason=dispatch_reason)
                raise
            bounded = Wait(grace=min(self.wait.grace, 0.2), interval=self.wait.interval,
                           polls=min(self.wait.polls, 6))
            try:
                status, state = _observe(self.game, op, facts, self.check, bounded, None,
                                         emit=self.emit, tx=tx, dispatch_reconcile=True)
            except BaseException:
                mark("unknown", reason=dispatch_reason)
                raise
            if status == "unknown":
                mark("unknown", state, reason=dispatch_reason)
                raise AdvisorError(
                    f"动作回执不明，已锁定输入，请先对账（交易 {tx}，动作 {op.code}，阶段 {substage}，最后页面 {state.page}）"
                )
            if status == "no_effect":
                detail = diag or _auto_no_effect_trigger(op, facts, state) or "no_effect"
                reason = f"{substage}:{detail}"
            elif status == "partial":
                reason = f"{substage}:partial"
            else:
                reason = ""
            mark(status, state, reason)
            if status == "verified" and hasattr(self.game, "commit_verified"):
                self.game.commit_verified(op)
            return Result(status, state, price(op, before) if status == "verified" else 0)
        except BaseException:
            mark("unknown", reason="dispatch")
            raise
        try:
            from .supply_receipt import expected_reward
            supply = expected_reward(self.journal, self.match, tx, facts, op)
            status, state = _observe(self.game, op, facts, self.check, self.wait, evidence, emit=self.emit, tx=tx,
                                     supply=supply, rollback=_rollback_origin(self.journal, self.match, turn, op))
        except BaseException:
            mark("unknown", reason="observation")
            raise
        refused = op.code == "mv" and status == "no_effect" and state.move_refused
        reason = "illegal_move" if refused else ""
        if (status == "verified" and op.code in ("xp", "rf") and state.gold is not None
                and before.gold is not None and before.gold - state.gold != price(op, before)):
            reason = "reward_reconciled"
        if op.code in ("xp", "eq", "craft", "use") and status == "no_effect" and _auto_no_effect_unchanged(op, facts, state):
            reason = _auto_no_effect_trigger(op, facts, state)
        if status == "verified" and isinstance(evidence, Selection):
            reason = "selection_confirmed"
        if status == "no_effect" and isinstance(evidence, EquipAttempt) and evidence.refused:
            reason = "eq_condition_refused"
        if op.code == "eq" and status == "partial":
            other = _equipment_elsewhere(op, facts, state)
            reason = f"eq_other_slot:{other}" if other else "eq_other_slot"
        mark(status, state, reason)
        if status == "verified" and hasattr(self.game, "commit_verified"):
            self.game.commit_verified(op)
        if status == "unknown":
            raise AdvisorError(f"动作回执不明，已锁定输入，请先对账（交易 {tx}，动作 {op.code}，最后页面 {state.page}）")
        return Result(status, state, price(op, before) if status == "verified" else 0)

    def restore_swap(self):
        """仅整局续跑可补偿已确认的第一步。第二步或补偿曾派发时绝不重做。"""
        intent = self.journal.interrupted_swap()

        def blocked(reason, reference=None, observed=None):
            changed = []
            if reference and observed:
                changed = sorted(k for k in reference.keys() | observed.keys()
                                 if k != "pieces" and reference.get(k) != observed.get(k))
                if not _same_card_map(reference.get("pieces", ()), observed.get("pieces", ())):
                    changed.append("pieces")
            self.emit("swap_recovery", status="blocked", stage=(intent or {}).get("stage"),
                      trigger=reason, diagnosis="changed_" + "_".join(changed) if changed else reason)
            return "unknown"

        if not intent or self.journal.pending() or intent["match"] != self.match:
            return blocked("intent")
        records = [r for r in self.journal.history(self.match, intent["stage"]) if r.turn == intent["turn"]]
        spare, outgoing = intent["spare"], intent["outgoing"]
        first = next((r for r in records if r.before == intent["before"]
                      and r.action == {"mv": [outgoing, spare]} and r.status == "verified"), None)
        if not first or any(r.id > first.id and r.status != "rejected" for r in records):
            return blocked("history")
        self.check()
        state = self.game.read()
        original = intent["before"]
        if (state.stage != intent["stage"] or state.page != original["page"]
                or outgoing not in state.empty or not state.capacity or not original["capacity"]
                or state.capacity != (original["capacity"][0] - 1, original["capacity"][1])
                or state.gold != original["gold"] or state.move_refused):
            return blocked("board", first.after, state.facts())
        expected = {p["slot"]: p for p in original["pieces"]}
        if outgoing not in expected or intent["incoming"] not in expected or spare in expected:
            return blocked("slots")
        positions = dict(expected)
        positions[spare] = dict(positions.pop(outgoing), slot=spare)
        current = state.facts()
        if first.reason == "recover:transfer":
            # 仅接受刚才已核实的原位→备席快照（忽略跨槽位装备图标计数抖动）；补偿输入仍由原有整局恢复入口授权。
            confirmed = next((p for p in first.after["pieces"] if p["slot"] == spare), None)
            if not confirmed or not _same_board_facts(current, first.after):
                return blocked("transfer", first.after, current)
            positions[spare] = confirmed
        if (len(positions) != len(current["pieces"])
                or not _same_card_map(positions.values(), current["pieces"])
                or not _matches_swap_receipt(first, current, intent)):
            return blocked("receipt", first.after, current)
        rollback = self._step(Op("mv", (spare, outgoing)), state, intent["turn"], 0, 0)
        restored = rollback.state.facts()
        if (rollback.status != "verified" or restored["capacity"] != original["capacity"]
                or not _same_card_map(restored["pieces"], expected.values())
                or spare not in rollback.state.empty):
            return blocked("rollback", original, restored)
        self.journal.end_swap()
        return "rolled_back"

    def _swap(self, op, state, turn, budget, reserve):
        incoming, outgoing = op.arg
        spare = min(s for s in state.empty if s.startswith("B"))
        self.journal.begin_swap(dict(match=self.match, stage=state.stage, turn=turn,
                                     before=state.facts(), incoming=incoming, outgoing=outgoing, spare=spare))
        try:
            first = self._step(Op("mv", (outgoing, spare)), state, turn, budget, reserve)
        except (NotSent, InvalidPlan, StalePlan, UnstableFrame, LeaseTimeout):
            if not self.journal.pending():
                self.journal.end_swap()
            raise
        if first.status != "verified":
            self.journal.end_swap()
            return first
        units = {p.slot: p for p in state.pieces}
        interim = {p.slot: p for p in first.state.pieces}
        moved = interim.get(spare)
        if (interim.get(incoming) != units[incoming] or not _same_withdrawn_card(units[outgoing], moved)
                or outgoing not in first.state.empty):
            raise AdvisorError("换人第一步后目标发生变化，等待对账")
        try:
            second = self._step(Op("mv", (incoming, outgoing)), first.state, turn, budget, reserve)
        except (NotSent, InvalidPlan):
            second = Result("no_effect", self.game.read())
        if second.status == "verified":
            self.journal.end_swap()
            return second
        # 只允许明确未生效、原位仍为空、临时角色仍为同一张时回滚。
        if second.state.move_refused:
            for _ in range(self.wait.polls):
                self.check()
                sleep(self.wait.interval)
                fresh = self.game.read()
                if not fresh.move_refused:
                    second = Result("no_effect", fresh)
                    break
        if second.state != first.state:
            raise AdvisorError("换人后盘面不稳定，已停止回滚")
        rollback = self._step(Op("mv", (spare, outgoing)), second.state, turn, budget, reserve)
        restored = {p.slot: p for p in rollback.state.pieces}
        if (rollback.status != "verified" or rollback.state.capacity != state.capacity
                or len(restored) != len(rollback.state.pieces) or restored.keys() != units.keys()
                or any(restored[k] != u for k, u in units.items() if k != outgoing)
                or not _same_withdrawn_card(units[outgoing], restored[outgoing])
                or spare not in rollback.state.empty):
            raise AdvisorError("换人回滚未完成，已停止执行")
        self.journal.end_swap()
        return Result("rolled_back", rollback.state)

    def _halo_round(self, state, turn):
        original = state
        for side in ("left", "right"):
            if (side not in state.rerolls or state.stage != original.stage
                    or state.halo_target != original.halo_target
                    or state.gold != original.gold or state.choices[-1] != original.choices[-1]):
                return Result("replan", state)
            step = self._step(Op("reroll", side), state, turn, 0, 0)
            if step.status != "verified":
                return step
            state = step.state
        return step

    def run(self, plan: Advice, before: Snapshot, turn: int, *, physical=None, single_step=False) -> Result:
        if self.journal.pending() or self.journal.interrupted_swap():
            raise AdvisorError("存在未决操作，请先对账")
        if not before.stage:
            raise AdvisorError("无法确认节点，禁止执行")
        records = self.journal.history(self.match, before.stage)
        if any(r.turn == turn for r in records):
            raise StalePlan("此回合已经处理")
        if any(r.status in ("rejected", "no_effect") and r.reason in ("illegal_move", "target_occupied")
               and r.before == before.facts() and r.action in [o.wire() for o in plan.ops] for r in records):
            raise StalePlan("同一盘面已驳回该动作")
        try:
            expected = validate(plan, before, History.read(records))
        except InvalidPlan as error:
            record_rejection(self.journal, self.match, before, turn, error)
            raise
        if single_step:
            from .step import validate as validate_step
            validate_step(plan)
        if not plan.ops or (plan.ops[0].code == "skip" and not getattr(self.game, "dispatch_skip", False)):
            return Result("skipped", before)
        state, spent, executed = physical or before, 0, 0
        for idx, (op, targets) in enumerate(zip(plan.ops, expected, strict=True)):
            remaining_ops = plan.ops[idx + 1:]
            if state.stage != before.stage:
                raise StalePlan("节点已变化")
            if isinstance(self.game, MultiView):
                state = self.game.focus(op, state, self.check)
                self.check()
                if state.stage != before.stage or op.code not in state.allowed:
                    return Result("replan", state, spent, "focus_changed", op)
            # 早前动作可能引起自动升星、位置或商品变化。不得把原指令绑定到新角色。
            actual = {p.slot: (p.name, p.stars) for p in state.pieces}
            if any(actual.get(pos) != identity for pos, identity in targets.items()):
                if op.code == "mv" and op.arg[1] in actual:
                    error = InvalidPlan("mv", "target_occupied", op)
                    record_rejection(self.journal, self.match, state, turn, error)
                return Result("replan", state, spent, "target_changed", op)
            if op.code == "b":
                def selected(s):
                    return next((c for c in s.shop or () if c.column == op.arg), None)
                if selected(state) != selected(before):
                    return Result("replan", state, spent, "shop_changed", op)
            if state.page == "HALO" and op == Op("reroll", "all"):
                return self._halo_round(state, turn)
            count = op.arg[0] if op.code == "rf" else 64 if op.code == "xp" else 1
            for _ in range(count):
                if op.code == "rf" and (state.refresh_cost != before.refresh_cost
                                        or state.free_label != before.free_label):
                    return Result("replan", state, spent, "refresh_state_changed", op)
                if op.code == "rf" and any(c.name in op.arg[1:] or mergeable(state.pieces, c)
                                           or (idx == 0 and mergeable(before.pieces, c))
                                           for c in state.shop or ()):
                    return Result("replan", state, spent, "refresh_target_visible", op)
                cost = price(op, state)
                if cost and (spent + cost > plan.spend_limit or state.gold is None
                             or state.gold - cost < plan.reserve):
                    return Result("replan" if op.code == "rf" else "budget", state, spent, "budget", op)
                if op.code == "swap":
                    try:
                        validate(Advice(plan.spend_limit - spent, plan.reserve, (op,)), state,
                                 History.read(self.journal.history(self.match, state.stage)))
                    except InvalidPlan as error:
                        record_rejection(self.journal, self.match, state, turn, error)
                        return Result("replan", state, spent, "swap_invalid", op)
                fn = self._swap if op.code == "swap" else self._step
                reserve = max(self.step_reserve, 50.0) if (self.step_reserve > 0 and op.code == "swap") else self.step_reserve
                if executed > 0 and self.remaining is not None and self.remaining() < reserve:
                    self.emit("replan", op=op.code, stage=state.stage, page=state.page, trigger="lease_budget")
                    return Result("replan", state, spent, "lease_budget", op)
                prev_state = state
                try:
                    step = fn(op, state, turn, plan.spend_limit - spent, plan.reserve)
                except LeaseTimeout:
                    if executed > 0 and not self.journal.pending() and not self.journal.interrupted_swap():
                        self.emit("replan", op=op.code, stage=state.stage, page=state.page, trigger="lease_timeout")
                        return Result("replan", state, spent, "lease_timeout", op)
                    raise
                state, spent = step.state, spent + step.spent
                if single_step or step.status != "verified":
                    if not single_step and remaining_ops and step.status in ("partial", "no_effect"):
                        return Result(step.status, state, spent, step.status, op)
                    return Result(step.status, state, spent)
                executed += 1
                from .edge_board import BENCH_OVERLAY_PAGES
                if op.code in ("b", "mv", "swap") and (state.page in ("RAIL_SHOP", "CHOICE") or state.page in BENCH_OVERLAY_PAGES):
                    # 不在叠层上继续原备战计划。交还整局调度重新观察页面。
                    return Result("replan", state, spent, "overlay", op)
                if (op.code in ("xp", "rf") and prev_state.gold is not None and state.gold is not None
                        and prev_state.gold - state.gold != step.spent):
                    # 支出按报价计。奖励入账后不得按旧预算连续买经验或刷新。
                    self.emit("replan", op=op.code, stage=state.stage, page=state.page, trigger="reward_reconciled")
                    return Result("replan", state, spent, "reward_reconciled", op)
                if op.code in ("b", "rf") and not state.allowed:
                    # 局部回执快照不含完整可操作权限，交还整局调度重新取全量决策快照。
                    return Result("replan", state, spent, "partial_view", op)
                # 终战单买后留在商店取新盘，避免收起后只剩棋盘权限。保留已授权的
                # 连续购买、升级和刷新；若计划以出战收尾，先让顾问看到购后的对子。
                if (op.code == "b" and isinstance(self.game, MultiView) and state.page == "SHOP"
                        and state.stage == "3-7" and state.gold and state.gold > 0
                        and (not remaining_ops or (remaining_ops[-1].code == "fight"
                             and not any(o.code in ("b", "xp") for o in remaining_ops)))):
                    return Result("replan", state, spent, "terminal_buy", op)
                if op.code == "b" and any(o.code == "fight" for o in remaining_ops):
                    bought_card = next((c for c in (prev_state.shop or ()) if c.column == op.arg), None)
                    merged = (
                        (bought_card is not None and mergeable(prev_state.pieces, bought_card))
                        or any(
                            p.stars > old.stars
                            for p in state.pieces
                            for old in prev_state.pieces
                            if (p.slot, p.name) == (old.slot, old.name)
                        )
                    )
                    if merged:
                        self.emit("replan", op="b", stage=state.stage, page=state.page, trigger="unit_merged")
                        return Result("replan", state, spent, "unit_merged", op)
                if op.code in ("pick", "fight", "skip", "reroll"):
                    return Result("verified", state, spent)
                if state.stage != before.stage or before.page == "BENCH_FULL":
                    return Result("replan", state, spent, "stage_or_bench_changed", op)
                if op.code == "rf":
                    if (state.refresh_cost != prev_state.refresh_cost or state.free_label != prev_state.free_label
                            or state.level != prev_state.level
                            or state.capacity != prev_state.capacity or state.empty != prev_state.empty
                            or state.exp != prev_state.exp or state.choices):
                        return Result("replan", state, spent, "refresh_state_changed", op)
                    if ("rf" not in state.allowed or (spent and spent >= plan.spend_limit)
                            or (step.spent and state.gold is not None and state.gold <= plan.reserve)
                            or any(p.stars > old.stars for p in state.pieces for old in before.pieces
                                   if (p.slot, p.name) == (old.slot, old.name))):
                        return Result("replan", state, spent, "refresh_limit", op)
                if (isinstance(self.game, MultiView) and not single_step and state.page == "BOARD"
                        and any(o.code == "fight" for o in remaining_ops)
                        and ((op.code == "xp" and state.level == op.arg)
                             or (op.code == "s" and not any(k.startswith("B") for k in prev_state.empty)
                                 and any(k.startswith("B") for k in state.empty)))):
                    # 完成升级或腾出首个空位后，旧出战后缀失效；不能重放前缀。
                    return Result("replan", state, spent, "shop_reassess", op)
                if op.code == "xp" and state.level is not None and state.level >= op.arg:
                    if (any(o.code == "fight" for o in remaining_ops)
                            and not any(o.code in ("mv", "swap") for o in remaining_ops)
                            and (not state.capacity or state.capacity[0] < state.capacity[1]
                                 or (before.capacity and state.capacity[1] > before.capacity[1]))):
                        self.emit("replan", op="xp", stage=state.stage, page=state.page, trigger="capacity_increased")
                        return Result("replan", state, spent, "capacity_increased", op)
                    break
            else:
                if op.code in ("xp", "rf"):
                    return Result("replan", state, spent, "batch_finished", op)
        return Result("verified", state, spent)
