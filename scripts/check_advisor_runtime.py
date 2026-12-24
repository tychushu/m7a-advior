"""只读检查现有 Edge 调试端口及顾问 Socket。不会启动任何服务。"""

import argparse
from http.client import HTTPConnection
import json
import os
import re
from pathlib import Path
import sys
from time import monotonic
from types import SimpleNamespace

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tasks.weekly.currency_advisor.session import Session
from tasks.weekly.currency_advisor.transport import SocketAdvisor


def edge_version(timeout):
    # 固定回环地址，直接使用 HTTPConnection，避免代理和重定向。
    connection = HTTPConnection("127.0.0.1", 9222, timeout=timeout)
    try:
        connection.request("GET", "/json/version")
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("HTTP 状态异常")
        data = response.read(65537)
        if len(data) > 65536:
            raise ValueError("响应过大")
        return json.loads(data)
    finally:
        connection.close()


def check_edge(fetch=edge_version, timeout=2):
    try:
        data = fetch(timeout)
        browser = data.get("Browser") if isinstance(data, dict) else None
        if isinstance(browser, str) and re.match(r"^(?:Edg|Microsoft Edge)/\d", browser):
            return True, "Edge 调试端口已就绪"
        return False, "调试端口未确认是 Edge"
    except Exception:
        return False, "无法读取 Edge 调试端口"


def check_advisor(path, session_factory=Session, advisor_factory=SocketAdvisor, timeout=3):
    if not path:
        return False, "未设置 M7A_ADVISOR_SOCKET"
    try:
        lease = SimpleNamespace(deadline=monotonic() + timeout, check=lambda: None)
        session_factory(advisor_factory(path), lambda: 0, 0).health(lease)
        return True, "顾问 Socket 已就绪，尚未验证 Gemini 页面和模型回复"
    except Exception:
        return False, "顾问 Socket 不可用或尚未就绪"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=3, help="每项超时秒数，范围 0.1 到 30")
    args = parser.parse_args(argv)
    if not 0.1 <= args.timeout <= 30:
        parser.error("超时须在 0.1 到 30 秒之间")
    results = (
        check_edge(timeout=args.timeout),
        check_advisor(os.environ.get("M7A_ADVISOR_SOCKET"), timeout=args.timeout),
    )
    for ok, message in results:
        print(f"{'通过' if ok else '失败'}  {message}")
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
