import unittest
from unittest.mock import patch

from backend.app.agents.app_builder import generate_product_proposal
from backend.app.agents.fact_parser import extract_requirement_facts
from backend.app.agents.research_resolver import resolve_references_with_research


def understand(text: str, previous: dict | None = None) -> dict:
    extraction = extract_requirement_facts(text, previous or {}).extraction
    assert extraction["validation"]["passed"], extraction["validation"]["errors"]
    return extraction


def signal_types(extraction: dict) -> set[str]:
    return {str(item["type"]) for item in extraction["signals"]}


def facts(extraction: dict, field: str) -> list[str]:
    return [str(item["value"]) for item in extraction["validated_facts"] if item["field"] == field]


class RequirementUnderstandingRegressionTests(unittest.TestCase):
    def test_a_product_input_decomposes_product_user_and_features(self) -> None:
        extraction = understand("做一个给大学生用的任务管理工具，可以创建任务、设置截止时间。")
        self.assertTrue({"PRODUCT_IDEA", "USER_GROUP", "FEATURE"}.issubset(signal_types(extraction)))
        self.assertEqual(facts(extraction, "product_type"), ["任务管理工具"])
        self.assertEqual(facts(extraction, "target_users"), ["大学生"])
        self.assertEqual(facts(extraction, "explicit_feature"), ["创建任务", "设置截止时间"])
        state = generate_product_proposal(extraction, {}, 1).data or {}
        self.assertTrue(state["build_readiness"]["ready"])

    def test_b_problem_only_input_preserves_problem_and_isolates_hypothesis(self) -> None:
        extraction = understand("月底我要手动汇总十几个Excel，很麻烦。")
        self.assertEqual(facts(extraction, "user_problem"), ["需要手动汇总多个 Excel 文件"])
        self.assertEqual(facts(extraction, "product_type"), [])
        self.assertIn("Excel 自动汇总工具", extraction["candidate_assumptions"][0]["claim"])
        self.assertFalse(any(item["status"] == "inferred" for item in extraction["confirmed_facts"]))
        state = generate_product_proposal(extraction, {}, 1).data or {}
        self.assertFalse(state["build_readiness"]["ready"])
        self.assertIn("合并后的 Excel", state["questions"][0]["question"])

    def test_c_ambiguous_management_system_has_one_product_branch_question(self) -> None:
        extraction = understand("我想做个管理系统。")
        self.assertEqual(facts(extraction, "product_type"), ["管理系统"])
        self.assertTrue(any(item["expression"] == "管理系统" for item in extraction["ambiguities"]))
        state = generate_product_proposal(extraction, {}, 1).data or {}
        self.assertFalse(state["build_readiness"]["ready"])
        self.assertEqual(len(state["questions"]), 1)

    def test_d_workflow_input_keeps_rule_and_lightweight_relations(self) -> None:
        extraction = understand("客服收到退款申请后，如果超过500元就让主管确认。")
        self.assertTrue({"USER_GROUP", "WORKFLOW", "BUSINESS_RULE"}.issubset(signal_types(extraction)))
        self.assertEqual(facts(extraction, "business_rule"), ["退款金额超过500元需要主管确认"])
        self.assertEqual(len(extraction["relations"]), 3)
        self.assertEqual(extraction["relations"][0], {"subject": "客服", "relation": "receives", "object": "退款申请"})
        state = generate_product_proposal(extraction, {}, 1).data or {}
        self.assertFalse(state["build_readiness"]["ready"])
        self.assertEqual(state["questions"][0]["decision_id"], "product_direction")

    def test_e_reference_product_requires_official_source(self) -> None:
        official = [{"title": "Notion – Your connected workspace", "url": "https://www.notion.so/product", "snippet": "Write, plan, and organize."}]
        with (
            patch("backend.app.agents.research_resolver.RESEARCH_PROVIDER", "tavily"),
            patch("backend.app.agents.research_resolver.TAVILY_API_KEY", "test-key"),
            patch("backend.app.agents.research_resolver._provider_search", return_value=official),
        ):
            context = resolve_references_with_research("做一个像 Notion 的东西，但只管理实验记录。")
        self.assertEqual(context["resolved_references"][0]["verification_status"], "verified_official")
        self.assertEqual(context["resolved_references"][0]["official_source_count"], 1)

        with (
            patch("backend.app.agents.research_resolver.RESEARCH_PROVIDER", "auto"),
            patch("backend.app.agents.research_resolver.TAVILY_API_KEY", ""),
            patch("backend.app.agents.research_resolver.SERPER_API_KEY", ""),
            patch("backend.app.agents.research_resolver.BING_SEARCH_API_KEY", ""),
        ):
            extraction = understand("做一个像 Notion 的东西，但只管理实验记录。")
        self.assertEqual(facts(extraction, "explicit_feature"), ["管理实验记录"])
        self.assertEqual(extraction["unmapped_facts"][0]["signal_type"], "REFERENCE_PRODUCT")
        self.assertTrue(extraction["unresolved_references"])
        state = generate_product_proposal(extraction, {}, 1).data or {}
        self.assertEqual(state["questions"][0]["decision_id"], "reference_identity")

    def test_f_correction_updates_user_without_losing_correction_signal(self) -> None:
        previous = {"validated_facts": [{"field": "target_users", "value": "学生"}]}
        extraction = understand("不是给学生，是给老师用。", previous)
        self.assertTrue({"CORRECTION", "USER_GROUP"}.issubset(signal_types(extraction)))
        self.assertEqual(facts(extraction, "target_users"), ["老师"])
        self.assertEqual(extraction["corrections"][0]["previous_value"], "学生")
        self.assertEqual(extraction["corrections"][0]["new_value"], "老师")

    def test_g_rejections_are_explicit_exclusions_not_features(self) -> None:
        extraction = understand("不需要登录，也不要数据库。")
        self.assertEqual(signal_types(extraction), {"REJECTION"})
        self.assertEqual(facts(extraction, "out_of_scope"), ["不需要登录", "不要数据库"])
        self.assertEqual(facts(extraction, "explicit_feature"), [])

    def test_h_mixed_input_preserves_preference_as_unmapped(self) -> None:
        extraction = understand("做个给餐厅老板用的AI，可以看订单，退款超过500元要主管确认，而且界面简单一点。")
        self.assertTrue({"PRODUCT_IDEA", "USER_GROUP", "FEATURE", "BUSINESS_RULE", "PREFERENCE"}.issubset(signal_types(extraction)))
        self.assertEqual(facts(extraction, "product_type"), ["AI"])
        self.assertEqual(facts(extraction, "target_users"), ["餐厅老板"])
        self.assertEqual(facts(extraction, "explicit_feature"), ["看订单"])
        self.assertEqual(facts(extraction, "business_rule"), ["退款金额超过500元需要主管确认"])
        self.assertTrue(any(item["signal_type"] == "PREFERENCE" and item["claim"] == "界面保持简单" for item in extraction["unmapped_facts"]))

    def test_preference_example_is_not_forced_into_constraint(self) -> None:
        extraction = understand("界面想像 Linear，但是简单一点。")
        self.assertEqual(extraction["validated_facts"], [])
        self.assertTrue(any(item["claim"] == "界面风格参考 Linear，但复杂度更低" for item in extraction["unmapped_facts"]))

    def test_research_failure_never_creates_verified_reference(self) -> None:
        non_official = [{"title": "Notion review", "url": "https://en.wikipedia.org/wiki/Notion", "snippet": "review"}]
        with (
            patch("backend.app.agents.research_resolver.RESEARCH_PROVIDER", "tavily"),
            patch("backend.app.agents.research_resolver.TAVILY_API_KEY", "test-key"),
            patch("backend.app.agents.research_resolver._provider_search", return_value=non_official),
        ):
            context = resolve_references_with_research("做一个像 Notion 的东西")
        self.assertEqual(context["resolved_references"], [])
        self.assertEqual(context["unresolved_references"][0]["resolution"], "official_source_not_found")

    def test_research_prefers_product_page_over_release_noise(self) -> None:
        results = [
            {"title": "Notion Releases", "url": "https://www.notion.com/releases", "snippet": "Developer portal and release notes"},
            {"title": "Notion – Your connected workspace", "url": "https://www.notion.com/product", "snippet": "Write, plan, and organize."},
        ]
        with (
            patch("backend.app.agents.research_resolver.RESEARCH_PROVIDER", "tavily"),
            patch("backend.app.agents.research_resolver.TAVILY_API_KEY", "test-key"),
            patch("backend.app.agents.research_resolver._provider_search", return_value=results),
        ):
            context = resolve_references_with_research("做一个像 Notion 的东西")
        resolved = context["resolved_references"][0]
        self.assertEqual(resolved["source_url"], "https://www.notion.com/product")
        self.assertNotIn("Developer portal", resolved["summary"])
        self.assertIn("notion.com 官方域名", resolved["summary"])

    def test_low_value_official_page_links_to_canonical_origin(self) -> None:
        results = [{"title": "Notion Releases", "url": "https://www.notion.com/releases", "snippet": "Noisy release text"}]
        with (
            patch("backend.app.agents.research_resolver.RESEARCH_PROVIDER", "tavily"),
            patch("backend.app.agents.research_resolver.TAVILY_API_KEY", "test-key"),
            patch("backend.app.agents.research_resolver._provider_search", return_value=results),
        ):
            context = resolve_references_with_research("做一个像 Notion 的东西")
        resolved = context["resolved_references"][0]
        self.assertEqual(resolved["source_url"], "https://www.notion.com/")
        self.assertEqual(resolved["evidence_url"], "https://www.notion.com/releases")

    def test_product_proposal_recovers_when_model_returns_no_json(self) -> None:
        extraction = understand("做一个给大学生用的任务管理工具，可以创建任务。")
        with (
            patch("backend.app.agents.app_builder.DEEPSEEK_API_KEY", "test-key"),
            patch("backend.app.agents.app_builder._invoke", return_value="我已经完成需求分析，但这里没有 JSON。"),
        ):
            result = generate_product_proposal(extraction, {}, 1)
        self.assertEqual(result.mode, "local-fallback")
        self.assertIsNotNone(result.data)
        state = result.data or {}
        self.assertTrue(state["proposal_recovery"]["recovered_with_fallback"])
        self.assertEqual(state["proposal_recovery"]["model_error_type"], "ValueError")
        self.assertEqual(state["product_name"], "任务管理工具")


if __name__ == "__main__":
    unittest.main()
