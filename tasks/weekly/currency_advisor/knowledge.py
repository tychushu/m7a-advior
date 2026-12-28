"""外置知识源的装配与按需检索。只把当前可见对象的短摘录作为数据提供给顾问。"""

from collections.abc import Mapping
from pathlib import Path
import re
from typing import Protocol

from .perception import KnowledgeBase, choice_annotations, normalize_name
from .snapshot import Snapshot


class KnowledgeSource(Protocol):
    def lookup(self, name: str) -> str | None: ...


def source_paths(env: Mapping[str, str], default_dir: Path | None = None):
    events = env.get("M7A_ADVISOR_EVENTS_KB")
    encounters = env.get("M7A_ADVISOR_ENCOUNTERS_KB")
    if events or encounters:
        if not events or not encounters:
            raise ValueError("请同时指定两份顾问知识库")
        return Path(events).expanduser(), Path(encounters).expanduser()
    directory = env.get("M7A_ADVISOR_KB_DIR") or default_dir
    if directory is None:
        return None
    root = Path(directory).expanduser()
    return root / "starrail_cw_notebook_kb.md", root / "s2add.md"


def configured_source(env: Mapping[str, str]) -> KnowledgeBase | None:
    paths = source_paths(env)
    return KnowledgeBase.load(*paths) if paths else None


def _choice_keys(choice, kind):
    text = choice_annotations(choice, 0)
    if kind == "主角人选":
        text = re.sub(r"^F\d+ ", "", text)
    return tuple(dict.fromkeys(normalize_name(name.partition(" / ")[0]) for name in text.split(" + ")))


def retrieve(source: KnowledgeSource | None, state: Snapshot) -> tuple[dict[str, str], bool]:
    """完整选项优先，然后精确匹配组合中的名称。缺项和截断都不能授权新动作。"""
    if source is None:
        return {}, False
    cache = {}
    excerpts = {}
    remaining = 1000
    characters = {normalize_name(p.name) for p in state.pieces} | {normalize_name(c.name) for c in state.shop or ()}

    def add(name):
        nonlocal remaining
        key = normalize_name(name)
        if not key or len(key) > 96:
            return False
        if key not in cache:
            # 同名星徽可能是装备或投资，只有策略选择页使用带品质的投资条目。
            strategy = state.choice_kind in ("请选择投资策略", "投资策略")
            value = source.lookup("投资策略/" + key) if strategy else None
            value = value or source.lookup(key)
            if not value and key in characters:
                value = source.lookup("角色羁绊/" + key)
            cache[key] = value
        value = cache[key]
        if not value:
            return False
        if key not in excerpts and remaining > len(key) + 32:
            clean = " ".join(choice_annotations(value, state.hp or 0).split())
            limit = min(240, remaining - len(key) - 6)
            if clean:
                excerpts[key] = clean[:limit - 1] + "…" if len(clean) > limit else clean
                remaining -= len(key) + len(excerpts[key]) + 6
        return True

    missing = False
    for choice in state.choices:
        if not add(choice_annotations(choice, 0)):
            hits = [add(key) for key in _choice_keys(choice, state.choice_kind)]
            if not all(hits):
                missing = True
    for name in (state.choice_kind, *(c.name for c in state.shop or ()), *(p.name for p in state.pieces),
                 *state.inventory, *state.traits):
        if remaining < 32:
            break
        add(name)
    return excerpts, missing
