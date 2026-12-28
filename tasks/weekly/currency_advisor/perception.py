"""V4 本地感知辅助。未知或互相矛盾的读数不作为确定事实。"""

from collections import Counter
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
import re
import unicodedata


def vote_numeric(samples: Iterable[tuple[Hashable, int | None]]) -> int | None:
    """同一帧签名只计一次；签名内读数冲突或最高票并列时返回未知。"""
    by_frame: dict[Hashable, set[int]] = {}
    for signature, value in samples:
        if type(value) is int and value >= 0:
            by_frame.setdefault(signature, set()).add(value)
    votes = Counter(next(iter(values)) for values in by_frame.values() if len(values) == 1)
    if not votes:
        return None
    winners = [value for value, count in votes.items() if count == max(votes.values())]
    return winners[0] if len(winners) == 1 else None


def repair_experience(text: str) -> tuple[int, int] | None:
    """恢复显式斜杠及常见 OCR 分隔符 1/l/I/|/7，只接受唯一合法拆分。"""
    text = unicodedata.normalize("NFKC", text).strip().replace(" ", "")
    match = re.fullmatch(r"(\d{1,3})[/／](\d{1,3})", text)
    if match:
        left, right = map(int, match.groups())
        return (left, right) if 0 <= left <= right and right > 0 else None
    candidates = set()
    for match in re.finditer(r"[1lI|7]", text):
        left, right = text[:match.start()], text[match.end():]
        if re.fullmatch(r"\d{1,3}", left) and re.fullmatch(r"\d{1,3}", right):
            a, b = int(left), int(right)
            if a <= b and b > 0:
                candidates.add((a, b))
    return next(iter(candidates)) if len(candidates) == 1 else None


def verify_hp(value: int | None, wide: int | None) -> int | None:
    """个位血量必须宽区域复核；不一致的两位数只接受个位吻合的宽读数。"""
    valid = lambda n: type(n) is int and 0 <= n <= 150
    if not valid(value):
        return wide if valid(wide) and wide >= 10 else None
    if value >= 10:
        return value
    if not valid(wide):
        return None
    return wide if wide == value or (wide >= 10 and (wide % 10 == value or int(str(wide)[0]) == value)) else None


def normalize_name(name: str, aliases: Mapping[str, str] | None = None) -> str:
    """统一点号及全半角。仅应用显式别名，不删除身份后缀。"""
    def clean(value: str) -> str:
        return unicodedata.normalize("NFKC", value).strip().translate(
            str.maketrans({"•": "·", "・": "·", "‧": "·"}))
    normalized = clean(name)
    # 只修正有现场证据的完整名称，避免在版本比较时模糊合并不同商品。
    canonical = {"键山雏": "开拓者", "键山": "开拓者", "重铸器": "冶金炉", "月七": "三月七",
                 "排英": "绯英", "0OTD·金": "OOTD·金"}
    if normalized in canonical:
        return canonical[normalized]
    if aliases:
        mapped = {clean(key): clean(value) for key, value in aliases.items()}
        return mapped.get(normalized, normalized)
    return normalized


def infer_recipes(components: Iterable[str], recipes: Mapping[frozenset[str], str]) -> dict[frozenset[str], str]:
    """仅列出背包中可用的配方；同名双料要求至少两件。"""
    counts = Counter(components)
    return {parts: name for parts, name in recipes.items()
            if (len(parts) == 1 and counts[next(iter(parts))] >= 2)
            or (len(parts) == 2 and all(counts[p] >= 1 for p in parts))}


def reverse_recipes(recipes: Mapping[frozenset[str], str]) -> dict[str, tuple[str, str]]:
    """从上游配方恢复两件材料，包括同名材料。歧义成品不参与反推。"""
    candidates: dict[str, set[tuple[str, str]]] = {}
    for parts, name in recipes.items():
        if len(parts) == 1:
            part = next(iter(parts))
            pair = (part, part)
        elif len(parts) == 2:
            pair = tuple(sorted(parts))
        else:
            continue
        candidates.setdefault(name, set()).add(pair)
    return {name: next(iter(pairs)) for name, pairs in candidates.items() if len(pairs) == 1}


_BOOK_TAG = re.compile(r"(?:[（(\[【]\s*(?:未解锁图鉴|图鉴未解锁|新图鉴)\s*[）)\]】]|(?:未解锁图鉴|图鉴未解锁|新图鉴))")


def choice_annotations(text: str, hp: int | None) -> str:
    """低血量时移除图鉴角标文字，保留选项的其他内容。"""
    if hp is not None and hp <= 40:
        return _BOOK_TAG.sub("", text).strip()
    return text


