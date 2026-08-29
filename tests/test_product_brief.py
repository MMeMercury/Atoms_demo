import unittest

from backend.app.agents.app_builder import generate_product_proposal
from backend.app.agents.fact_parser import extract_requirement_facts
from backend.app.agents.product_brief import ProductBrief


def ready_proposal(text: str) -> tuple[dict, str]:
    extraction = extract_requirement_facts(text).extraction
    assert extraction["validation"]["passed"], extraction["validation"]["errors"]
    result = generate_product_proposal(extraction, {}, 1)
    assert result.data is not None
    assert result.data["build_readiness"]["ready"]
    return result.data, result.content


class ProductBriefTests(unittest.TestCase):
    def test_ready_state_contains_exact_six_section_product_brief(self) -> None:
        state, content = ready_proposal("做一个金融智能投顾平台，帮助散户降低投资成本，并提供关于市场变化的建议。")
        brief = ProductBrief.model_validate(state["product_brief"])
        self.assertEqual(
            set(brief.model_dump()),
            {"productDefinition", "targetUsersAndCoreProblem", "coreCapabilities", "coreUserFlow", "nonGoals", "nonBlockingOpenItems"},
        )
        self.assertGreaterEqual(len(brief.coreCapabilities), 3)
        self.assertLessEqual(len(brief.coreCapabilities), 6)
        self.assertGreaterEqual(len(brief.nonGoals), 1)
        self.assertLessEqual(len(brief.nonGoals), 5)
        for title in ("01 产品定义", "02 目标用户与核心问题", "03 V0.1 核心能力", "04 核心用户流程", "05 V0.1 明确不做", "06 未确认但不阻塞 Build 的事项"):
            self.assertIn(title, content)

    def test_brief_does_not_expand_into_prd_or_technical_design(self) -> None:
        state, content = ready_proposal("做一个给学生使用的课程管理系统，可以查看课程并记录作业完成情况。")
        for forbidden in ("数据库设计", "API 设计", "技术架构", "安全方案", "风险管理", "测试计划", "Given", "When", "Then"):
            self.assertNotIn(forbidden, content)
        self.assertEqual(state["questions"], [])
        self.assertEqual(state["workflow_state"], "REQUIREMENT_READY")

    def test_brief_preserves_user_normalization_suggestion_and_assumption_sources(self) -> None:
        state, _ = ready_proposal("做一个金融智能投顾平台，帮助散户降低投资成本，并提供关于市场变化的建议。")
        sources = {
            item["source"]
            for values in state["product_brief"].values()
            for item in values
        }
        self.assertIn("User Fact", sources)
        self.assertIn("AI Normalization", sources)
        self.assertIn("AI Suggestion", sources)
        self.assertIn("AI Assumption", sources)

    def test_not_ready_state_does_not_pretend_to_have_confirmable_brief(self) -> None:
        extraction = extract_requirement_facts("帮我做个管理系统。").extraction
        result = generate_product_proposal(extraction, {}, 1)
        self.assertFalse(result.data["build_readiness"]["ready"])
        self.assertEqual(result.data["product_brief"], {})
        self.assertTrue(result.data["questions"])


if __name__ == "__main__":
    unittest.main()
