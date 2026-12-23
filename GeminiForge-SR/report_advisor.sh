#!/bin/bash
# Print the M4 acceptance report: calls, latency, fallback rate (plan §5 M4-2).
# P1-B (§7) adds equip mode requested/effective, per-intent breakdown including
# opening_goal/unclassified, explicit hold / no_candidate / invalid counters,
# per-node counts + p50/p95 ms, oscillation count and equip receipt gaps.
# Older advisor_stats.json files render missing fields as n/a / uncovered.
#
#   ./report_advisor.sh                  read the default stats file
#   ./report_advisor.sh /path/to/x.json  read a specific one
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATS="${1:-${HOME}/Library/Application Support/GeminiForge-SR/logs/advisor_stats.json}"
PY="${SR_PY:-/Volumes/MX5002T/data/venvs/sr-venv/bin/python}"

if [ ! -f "$STATS" ]; then
  cat >&2 <<EOF
没有找到统计文件：$STATS

先按下面的方式跑一局：
  export M7A_GEMINI_ADVISOR=1
  export M7A_ADVISOR_STATS="$STATS"

如果已经跑过，确认 M7A 进程确实导出了 M7A_ADVISOR_STATS（未导出时不会记录任何东西）。
EOF
  exit 1
fi

"$PY" - "$STATS" <<'PYEOF'
import json, sys
from pathlib import Path

path = Path(sys.argv[1])
data = json.loads(path.read_text(encoding="utf-8"))
if not isinstance(data, dict):
    print(f"无法解析统计文件（顶层不是对象）：{path}", file=sys.stderr)
    sys.exit(2)

NA = "n/a"
REPORT_INTENTS = (
    "opening_goal", "prep_plan", "shop", "deploy", "overflow",
    "equip", "final_equip", "choice", "unclassified",
)


