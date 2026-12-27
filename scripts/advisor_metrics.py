"""只读统计 V4 账本的可靠性指标（每百笔阻塞率、自动核销率、人工干预数等）。

用法：
    /Volumes/MX5002T/data/venvs/sr-venv/bin/python scripts/advisor_metrics.py
    /Volumes/MX5002T/data/venvs/sr-venv/bin/python scripts/advisor_metrics.py --db path/to/ledger.sqlite3 --json
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]


def _is_manual(reason: str) -> bool:
    return reason.startswith("operator_confirmed")


def _is_recover(reason: str) -> bool:
    return reason == "recover" or reason.startswith("recover:")


def summarize_records(rows: list[dict]) -> dict:
    by_match: dict[str, list[dict]] = {}
    for row in rows:
        by_match.setdefault(row["match"], []).append(row)

    def calc(items: list[dict]) -> dict:
        total = len(items)
        statuses = Counter(r["status"] for r in items)
        reasons = Counter((r["status"], r["reason"] or "") for r in items)
        verified = statuses["verified"]
        recover_count = sum(1 for r in items if _is_recover(r["reason"] or ""))
        manual_count = sum(1 for r in items if _is_manual(r["reason"] or ""))
        auto_verified = sum(
            1 for r in items
            if r["status"] == "verified" and not _is_manual(r["reason"] or "")
        )
        # 阻塞定义为需要 recover、人工确认、仍未决（unknown/attempted）或 partial 停机的交易。
        blocks = sum(
            1 for r in items
            if (_is_recover(r["reason"] or "")
                or _is_manual(r["reason"] or "")
                or r["status"] in ("unknown", "attempted", "partial"))
        )
        non_clean = [
            {"status": st, "reason": rs, "count": cnt}
            for (st, rs), cnt in reasons.most_common(12)
            if st != "verified" or rs
        ]
        return {
            "total_txs": total,
            "verified": verified,
            "auto_verified": auto_verified,
            "auto_verified_rate": round(auto_verified / total, 4) if total else 0.0,
            "recover_count": recover_count,
            "manual_interventions": manual_count,
            "blocks": blocks,
            "blocks_per_100_tx": round(blocks * 100.0 / total, 2) if total else 0.0,
            "partial": statuses["partial"],
            "no_effect": statuses["no_effect"],
            "rejected": statuses["rejected"],
            "pending": statuses["unknown"] + statuses["attempted"] + statuses["planned"],
            "top_non_clean": non_clean,
        }

    per_match = {}
    for match, items in by_match.items():
        stats = calc(items)
        stats["id_range"] = [items[0]["id"], items[-1]["id"]]
        stats["stages"] = [items[0]["stage"], items[-1]["stage"]]
        per_match[match] = stats

    return {
        "matches": per_match,
        "aggregate": calc(rows),
    }


def load_ledger_readonly(db_path: Path) -> list[dict]:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        con.row_factory = sqlite3.Row
        cur = con.execute(
            "SELECT id, match, stage, turn, action, status, reason FROM records ORDER BY id"
        )
        return [dict(row) for row in cur.fetchall()]
    finally:
        con.close()


def discover_ledgers() -> list[Path]:
    return sorted((ROOT / "userdata/currency_advisor").glob("*/ledger.sqlite3"))


def load_flow_metrics(db_path: Path) -> dict:
    """独立于交易统计，包含首笔交易前停机的对局。旧账本不推定为零。"""
    con = sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)
    matches = {}
    empty = dict(runs=0, predecision_blocks=0, no_progress_exits=0)
    try:
        if con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='counters'").fetchone():
            for name, value in con.execute("SELECT name,value FROM counters WHERE name GLOB 'flow:*:*'"):
                _, event, match = name.split(":", 2)
                if event in empty:
                    matches.setdefault(match, empty.copy())[event] = value
    finally:
        con.close()
    aggregate = {k: sum(row[k] for row in matches.values()) for k in empty} if matches else None
    return {"matches": matches, "aggregate": aggregate}


def format_report(db_path: Path, summary: dict) -> str:
    lines = [f"Ledger: {db_path}"]
    for match, stats in summary["matches"].items():
        lines.append(
            f"\nMatch {match} (tx {stats['id_range'][0]}..{stats['id_range'][1]}, "
            f"{stats['stages'][0]} -> {stats['stages'][1]}):"
        )
        lines.append(
            f"  total={stats['total_txs']} verified={stats['verified']} "
            f"auto_verified_rate={stats['auto_verified_rate']:.2%} "
            f"recover={stats['recover_count']} manual={stats['manual_interventions']} "
            f"blocks/100tx={stats['blocks_per_100_tx']:.2f} "
            f"partial={stats['partial']} no_effect={stats['no_effect']} "
            f"rejected={stats['rejected']} pending={stats['pending']}"
        )
        if stats["top_non_clean"]:
            top = ", ".join(
                f"{e['status']}({e['reason'] or '-'})={e['count']}"
                for e in stats["top_non_clean"][:6]
            )
            lines.append(f"  top_non_clean: {top}")
    agg = summary["aggregate"]
    lines.append(
        f"\nAggregate: total={agg['total_txs']} verified={agg['verified']} "
        f"auto_verified_rate={agg['auto_verified_rate']:.2%} "
        f"recover={agg['recover_count']} manual={agg['manual_interventions']} "
        f"blocks/100tx={agg['blocks_per_100_tx']:.2f} "
        f"partial={agg['partial']} no_effect={agg['no_effect']} "
        f"rejected={agg['rejected']} pending={agg['pending']}"
    )
    flow = summary.get("flow", {})
    lines.append("\nFlow (instrumented runs only, separate from blocks/100tx)")
    if not flow.get("aggregate"):
        lines.append("  N/A (no instrumented runs)")
    else:
        for match, row in [*flow["matches"].items(), ("Aggregate", flow["aggregate"])]:
            lines.append(f"  {match} runs={row['runs']} predecision_blocks={row['predecision_blocks']} "
                         f"no_progress_exits={row['no_progress_exits']}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only V4 advisor ledger metrics")
    parser.add_argument("--db", type=Path, help="Path to ledger.sqlite3")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    targets = [args.db] if args.db else discover_ledgers()
    if not targets:
        print("No ledger.sqlite3 found.")
        return 1

    output = []
    for db_path in targets:
        rows = load_ledger_readonly(db_path)
        summary = summarize_records(rows)
        summary["flow"] = load_flow_metrics(db_path)
        output.append({"db": str(db_path), **summary})
        if not args.json:
            print(format_report(db_path, summary))
    if args.json:
        print(json.dumps(output if len(output) > 1 else output[0], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
