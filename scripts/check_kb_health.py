"""检查顾问使用的两个外部 Markdown 知识库，不生成或补写内容。"""

import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tasks.weekly.currency_advisor.knowledge import source_paths
from tasks.weekly.currency_advisor.perception import KnowledgeBase


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path)
    parser.add_argument("--encounters", type=Path)
    args = parser.parse_args(argv)
    if not args.events or not args.encounters:
        try:
            defaults = source_paths(os.environ, ROOT / "assets/docs/currency_advisor")
        except ValueError as error:
            print(error, file=sys.stderr)
            return 1
        args.events = args.events or defaults[0]
        args.encounters = args.encounters or defaults[1]
    missing = [path for path in (args.events, args.encounters) if not path.is_file()]
    if missing:
        for path in missing:
            print(f"缺少知识库：{path}", file=sys.stderr)
        return 1
    try:
        kb = KnowledgeBase.load(args.events, args.encounters)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"知识库检查失败：{error}", file=sys.stderr)
        return 1
    print(f"知识库正常，共 {len(kb.entries)} 个条目")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