def _num(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _get(mapping, key, default=NA):
    if not isinstance(mapping, dict):
        return default
    value = mapping.get(key, default)
    return default if value is None else value


def _pct_cell(value):
    if isinstance(value, (int, float)):
        return f"{value:>7.0%}"
    return f"{NA:>7}"


def _fmt_ms(value):
    return f"{value:>8}" if isinstance(value, (int, float)) else f"{NA:>8}"


attempts = _num(data.get("attempts", 0))
accepted = _num(data.get("accepted", 0))
declined = _num(data.get("declined", 0))
fallbacks = _num(data.get("fallbacks", 0))
try:
    rate = float(data.get("fallback_rate", 0.0) or 0.0)
except (TypeError, ValueError):
    rate = 0.0

print(f"顾问运行报告：{path}")
print(f"  统计结构版本  {data.get('schema_version', '未采集')}")
print(f"  运行标识      {data.get('run_id', '未采集')}")
print(f"  对局标识      {data.get('match_id') or '未采集'}")
print(f"  时长          {data.get('duration_s', 0)} 秒")
print(f"  提问次数      {attempts}   （计划预期每局 5～12 次）")
print(f"  已接收建议    {accepted}")
print(f"    其中主动弃权 {declined}  （模型说「不用改」，不算失败）")
print(f"  回退          {fallbacks}")
print(f"  回退率        {rate:.1%}")

actions = data.get("actions")
if isinstance(actions, dict):
    print(
        f"  动作执行      planned={actions.get('planned', 0)} "
        f"verified={actions.get('verified', 0)} "
        f"rejected={actions.get('rejected', 0)} "
        f"no_effect={actions.get('no_effect', 0)} "
        f"unknown={actions.get('unknown', 0)} "
        f"cache_hits={actions.get('cache_hits', 0)}"
    )
else:
    print("  动作执行      未采集")

eff_cfg = data.get("effective_config")
if isinstance(eff_cfg, dict) and eff_cfg:
    print(
        f"  有效配置      protocol={eff_cfg.get('protocol', 'v1')} "
        f"policy={eff_cfg.get('policy', 'compatible')} "
        f"vision={eff_cfg.get('vision_policy', 'existing')} "
        f"cache={eff_cfg.get('cache_policy', 'legacy')} "
        f"equip={eff_cfg.get('equip_policy', 'priority')}"
    )
    display = eff_cfg.get("equip_mode_display")
    requested = eff_cfg.get("equip_mode_requested")
    effective = eff_cfg.get("equip_mode_effective")
    if display or requested or effective:
        print(
            f"  装备模式      requested={requested or NA} "
            f"effective={effective or NA} "
            f"display={display or NA}"
        )
    else:
        legacy_raw = eff_cfg.get("equip_mode")
        if legacy_raw in ("local", "advisor"):
            # Legacy stats stored only the raw env var. It is shown as a raw
            # value, not promoted to an effective mode.
            print(
                f"  装备模式      requested={legacy_raw} effective={NA} "
                f"display={NA}（旧统计仅存原始配置值，未解析生效模式）"
            )
        else:
            print(
                f"  装备模式      requested={NA} effective={NA} display={NA}"
                "（旧统计未采集 equip_mode 解析）"
            )
else:
    print("  有效配置      未采集")
    print(f"  装备模式      requested={NA} effective={NA} display={NA}")

# ---- P1-B answer classification: explicit hold / no_candidate / invalid ----
intents = data.get("intents")
has_class_keys = False
if isinstance(intents, dict):
    has_class_keys = any(
        isinstance(entry, dict) and any(
            key in entry for key in ("explicit_holds", "no_candidates", "invalid_replies")
        )
        for entry in intents.values()
    )


def _classification_total(top_key, bucket_key):
    if top_key in data and data.get(top_key) is not None:
        return _num(data.get(top_key), 0)
    if has_class_keys and isinstance(intents, dict):
        return sum(
            _num(entry.get(bucket_key, 0), 0)
            for entry in intents.values() if isinstance(entry, dict)
        )
    return None


eh = _classification_total("explicit_holds", "explicit_holds")
nc = _classification_total("no_candidates", "no_candidates")
inv = _classification_total("invalid_replies", "invalid_replies")
if eh is None and nc is None and inv is None:
    print(
        f"  作答分类      explicit_hold={NA} no_candidate={NA} invalid={NA}"
        "（旧统计未采集）"
    )
else:
    print(
        f"  作答分类      explicit_hold={eh if eh is not None else NA} "
        f"no_candidate={nc if nc is not None else NA} "
        f"invalid={inv if inv is not None else NA}"
    )
    if isinstance(intents, dict) and intents:
        eq_hold = _num((intents.get("equip") or {}).get("explicit_holds", 0)) + _num(
            (intents.get("final_equip") or {}).get("explicit_holds", 0)
        )
        dep_hold = _num((intents.get("deploy") or {}).get("explicit_holds", 0))
        if eq_hold or dep_hold:
            print(f"    其中拆分    deploy_hold={dep_hold}（保持不动）  equip_hold={eq_hold}（留料）")

vis = data.get("vision_counts")
if isinstance(vis, dict) and vis:
    print("  视觉统计      " + ", ".join(f"{k}={v}" for k, v in vis.items()))

reject_reasons = data.get("reject_reasons")
if isinstance(reject_reasons, dict) and reject_reasons:
    print("\n拒绝原因：")
    for code, count in reject_reasons.items():
        print(f"  {code:<28}{count:>4}")

if attempts == 0:
    print("\n⚠ 一次都没有提问：确认 M7A_GEMINI_ADVISOR=1 已导出，且扩展已选「M7A 决策顾问」。")
elif attempts > 12:
    print(f"\n⚠ 提问 {attempts} 次，高于计划的 5～12 次，可能仍在按节点重复提问。")
if rate > 0.3:
    print(f"⚠ 回退率 {rate:.1%} 偏高，检查 errors 里的主要原因。")

scenes = data.get("scenes") or {}
if scenes:
    print("\n按场景：")
    print(f"  {'场景':<16}{'次数':>6}{'弃权':>6}{'回退':>6}{'平均ms':>8}{'最大ms':>8}{'回退率':>8}")
    for name, s in scenes.items():
        if not isinstance(s, dict):
            continue
        print(f"  {name:<16}{_num(s.get('attempts', 0)):>6}{_num(s.get('declined', 0)):>6}"
              f"{_num(s.get('fallbacks', 0)):>6}{_num(s.get('avg_ms', 0)):>8}{_num(s.get('max_ms', 0)):>8}"
              f"{_pct_cell(s.get('fallback_rate'))}")

# ---- P1-B per-intent breakdown ----
print("\n按意图：")
if not isinstance(intents, dict) or not intents:
    print("  未采集（旧统计无 intents 字段，以下均为 uncovered）")
    intents = {}
intent_keys = list(REPORT_INTENTS) + sorted(
    key for key in intents if key not in REPORT_INTENTS
)
print(
    f"  {'意图':<14}{'状态':<10}{'请求':>5}{'缓存命中':>7}{'缓存未中':>7}"
    f"{'旁路':>5}{'网页':>5}{'降级':>5}{'空选':>5}{'无候选':>6}{'非法':>5}"
)
for key in intent_keys:
    entry = intents.get(key)
    if isinstance(entry, dict):
        requests = _get(entry, "requests", NA)
        status = entry.get("status") or ("covered" if _num(requests, 0) > 0 else "uncovered")
        cols = [
            _get(entry, "cache_hits"), _get(entry, "cache_misses"),
            _get(entry, "cache_bypass"), _get(entry, "web_requests"),
            _get(entry, "degraded"), _get(entry, "explicit_holds"),
            _get(entry, "no_candidates"), _get(entry, "invalid_replies"),
        ]
        print(
            f"  {key:<14}{str(status):<10}{str(requests):>5}"
            f"{str(cols[0]):>7}{str(cols[1]):>7}{str(cols[2]):>5}"
            f"{str(cols[3]):>5}{str(cols[4]):>5}{str(cols[5]):>5}"
            f"{str(cols[6]):>6}{str(cols[7]):>5}"
        )
    else:
        print(
            f"  {key:<14}{'uncovered':<10}{NA:>5}{NA:>7}{NA:>7}"
            f"{NA:>5}{NA:>5}{NA:>5}{NA:>5}{NA:>6}{NA:>5}"
        )

# ---- P1-B per-node latency/counts ----
print("\n按节点：")
by_node = data.get("by_node")
if isinstance(by_node, dict) and by_node:
    print(f"  {'节点':<10}{'请求':>6}{'回退':>6}{'p50ms':>10}{'p95ms':>10}")
    for name in sorted(by_node):
        entry = by_node.get(name)
        if not isinstance(entry, dict):
            continue
        print(
            f"  {str(name):<10}{str(_get(entry, 'requests')):>6}"
            f"{str(_get(entry, 'fallbacks')):>6}"
            f"{_fmt_ms(entry.get('p50_ms'))}{_fmt_ms(entry.get('p95_ms'))}"
        )
else:
    print(f"  未采集（旧统计无 by_node 字段）：{NA}")

# ---- P1-B oscillations ----
osc = data.get("oscillations")
if isinstance(osc, int):
    reasons = data.get("oscillation_reasons")
    detail = ""
    if isinstance(reasons, dict) and reasons:
        detail = " (" + ", ".join(f"{k}={v}" for k, v in reasons.items()) + ")"
    print(f"\n疑似震荡次数：{osc}{detail}")
else:
    print(f"\n疑似震荡次数：{NA}（旧统计未采集）")

# ---- V3 node-level prep_plan counters ----
prep = data.get("prep_plan")
if isinstance(prep, dict):
    issued = _get(prep, "plans_issued")
    reused = _get(prep, "steps_reused")
    invalidations = _get(prep, "invalidations")
    reasons = prep.get("invalidation_reasons")
    detail = ""
    if isinstance(reasons, dict) and reasons:
        detail = " (" + ", ".join(f"{k}={v}" for k, v in reasons.items()) + ")"
    print(
        f"\nV3 合并计划：plans_issued={issued} steps_reused={reused} "
        f"invalidations={invalidations}{detail}"
    )
else:
    print(f"\nV3 合并计划：未采集（旧统计无 prep_plan 字段）：{NA}")

# ---- PR1 baseline & efficiency metrics ----
pr1 = data.get("pr1_metrics")
if isinstance(pr1, dict):
    print(f"\nPR1 效率与恢复指标（代际={pr1.get('telemetry_generation', NA)}）：")
    print(
        f"  网页发送={_get(pr1, 'web_sends')} 初始化={_get(pr1, 'web_inits')} "
        f"重试={_get(pr1, 'web_retries')} 迟到作废={_get(pr1, 'late_discards')} "
        f"图片回退={_get(pr1, 'image_fallbacks')} 限额事件={_get(pr1, 'quota_events')}"
    )
    print(
        f"  VLM实际={_get(pr1, 'vlm_actual_requests')} 重试={_get(pr1, 'vlm_retries')} "
        f"原生接管={_get(pr1, 'native_takeovers')}"
    )
    print(
        f"  字符代理量：输入={_get(pr1, 'input_chars_total')} 输出={_get(pr1, 'output_chars_total')}"
        "（仅作代理指标）"
    )
    skips = pr1.get("vlm_skip_reasons") or {}
    if isinstance(skips, dict) and skips:
        print("  VLM跳过原因：" + ", ".join(f"{k}={v}" for k, v in skips.items()))
    rec_out = pr1.get("recovery_outcomes") or {}
    if isinstance(rec_out, dict) and rec_out:
        print("  恢复结果：" + ", ".join(f"{k}={v}" for k, v in rec_out.items()))
else:
    print(f"\nPR1 效率与恢复指标：未采集（历史旧日志无 pr1_metrics 字段）：{NA}")

# ---- P1-B equip receipt gaps / pending unknowns (events only, never invented) ----
print("\n装备回执与未决：")
events = data.get("events")
if isinstance(events, list) and events:
    events_count = _num(data.get("events_count", len(events)), len(events))
    unknown_events = [e for e in events if isinstance(e, dict) and e.get("event") == "unknown"]
    reconciled_ids = {
        e.get("attempt_id") for e in events
        if isinstance(e, dict) and e.get("event") == "reconciled" and e.get("attempt_id")
    }
    pending = [
        e for e in unknown_events
        if not e.get("attempt_id") or e.get("attempt_id") not in reconciled_ids
    ]

    # Also detect attempts that were dispatched (`attempted`) without any terminal event
    # so this report stays aligned with `recovery inspect`.
    attempt_events = {}
    for e in events:
        if not isinstance(e, dict):
            continue
        aid = str(e.get("attempt_id") or "").strip()
        if not aid:
            continue
        attempt_events.setdefault(aid, []).append(e)
    unsettled_attempts = [
        evs[-1] for aid, evs in attempt_events.items()
        if any(str(x.get("event") or "") == "attempted" for x in evs)
        and not any(
            str(x.get("event") or "") in ("verified", "no_effect", "rejected", "unknown", "reconciled")
            for x in evs
        )
    ]

    equip_attempts = {}
    for e in events:
        if not isinstance(e, dict):
            continue
        intent = str(e.get("intent") or "")
        if intent not in ("equip", "final_equip"):
            continue
        aid = str(e.get("attempt_id") or "").strip()
        if not aid:
            continue
        if e.get("event") not in (
            "planned", "attempted", "unknown", "verified", "no_effect",
            "rejected", "reconciled",
        ):
            continue
        equip_attempts.setdefault(aid, []).append(e)

    gaps = []
    for aid, evs in equip_attempts.items():
        kinds = [str(e.get("event") or "") for e in evs]
        verified_with_evidence = any(
            e.get("event") == "verified" and str(e.get("evidence") or "").strip()
            for e in evs
        )
        if "unknown" in kinds:
            if aid not in reconciled_ids:
                gaps.append((aid, "unknown_unreconciled"))
        elif "no_effect" in kinds:
            gaps.append((aid, "no_effect"))
        elif "verified" in kinds and not verified_with_evidence:
            gaps.append((aid, "verified_without_evidence"))
        elif "attempted" in kinds and not any(
            k in kinds for k in ("verified", "no_effect", "rejected", "reconciled")
        ):
            gaps.append((aid, "attempted_no_terminal"))

    trunc_note = ""
    if events_count and len(events) >= events_count and events_count >= 200:
        trunc_note = "（事件环已满，早期记录可能被截断）"
    print(f"  装备回执缺口  {len(gaps)}{trunc_note}")
    if gaps:
        by_reason = {}
        for _, reason in gaps:
            by_reason[reason] = by_reason.get(reason, 0) + 1
        print("    " + ", ".join(f"{k}={v}" for k, v in sorted(by_reason.items())))
    print(
        f"  未决未知交易  pending={len(pending)} unsettled_attempts={len(unsettled_attempts)} "
        f"unknown_events={len(unknown_events)} reconciled_events={len(reconciled_ids)}"
    )
    if pending:
        for e in pending:
            print(
                f"    attempt={e.get('attempt_id') or NA} intent={e.get('intent') or NA} "
                f"scene={e.get('scene') or NA} node={e.get('node') or NA} "
                f"reason={e.get('reason') or NA} evidence={e.get('evidence') or NA}"
            )
    if unsettled_attempts:
        for e in unsettled_attempts:
            print(
                f"    [unsettled] attempt={e.get('attempt_id') or NA} intent={e.get('intent') or NA} "
                f"scene={e.get('scene') or NA} node={e.get('node') or NA} "
                f"action={e.get('action_id') or NA}"
            )
else:
    act_unknown = _get(actions, "unknown") if isinstance(actions, dict) else NA
    act_reconciled = _get(actions, "reconciled") if isinstance(actions, dict) else NA
    print(f"  装备回执缺口  {NA}（旧统计无事件明细，不能补造装备来源或回执）")
    print(
        f"  未决未知交易  {NA}（无事件明细；动作汇总 unknown={act_unknown} "
        f"reconciled={act_reconciled}）"
    )

errors = data.get("errors") or {}
if errors:
    print("\n失败原因：")
    for code, count in errors.items():
        note = {
            "timeout": "超过 45 秒未回复（网页端卡住或断网）",
            "advisor_not_connected": "扩展未连接：没开浏览器、没登录或没选顾问模式",
            "reply_not_json": "模型回了文字而不是 JSON",
            "invalid_decision": "回复是 JSON 但字段越界/不可用",
            "connection_closed": "连接被中途关闭（标签页被关或刷新）",
        }.get(code.split(":")[0], "")
        print(f"  {code:<28}{count:>4}  {note}")
PYEOF