@dataclass
class VisionGate:
    """每节点每种原因最多一次。首节点缺词条另限制每位面一次。"""
    _used: set[tuple[Hashable, Hashable, str]] = field(default_factory=set)
    _enemy_planes: set[Hashable] = field(default_factory=set)
    _images: set[tuple[Hashable, Hashable]] = field(default_factory=set)
    _suppressed: set[tuple[Hashable, Hashable]] = field(default_factory=set)

    REASONS = frozenset({"encounter_preview", "unknown_choice", "unknown_popup",
                         "unknown_item", "monotonicity_error", "missing_enemy_affix"})

    def allow(self, reason: str, plane: Hashable, node: Hashable, *, first_node: bool = False) -> bool:
        if reason not in self.REASONS:
            return False
        key = (plane, node, reason)
        if key in self._used:
            return False
        if reason == "missing_enemy_affix":
            if not first_node or plane in self._enemy_planes:
                return False
            self._enemy_planes.add(plane)
        self._used.add(key)
        return True

    def image_available(self, plane, node):
        key = (plane, node)
        return key not in self._images and key not in self._suppressed

    def request_image(self, plane: Hashable, node: Hashable, *, explicit: bool = False,
                      vlm_failed: bool = False, reason: str | None = None) -> bool:
        """仅显式核对或已获准的 VLM 失败时发送，同节点最多一次。"""
        key = (plane, node)
        if key in self._images or key in self._suppressed:
            return False
        if not explicit and not (vlm_failed and (plane, node, reason) in self._used):
            return False
        self._images.add(key)
        return True

    def image_failed(self, plane: Hashable, node: Hashable) -> None:
        """上传失败后禁止本节点重复传图。"""
        self._suppressed.add((plane, node))


@dataclass(frozen=True)
class KnowledgeBase:
    """从两个外部 Markdown 文件读取条目，标题或表格首列作为名称。"""
    entries: Mapping[str, str]
    sources: tuple[Path, Path]

    @classmethod
    def load(cls, events_path: str | Path, encounters_path: str | Path) -> "KnowledgeBase":
        paths = (Path(events_path), Path(encounters_path))
        if paths[0].samefile(paths[1]):
            raise ValueError("两份知识库不能指向同一文件")
        entries: dict[str, str] = {}
        for path in paths:
            if not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("知识库必须为不超过 8 MiB 的普通文件")
            text = path.read_text(encoding="utf-8-sig")
            parsed = _parse_markdown(text)
            if not parsed:
                raise ValueError(f"知识库没有可索引条目：{path}")
            for name, body in parsed.items():
                key = normalize_name(name)
                if key in entries and entries[key] != body:
                    raise ValueError(f"知识库条目重名：{key}（{path}）")
                entries[key] = body
        return cls(entries, paths)

    def lookup(self, name: str) -> str | None:
        return self.entries.get(normalize_name(name))


def _parse_markdown(text: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    title: str | None = None
    body: list[str] = []

    def insert(name, value):
        key = normalize_name(name.strip().strip("*`"))
        if not key or not value.strip(" |"):
            return
        if key in entries and entries[key] != value:
            raise ValueError(f"知识库条目重名：{key}")
        entries[key] = value

    def flush() -> None:
        if title and body:
            insert(title, "\n".join(body).strip())

    for line in text.splitlines():
        # 只摘录 Notebook 中明确列出的角色羁绊，角色可站区域仍以实机 roles 为准。
        member = re.match(r"[-*] +\*\*([^*]+)\*\*（(?:前后|前|后)）\[([^\]]+)\]｜技能：", line.strip())
        if member:
            name = member[1].split("（本账号显示名", 1)[0]
            insert("角色羁绊/" + normalize_name(name), "羁绊：" + member[2])
            continue
        # 当前赛季 Notebook 的投资策略是带品质的列表项，独立于同名装备。
        investment = re.fullmatch(r"[-*] +\*\*([^*]+)\*\*（品质[0-9]+）：(.+)", line.strip())
        if investment:
            insert("投资策略/" + normalize_name(investment[1]), investment[2])
            continue
        heading = re.match(r"^#{2,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            flush()
            title, body = heading.group(1).strip(), []
        elif re.match(r"^#\s+", line):
            flush()
            title, body = None, []
        elif line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) >= 2 and cells[0] and not re.fullmatch(r"[:\- ]+", cells[0]) and cells[0] not in {"名称", "选项", "事件", "遭遇"}:
                insert(cells[0], " | ".join(cells[1:]))
        elif title and line.strip():
            body.append(line.strip())
    flush()
    return entries
