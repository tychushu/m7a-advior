"""二手市场付费刷新。S2 knowledge/official_config.json 的二手市场条目列出 30 金和员工投影仪。
只核销本次刷新，不由余额推断投影仪已入包或计入了多少次自动刷新。
"""

import ast
import json
from pathlib import Path
import re


def _notice_in_attempt(path, record):
    """旧交易未保存短暂提示。只接受同一派发窗口内两个连续、不同的完整 OCR 结果。"""
    sent = attempted = paired = False
    previous = None
    try:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if len(line) > 8192:
                    previous = None
                    continue
                if '{"event":' in line:
                    event = json.loads(line[line.index('{"event":'):])
                    if event.get("event") == "action":
                        if attempted:
                            return (paired and event.get("status") == "unknown" and event.get("tx") == record.id
                                    and event.get("turn") == record.turn and event.get("stage") == record.stage
                                    and event.get("op") == "rf")
                        attempted = (event.get("status") == "attempted" and event.get("tx") == record.id
                                     and event.get("turn") == record.turn and event.get("op") == "rf"
                                     and event.get("page") == "SHOP" and event.get("stage") == record.stage)
                    elif attempted and event.get("event") == "input":
                        if sent or event.get("op") != "rf" or event.get("status") != "sent":
                            return False
                        sent = True
                if not sent or "OCR识别结果: " not in line:
                    continue
                labels = ast.literal_eval(line.split("OCR识别结果: ", 1)[1].strip())
                if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
                    return False
                # 局部 OCR 不构成整屏证据。
                if not {"备战阶段", "收起"} <= set(labels):
                    continue
                required = {"二手市场", "30", "刷新", record.stage, str(record.after["gold"]),
                            f"Lv.{record.after['level']}", "%s/%s" % tuple(record.after["exp"])}
                if required <= set(labels) and "委托已完成" not in labels:
                    if previous and previous[0] != line[:23] and previous[1] != labels:
                        paired = True
                    previous = line[:23], labels
                else:
                    previous = None
    except (OSError, SyntaxError, ValueError, TypeError, KeyError, RecursionError):
        return False
    return False


def archived_secondhand(journal, record):
    if (record.status != "unknown" or "rf" not in record.action or record.before.get("page") != "SHOP"
            or not record.after or record.after.get("page") != "SHOP" or not hasattr(journal, "load_run")
            or not hasattr(journal, "path") or journal.interrupted_swap()):
        return None
    price, gold = record.before.get("refresh_cost"), record.before.get("gold")
    if (type(price) is not int or price <= 0 or type(gold) is not int or gold < price
            or record.after.get("gold") != gold - price + 30 or record.after.get("stage") != record.stage):
        return None
    run = journal.load_run() or {}
    series = run.get("series")
    if (run.get("phase") != "playing" or run.get("match") != record.match or run.get("stage") != record.stage
            or not isinstance(series, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", series)):
        return None
    history = journal.history(record.match, record.stage, all_stages=True)
    if not history or history[-1] != record:
        return None
    environments = [r for r in history if r.status == "verified" and "pick" in r.action
                    and r.before.get("choice_kind") == "投资环境"]
    if len(environments) != 1:
        return None
    env, = environments
    index = env.action["pick"]
    choices = env.before.get("choices", ())
    if not 1 <= index <= len(choices) or choices[index-1] != "二手市场":
        return None
    logs = Path(journal.path).parent.parent / "logs" / series
    if logs.is_symlink():
        return None
    for path in logs.glob(f"*tx{record.id}_*.log"):
        if path.is_file() and not path.is_symlink() and _notice_in_attempt(path, record):
            return record.after
    return None
