import unittest

from backend.app.agents.app_builder import generate_product_proposal
from backend.app.agents.build_readiness import MAX_CLARIFICATION_ROUNDS, evaluate_build_readiness
from backend.app.agents.fact_parser import extract_requirement_facts


def proposal_for(text: str, previous_state: dict | None = None, round_number: int = 1) -> dict:
    extraction = extract_requirement_facts(text, (previous_state or {}).get("fact_extraction") or {}).extraction
    assert extraction["validation"]["passed"], extraction["validation"]["errors"]
    result = generate_product_proposal(extraction, previous_state or {}, round_number)
    assert result.data is not None
    return result.data


class BuildReadinessTests(unittest.TestCase):
    def test_case_a_generic_management_system_keeps_one_blocking_question(self) -> None:
        state = proposal_for("帮我做个管理系统。")
        gate = state["build_readiness"]
        self.assertFalse(gate["ready"])
        self.assertEqual(state["workflow_state"], "CLARIFY")
        self.assertEqual(len(gate["blockingQuestions"]), 1)
        self.assertIn("管理或处理什么对象", gate["blockingQuestions"][0]["question"])

    def test_case_b_student_course_system_is_ready_without_schema_completion(self) -> None:
        state = proposal_for("做一个给学生用的课程管理系统，可以查看课程、记录作业完成情况。")
        gate = state["build_readiness"]
        self.assertTrue(gate["ready"])
        self.assertEqual(gate["blockingQuestions"], [])
        self.assertEqual(state["questions"], [])
        self.assertEqual(state["workflow_state"], "REQUIREMENT_READY")
        self.assertIn("business_rule", gate["nonBlockingMissingFields"])

    def test_case_c_financial_advisor_is_ready_at_confidence_088(self) -> None:
        state = proposal_for("做一个金融智能投顾平台，帮助散户降低投资成本，并提供市场变化建议。")
        gate = state["build_readiness"]
        self.assertTrue(gate["ready"])
        self.assertEqual(gate["confidence"], 0.88)
        self.assertEqual(gate["blockingQuestions"], [])
        self.assertIn("business_rule", gate["nonBlockingMissingFields"])
        self.assertIn("success_metric", gate["nonBlockingMissingFields"])
        self.assertTrue(any("默认不实现登录" in item for item in state["assumptions"]))

    def test_case_d_round_three_stops_when_core_direction_is_known(self) -> None:
        extraction = extract_requirement_facts("做一个课程管理系统，可以查看课程。 ").extraction
        draft_state = {
            "product_name": "课程管理系统",
            "target_users": [],
            "user_problem": "待确认",
            "business_goal": "待确认",
            "candidate_modules": [{"name": "查看课程", "source": "用户明确"}],
            "conflicts": [],
            "clarification_fact_counts": [1, 1],
        }
        gate, _ = evaluate_build_readiness(extraction, draft_state, draft_state, MAX_CLARIFICATION_ROUNDS)
        self.assertTrue(gate.ready)
        self.assertEqual(gate.blockingQuestions, [])
        self.assertIn("最多 3 轮", gate.reason)

    def test_missing_fields_alone_never_force_questions(self) -> None:
        state = proposal_for("做一个给学生用的课程管理系统，可以查看课程、记录作业完成情况。")
        self.assertGreater(len(state["fact_extraction"]["missing_fields"]), 0)
        self.assertTrue(state["ready_for_document"])
        self.assertEqual(state["questions"], [])


if __name__ == "__main__":
    unittest.main()
