import unittest
from unittest.mock import patch

from backend.app.agents.app_builder import generate_product_proposal
from backend.app.agents.fact_parser import _extract_json_object, extract_requirement_facts, validate_extraction


def values_by_field(text: str) -> tuple[dict[str, list[str]], dict]:
    extraction = extract_requirement_facts(text).extraction
    if not extraction["validation"]["passed"]:
        raise AssertionError(extraction["validation"]["errors"])
    grouped: dict[str, list[str]] = {}
    for fact in extraction["validated_facts"]:
        grouped.setdefault(fact["field"], []).append(fact["value"])
        assert text[fact["evidence_start"] : fact["evidence_end"]] == fact["evidence"]
    return grouped, extraction


class FactParserRegressionTests(unittest.TestCase):
    def test_minimal_financial_platform_sentence_is_supported(self) -> None:
        text = "我要构建一个金融智能投顾平台"
        facts, extraction = values_by_field(text)
        self.assertEqual(facts, {"product_type": ["金融智能投顾平台"]})
        self.assertTrue(extraction["validation"]["passed"])

    def test_invalid_model_json_recovers_with_deterministic_parser(self) -> None:
        text = "我要构建一个金融智能投顾平台"
        with (
            patch("backend.app.agents.fact_parser.DEEPSEEK_API_KEY", "test-key"),
            patch("backend.app.agents.fact_parser._invoke_parser", side_effect=ValueError("invalid json")),
        ):
            result = extract_requirement_facts(text)
        self.assertEqual(result.mode, "local-fallback")
        self.assertEqual(result.extraction["validated_facts"][0]["value"], "金融智能投顾平台")
        self.assertTrue(result.extraction["validation"]["recovered_with_fallback"])
        self.assertEqual(result.extraction["validation"]["model_error_type"], "ValueError")

    def test_json_object_can_be_recovered_from_model_commentary(self) -> None:
        parsed = _extract_json_object('解析完成：\n```json\n{"validated_facts": []}\n```')
        self.assertEqual(parsed, {"validated_facts": []})

    def test_atoms_reference_is_resolved_without_becoming_an_assumed_feature(self) -> None:
        text = "我想生成一个Atoms类似的平台"
        with (
            patch("backend.app.agents.fact_parser.DEEPSEEK_API_KEY", "test-key"),
            patch("backend.app.agents.fact_parser._invoke_parser", side_effect=ValueError("invalid json")),
        ):
            result = extract_requirement_facts(text)
        extraction = result.extraction
        facts = {item["field"]: item["value"] for item in extraction["validated_facts"]}
        self.assertEqual(facts["product_type"], "Atoms类似的平台")
        self.assertEqual(extraction["resolved_references"][0]["canonical_name"], "Atoms")
        self.assertEqual(extraction["resolved_references"][0]["source_url"], "https://atoms.dev/ai-agents")
        self.assertEqual(extraction["ambiguities"], [])
        rendered_facts = str(extraction["validated_facts"])
        self.assertNotIn("支付", rendered_facts)
        self.assertNotIn("数据库", rendered_facts)

    def test_resolved_atoms_reference_filters_model_brand_ambiguity(self) -> None:
        text = "我想生成一个Atoms类似的平台"
        raw = {
            "validated_facts": [{
                "field": "product_type",
                "value": "Atoms类似的平台",
                "evidence": "Atoms类似的平台",
                "status": "explicit",
            }],
            "ambiguities": [{
                "expression": "Atoms",
                "reason": "无法确定具体指哪个产品或品牌",
            }],
        }
        checked = validate_extraction(raw, text)
        self.assertTrue(checked["validation"]["passed"])
        self.assertEqual(checked["ambiguities"], [])
        self.assertEqual(checked["resolved_references"][0]["category"], "AI Agent 应用生成与发布平台")

    def test_financial_advisor_sentence_is_decomposed_atomically(self) -> None:
        text = "做一个金融智能投顾平台能够帮助散户进行成本更低的投资并且提供关于市场变化的建议"
        facts, extraction = values_by_field(text)
        self.assertEqual(facts["product_type"], ["金融智能投顾平台"])
        self.assertEqual(facts["target_users"], ["散户"])
        self.assertEqual(facts["business_goal"], ["降低散户投资成本"])
        self.assertEqual(facts["explicit_feature"], ["提供市场变化建议"])
        trace = extraction["analysis_trace"]
        self.assertEqual(trace[0]["stage"], "signal_extraction")
        self.assertEqual(trace[1]["stage"], "decomposition")
        self.assertEqual(len([step for step in trace if step["stage"] == "ontology_mapping"]), 1)
        self.assertEqual(trace[-1]["stage"], "validation")
        self.assertTrue(all(set(step) == {"id", "stage", "title", "description", "fact_ids", "evidence"} for step in trace))

    def test_learning_assistant_splits_multiple_features(self) -> None:
        text = "做一个给大学生使用的AI学习助手，可以上传课程PDF进行问答，并记录每天的学习进度。"
        facts, _ = values_by_field(text)
        self.assertEqual(facts["product_type"], ["AI学习助手"])
        self.assertEqual(facts["target_users"], ["大学生"])
        self.assertEqual(
            facts["explicit_feature"],
            ["上传课程 PDF", "基于课程 PDF 问答", "记录学习进度"],
        )

    def test_refund_rule_and_metric_are_distinct(self) -> None:
        text = "做一个客服退款AI，退款金额超过500元必须转人工，希望把平均处理时间控制在30秒以内。"
        facts, _ = values_by_field(text)
        self.assertEqual(facts["product_type"], ["客服退款AI"])
        self.assertEqual(facts["business_rule"], ["退款金额超过500元必须转人工"])
        self.assertEqual(facts["success_metric"], ["平均处理时间30秒以内"])

    def test_minimal_product_does_not_invent_features(self) -> None:
        text = "做一个会员管理系统。"
        facts, extraction = values_by_field(text)
        self.assertEqual(facts, {"product_type": ["会员管理系统"]})
        rendered = str(extraction["validated_facts"])
        for forbidden in ("用户登录", "会员CRUD", "订单管理", "数据库", "权限管理"):
            self.assertNotIn(forbidden, rendered)

    def test_manual_excel_problem_maps_to_user_goal_and_feature(self) -> None:
        text = "我们的运营现在每天要手动汇总十几个Excel，我希望做一个工具自动完成这件事情。"
        facts, _ = values_by_field(text)
        self.assertEqual(facts["target_users"], ["运营人员"])
        self.assertEqual(facts["user_problem"], ["每天需要手动汇总十几个 Excel"])
        self.assertEqual(facts["business_goal"], ["自动完成 Excel 汇总"])
        self.assertEqual(facts["explicit_feature"], ["自动汇总 Excel"])

    def test_validator_rejects_whole_compound_sentence_as_product(self) -> None:
        text = "做一个金融智能投顾平台能够帮助散户进行成本更低的投资并且提供关于市场变化的建议"
        invalid = {
            "validated_facts": [{
                "field": "product_type",
                "value": text[3:],
                "evidence": text[3:],
                "status": "explicit",
            }]
        }
        checked = validate_extraction(invalid, text)
        self.assertFalse(checked["validation"]["passed"])
        self.assertTrue(any("原子拆分" in error for error in checked["validation"]["errors"]))

    def test_product_proposal_consumes_atomic_facts(self) -> None:
        text = "做一个金融智能投顾平台能够帮助散户进行成本更低的投资并且提供关于市场变化的建议"
        _, extraction = values_by_field(text)
        proposal = generate_product_proposal(extraction, {}, 1).data
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal["product_name"], "金融智能投顾平台")
        self.assertEqual(proposal["target_users"], ["散户"])
        self.assertEqual(proposal["business_goal"], "降低散户投资成本")
        self.assertIn("explicit_feature：提供市场变化建议", proposal["explicit_facts"])
        self.assertNotIn(text[3:], proposal["explicit_facts"])


if __name__ == "__main__":
    unittest.main()
