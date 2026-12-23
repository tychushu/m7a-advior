"""Regression checks for Pure-V4 advisor prompt and knowledge attachment rules."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADVISOR_TXT = ROOT / "extension" / "advisor.txt"
BUILD_TOOL = ROOT / "tools" / "build_advisor_knowledge.py"

FORBIDDEN_WORDING = "兜底清仓"


def _load_build_tool():
    spec = importlib.util.spec_from_file_location("build_advisor_knowledge", BUILD_TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AdvisorKnowledgeWordingTests(unittest.TestCase):
    def test_build_output_contains_no_local_clear_fallback(self):
        content = _load_build_tool().build_knowledge_markdown()
        self.assertIsInstance(content, str)
        self.assertTrue(content.strip())
        self.assertNotIn(FORBIDDEN_WORDING, content)

    def test_advisor_prompt_is_pure_v4_and_preserves_guardrails(self):
        text = ADVISOR_TXT.read_text(encoding="utf-8")
        self.assertNotIn(FORBIDDEN_WORDING, text)
        self.assertNotIn("[SR-ADV2]", text)
        self.assertNotIn("[SR-ADV3]", text)
        self.assertNotIn("node_auth", text)
        self.assertIn("{{SESSION_TIME}}", text)
        self.assertIn("t、ms、rg、ops", text)
        self.assertIn("allowed", text)
        self.assertIn("image", text)
        self.assertIn("context.objectives", text)
        self.assertIn("BENCH_FULL", text)
        self.assertIn("prep_plan", text)

    def test_content_js_renders_session_time_and_pure_v4_parser(self):
        content_js = (ROOT / "extension" / "content.js").read_text(encoding="utf-8")
        self.assertIn("formatSessionTime", content_js)
        self.assertIn("renderPromptTemplate", content_js)
        self.assertIn("[SR-ADV-SETUP ${sessionTime}]", content_js)
        self.assertIn("parseAdviceV4", content_js)
        self.assertIn("state.allowed", content_js)
        self.assertNotIn("parseAdviceV2", content_js)
        self.assertNotIn("parseAdviceV3", content_js)


if __name__ == "__main__":
    unittest.main()
