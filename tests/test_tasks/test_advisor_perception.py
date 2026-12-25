"""V4 感知和外部知识库的离线测试。"""

import subprocess
import sys
from pathlib import Path

import pytest

from tasks.weekly.currency_advisor.perception import (
    KnowledgeBase, VisionGate, choice_annotations, infer_recipes, normalize_name,
    repair_experience, reverse_recipes, verify_hp, vote_numeric,
)


def test_vote_counts_distinct_frames_and_rejects_ties():
    assert vote_numeric([("a", 91), ("a", 91), ("b", 9)]) is None
    assert vote_numeric([("a", 91), ("a", 91), ("b", 91), ("c", 9)]) == 91
    assert vote_numeric([("a", 91), ("a", 9), ("b", None)]) is None
    assert vote_numeric([]) is None


@pytest.mark.parametrize(("text", "expected"), [
    ("12/40", (12, 40)), ("12140", (12, 40)), ("12I40", (12, 40)),
    ("１２／４０", (12, 40)), ("50/40", None), ("0/0", None),
    ("11140", None), ("bad", None),
    ("32784", (32, 84)), ("12740", (12, 40)), ("17140", None), ("72/84", (72, 84)),
])
def test_repair_experience(text, expected):
    assert repair_experience(text) == expected


@pytest.mark.parametrize(("narrow", "wide", "expected"), [
    (9, 91, 91), (1, 61, 61), (1, 1, 1), (9, 61, None),
    (9, None, None), (91, 9, 91), (None, 91, 91), (151, 999, None),
])
def test_hp(narrow, wide, expected):
    assert verify_hp(narrow, wide) == expected


def test_names_keep_identity_suffix():
    assert normalize_name("键山雏") == "开拓者"
    assert normalize_name("键山") == "开拓者"
    assert normalize_name("重铸器") == "冶金炉"
    assert normalize_name("开拓者·特权") == "开拓者·特权"
    aliases = {"错误名": "正确名"}
    assert normalize_name(" 角色•特权 ", aliases) == "角色·特权"
    assert normalize_name("错误名", aliases) == "正确名"
    assert normalize_name("角色") != normalize_name("角色·特权")


def test_upstream_recipes_and_duplicate_parts():
    from tasks.weekly.currency_wars_equipment import A820_RECIPES

    reverse = reverse_recipes(A820_RECIPES)
    assert reverse["反重力皮靴"] == ("轮滑鞋", "轮滑鞋")
    assert set(reverse["火力风暴潮"]) == {"折叠小刀", "轮滑鞋"}
    one = infer_recipes(["轮滑鞋"], A820_RECIPES)
    assert frozenset(("轮滑鞋",)) not in one
    two = infer_recipes(["轮滑鞋", "轮滑鞋", "折叠小刀"], A820_RECIPES)
    assert two[frozenset(("轮滑鞋",))] == "反重力皮靴"
    assert two[frozenset(("轮滑鞋", "折叠小刀"))] == "火力风暴潮"
    assert reverse_recipes({frozenset("a"): "同名", frozenset("ab"): "同名"}) == {}


def test_low_hp_removes_only_book_annotation():
    text = "奖励金币（未解锁图鉴）"
    assert choice_annotations(text, 40) == "奖励金币"
    assert choice_annotations(text, 41) == text
    assert choice_annotations(text, None) == text


def test_vision_allowlist_and_image_limits():
    gate = VisionGate()
    assert not gate.allow("normal_preparation", 1, 1)
    assert not gate.request_image(1, 1)
    assert not gate.allow("missing_enemy_affix", 1, 2)
    assert gate.allow("missing_enemy_affix", 1, 1, first_node=True)
    assert not gate.allow("missing_enemy_affix", 1, 2, first_node=True)
    assert gate.allow("missing_enemy_affix", 2, 1, first_node=True)
    assert gate.allow("unknown_choice", 1, 1)
    assert not gate.allow("unknown_choice", 1, 1)
    assert gate.request_image(1, 1, vlm_failed=True, reason="unknown_choice")
    assert not gate.request_image(1, 1, explicit=True)
    gate.image_failed(1, 2)
    assert not gate.request_image(1, 2, explicit=True)
    assert gate.request_image(1, 3, explicit=True)


def test_external_kb_and_health_command(tmp_path):
    events, encounters = tmp_path / "events.md", tmp_path / "encounters.md"
    events.write_text("# 事件\n## 测试事件\n选择后获得金币。\n", encoding="utf-8")
    encounters.write_text("| 名称 | 效果 |\n| --- | --- |\n| 测试遭遇 | 获得装备 |\n", encoding="utf-8")
    kb = KnowledgeBase.load(events, encounters)
    assert kb.lookup("测试事件") == "选择后获得金币。"
    assert kb.lookup("测试遭遇") == "获得装备"
    assert kb.lookup("不存在") is None
    command = [sys.executable, "scripts/check_kb_health.py", "--events", str(events), "--encounters", str(encounters)]
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0 and "2 个条目" in result.stdout
    encounters.unlink()
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 1 and str(encounters) in result.stderr
    with pytest.raises(FileNotFoundError):
        KnowledgeBase.load(events, encounters)


def test_empty_and_conflicting_kb_rejected(tmp_path):
    a, b = tmp_path / "a.md", tmp_path / "b.md"
    a.write_text("## 同名\n内容一", encoding="utf-8")
    b.write_text("## 同名\n内容二", encoding="utf-8")
    with pytest.raises(ValueError, match="重名"):
        KnowledgeBase.load(a, b)
    b.write_text("# 空文件", encoding="utf-8")
    with pytest.raises(ValueError, match="没有可索引"):
        KnowledgeBase.load(a, b)


def test_health_command_environment_paths(tmp_path):
    import os

    events, encounters = tmp_path / "starrail_cw_notebook_kb.md", tmp_path / "s2add.md"
    events.write_text("## 事件\n事件内容", encoding="utf-8")
    encounters.write_text("## 遭遇\n遭遇内容", encoding="utf-8")
    env = dict(os.environ, M7A_ADVISOR_EVENTS_KB=str(events),
               M7A_ADVISOR_ENCOUNTERS_KB=str(encounters))
    command = [sys.executable, "scripts/check_kb_health.py"]
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    assert result.returncode == 0 and "2 个条目" in result.stdout
    events.unlink()
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    assert result.returncode == 1 and str(events) in result.stderr
