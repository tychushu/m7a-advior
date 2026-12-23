"""仅在显式调用模块时加载 M7A 的进程级初始化。"""

import argparse
import os

from .launch import ACTIONS, run


def main():
    parser = argparse.ArgumentParser(prog="python -m tasks.weekly.currency_advisor",
                                     description="V4 货币战争，借用已运行的 Edge 会话", allow_abbrev=False)
    parser.add_argument("task", choices=ACTIONS)
    parser.add_argument("--non-interactive", action="store_true")
    args = parser.parse_args()
    if os.getenv("M7A_GEMINI_ADVISOR") != "1":
        parser.error("请显式设置 M7A_GEMINI_ADVISOR=1")
    if os.getenv("M7A_ROTATION_PARENT"):
        parser.error("独立借用会话不支持账号轮换")
    import main as host

    return run(host, args.task)


if __name__ == "__main__":
    raise SystemExit(main())
