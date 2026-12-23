"""只记录计数与本地产生的标签。没有原文、账号、图片或文件路径。"""

from collections import Counter
import json
import os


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
                             "op", "status", "scene", "turn", "trigger", "error")}
        counter = "action." + values["status"] if event == "action" else event
        line = {"event": event, **fields, "count": self.counts[counter],
                "valid_rate": self.counts["valid"] / max(1, self.counts["request"])}
        try:
            self.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")))
        except Exception:
            # 输出端失效不能中断已派发交易的回执核对。
            self.counts["write_failure"] += 1
            self.write = None
