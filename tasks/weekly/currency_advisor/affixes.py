"""敌方词缀的证据、位面作用域和洗除。数量不能替代名称。"""

import re


def parse_affixes(lines):
    """只接受指明敌方的标题行，不从羁绊、攻略或词缀数量猜测名称。"""
    names = []
    for line in lines:
        match = re.fullmatch(r"(?:敌人|敌方)(?:词缀|词条)[：:]\s*(.+)", line.strip())
        if not match:
            continue
        for item in re.split(r"[、，,；;]", match[1]):
            name = item.strip()
            if (not re.fullmatch(r"[\u3400-\u9fff][\u3400-\u9fff·Ⅰ-Ⅹ]{1,15}", name)
                    or name in ("未知", "暂无", "未识别", "无词缀", "无词条", "敌人词缀") or name in names):
                return ()
            names.append(name)
    return tuple(names) if len(names) <= 9 else ()


def current_effects(effects, stage):
    """换位面失效。职级页计数保留用于核对，具名基线只用于第一位面。"""
    result = dict(effects or {})
    plane = (stage or "").partition("-")[0]
    if not plane.isdecimal():
        return result
    if result.get("plane") not in (None, plane):
        result = {"rank": result["rank"]} if "rank" in result else {}
    rank = result.get("rank", {})
    if plane == "1" and rank.get("affixes") and "affixes" not in result and "cleansed" not in result:
        result.update(plane=plane, affixes=rank["affixes"], source="rank")
    return result


def observed_effects(effects, stage, names, source):
    result = current_effects(effects, stage)
    plane = (stage or "").partition("-")[0]
    count = result.get("affix_count", result.get("rank", {}).get("affix_count"))
    if names and plane.isdecimal() and (count is None or len(names) == count):
        result.update(plane=plane, affixes=list(names), source=source)
    return result


def missing(effects):
    return ("affixes" not in effects
            and effects.get("affix_count", effects.get("rank", {}).get("affix_count")) != 0)


def cleanse(effects, before, name):
    """只有已验证的洗除才改变当前列表，残缺卡片不能补全原词缀。"""
    stage = before["stage"]
    result = current_effects(effects, stage)
    plane = stage.partition("-")[0]
    if not plane.isdecimal():
        plane = result.get("plane", "")
    names = result.get("affixes", [])
    count = result.get("affix_count", result.get("rank", {}).get("affix_count"))
    if plane:
        result["plane"] = plane
    if not names and count == len(before["choices"]):
        names = before["choices"]
    if name in names and plane:
        names = [item for item in names if item != name]
        result.update(plane=plane, affixes=names, affix_count=len(names), source="cleanse")
    else:
        result.pop("affixes", None)
        result.pop("source", None)
        if count:
            result["affix_count"] = count - 1
    result["cleansed"] = name
    return result
