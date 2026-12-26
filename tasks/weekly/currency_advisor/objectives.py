"""手工维护的整局目标。配置只提供偏好，不提供动作或权限。"""

import json
from pathlib import Path

from . import AdvisorError


def _unique(items):
    data = dict(items)
    if len(data) != len(items):
        raise ValueError
    return data


def load(path=""):
    defaults = dict(locked_synergies=[], prefer_new_cards=True, prefer_new_investments=True)
    try:
        data = {}
        if path:
            with Path(path).expanduser().open("rb") as stream:
                raw = stream.read(8193)
            if len(raw) > 8192:
                raise ValueError
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        if not isinstance(data, dict) or data.keys() - defaults.keys():
            raise ValueError
        goals = defaults | data
        if any(type(goals[k]) is not bool for k in ("prefer_new_cards", "prefer_new_investments")):
            raise ValueError
        groups = goals["locked_synergies"]
        if not isinstance(groups, list) or len(groups) > 24:
            raise ValueError
        seen = set()
        for group in groups:
            if not isinstance(group, list) or not 1 <= len(group) <= 6:
                raise ValueError
            for name in group:
                if (not isinstance(name, str) or not 1 <= len(name) <= 24 or name.strip() != name
                        or not name.isprintable()):
                    raise ValueError
            key = frozenset(group)
            if len(key) != len(group) or key in seen:
                raise ValueError
            seen.add(key)
        if len(json.dumps(groups, ensure_ascii=False)) > 600:
            raise ValueError
        return {"priority": "victory", **goals}
    except (ValueError, OSError, RecursionError, RuntimeError):
        raise AdvisorError("开局目标配置无效，请核对 M7A_ADVISOR_GOALS 路径、羁绊组合和偏好开关") from None
