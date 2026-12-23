"""Distill Star Rail Currency Wars S2 knowledge/ into a compact attachment for Gemini."""
from __future__ import annotations

import json
from pathlib import Path
import re
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = REPO_ROOT / "knowledge"
OUTPUT_PATH = REPO_ROOT / "GeminiForge-SR" / "extension" / "advisor_knowledge.md"

_FRONT_BACK_ZH = {
    "Front": "前",
    "Back": "后",
    "All": "前后",
    "FrontAndBack": "前后",
}
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean(text: Any) -> str:
    s = _HTML_TAG_RE.sub("", str(text or "")).replace("\\n", " ")
    return _WS_RE.sub(" ", s).strip()


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_knowledge_markdown() -> str:
    official = json.loads((KNOWLEDGE_DIR / "official_config.json").read_text(encoding="utf-8"))
    traits_extra = yaml.safe_load((KNOWLEDGE_DIR / "traits.yaml").read_text(encoding="utf-8")) or {}
    guides = yaml.safe_load((KNOWLEDGE_DIR / "guides.yaml").read_text(encoding="utf-8")) or {}
    memories = yaml.safe_load((KNOWLEDGE_DIR / "memories.yaml").read_text(encoding="utf-8")) or []

    lines: list[str] = [
        "# 崩坏：星穹铁道「货币战争 S2·入画奇航」顾问速查知识表",
        "",
        "## 一、核心规则与运营节奏",
        "- 升星（3 合 1）：3 张同星同名卡自动合成高一星（3×1★→2★、3×2★→3★）。优先追主C与核心主羁绊卡升星，满席卖低星无关打工卡腾位。",
        "- 羁绊计数：同名角色上多张只算 1 人；冲高档位大羁绊需靠不同角色、羁绊星徽与高人口。羁绊只在跨过档位阈值（如 2/4/6、3/5/7）时质变。",
        "- 节奏与经济：1 位面用强力卡过渡并尽量保 30～50 金吃利息、稳步升人口；2 位面锁定 1～2 条终盘主羁绊，若「本局目标」大羁绊已有基础则优先拿星徽/策略/缺口卡；3-5～3-7 关底前金币带不出局，花光余钱升关键人口并 roll 搜升星与羁绊缺口。",
        "- 站位与配装：前台（f1～f4）主输出/承伤，后台（r1～r6/r9）主支援/追击/凑羁绊，严守角色前后排限制；备席满 9 格会卡买牌与奖励。前期装备优先保证主C战力与血量健康，核心散件可按合成表留料配对。右上角扳手为自带卸装工具（非装备），出售已穿装角色会自动返还装备。",
        "",
        "## 二、S2 全角色速查（费用 | 名称(站位)[羁绊]）",
    ]

    by_rarity: dict[str, list[str]] = {}
    bond_members: dict[str, list[str]] = {}
    for role in official.get("role_list") or []:
        if role.get("is_hide"):
            continue
        name = str(role.get("name") or "").strip()
        if not name:
            continue
        rarity = str(role.get("rarity") or "?")
        fb = _FRONT_BACK_ZH.get(str(role.get("front_back_type") or ""), str(role.get("front_back_type") or "?"))
        traits = [str(t.get("name") or "").strip() for t in (role.get("trait_details") or []) if t.get("name")]
        for t in traits:
            bond_members.setdefault(t, []).append(name)
        by_rarity.setdefault(rarity, []).append(f"{name}({fb})[{'/'.join(traits)}]")

    for rarity in sorted(by_rarity, key=lambda x: (int(x) if x.isdigit() else 99, x)):
        lines.append(f"- **{rarity}费**：" + "、".join(by_rarity[rarity]))

    lines.extend(["", "## 三、羁绊成员与关键机制速查"])
    for info in official.get("trait_info_list") or []:
        tname = str(info.get("trait_name") or "").strip()
        if not tname:
            continue
        members = bond_members.get(tname, [])
        layers = "/".join(str(x.get("need_num")) for x in (info.get("layers") or []) if x.get("need_num"))
        extra_block = traits_extra.get(tname) or {}
        desc = _clean(extra_block.get("desc") or info.get("simple_desc") or "")
        head = f"- **{tname}**"
        if layers:
            head += f"（档位 {layers}）"
        if members:
            head += f" 成员({len(members)})：{'、'.join(members)}"
        if desc:
            head += f"｜机制：{_clip(desc, 72)}"
        lines.append(head)

    pool = guides.get("pool") or []
    if pool:
        lines.extend(["", "## 四、主流成型体系参考（仅作构筑方向参考，按来牌灵活取舍）"])
        for g in pool[:24]:
            carry = str(g.get("carry") or "").strip()
            title = str(g.get("title") or "").strip()
            note = str(g.get("note") or "").strip()
            tag_m = re.match(r"^(【[^】]+】)", title)
            tags = tag_m.group(1) if tag_m else title
            entry = f"- {carry} {tags}"
            if note:
                entry += f"（{note}）"
            lines.append(entry)

    high_mems = [
        m for m in memories
        if isinstance(m, dict)
        and str(m.get("status") or "").lower() == "approved"
        and str(m.get("confidence") or "").lower() == "high"
    ]
    if high_mems:
        lines.extend(["", "## 五、高置信度实战规则（approved / high）"])
        for m in high_mems[:12]:
            title = _clean(m.get("title") or "")
            if title:
                lines.append(f"- [high] {_clip(title, 90)}")

    return "\n".join(lines).strip() + "\n"


def main() -> None:
    content = build_knowledge_markdown()
    OUTPUT_PATH.write_text(content, encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH} ({len(content)} chars, {len(content.encode('utf-8'))} bytes)")


if __name__ == "__main__":
    main()
