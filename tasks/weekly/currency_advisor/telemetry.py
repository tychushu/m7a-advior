"""只记录计数与本地产生的标签。没有原文、账号、图片或文件路径。"""

from collections import Counter
import json
import os
import re


def silent(*args, **kwargs):
    pass


class Stats:
    def __init__(self, write=None):
        self.write = write
        self.counts = Counter()

    @classmethod
    def from_env(cls, write):
        return cls(write if os.getenv("M7A_ADVISOR_STATS") == "1" else None)

    def __call__(self, event, **values):
        self.counts[event] += 1
        if event == "action":
            self.counts["action." + values["status"]] += 1
        if self.write is None:
            return
        fields = {key: value for key, value in values.items()
                  if key in ("elapsed_ms", "sent", "received", "bytes_out", "bytes_in",
                             "op", "status", "scene", "turn", "trigger", "error",
                             "substage", "direction", "diagnosis")}
        for key in ("popup_seen", "popup_readable", "recipe_matched"):
            if type(values.get(key)) is bool:
                fields[key] = values[key]
        for key in ("progress", "extensions", "window_seconds", "attempts", "polls", "scanned", "reused", "equipped_reused", "tx", "input_chars", "timeout_ms",
                    "refresh_cost", "free_refreshes", "rolls", "targets", "gold", "gear_before", "gear_now", "item_delta", "ms", "rg", "op_count",
                    "src_x", "src_y", "dst_x", "dst_y", "src_index", "dst_index"):
            if type(values.get(key)) is int:
                fields[key] = values[key]
        if event == "economy":
            for key in ("merge", "pair", "spot", "add", "project"):
                if isinstance(values.get(key), list):
                    fields[key + "_count"] = len(values[key])
            for key in ("free_used", "roll", "buy", "sell", "xp", "to", "cost", "gap", "short", "left", "floor"):
                if type(values.get(key)) is int:
                    fields[key] = values[key]
        for key, pattern in (("page", r"[A-Z_]{2,32}"), ("slot", r"[FRB][1-9][0-9]?"),
                             ("stage", r"[1-3]-[1-9][0-9]?")):
            if isinstance(values.get(key), str) and re.fullmatch(pattern, values[key]):
                fields[key] = values[key]
        counter = "action." + values["status"] if event == "action" else event
        line = {"event": event, **fields, "count": self.counts[counter]}
        # 这是顾问请求的有效回复比例。只读对账没有请求，不能报成 0%。
        if self.counts["request"]:
            line["valid_rate"] = self.counts["valid"] / self.counts["request"]
        try:
            self.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
        except Exception:
            # 输出端失效不能中断已派发交易的回执核对。
            self.counts["write_failure"] += 1
            self.write = None
