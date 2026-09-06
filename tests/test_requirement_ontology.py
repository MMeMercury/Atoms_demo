import json
from pathlib import Path
import unittest
from unittest.mock import patch

from backend.app.agents.fact_parser import extract_requirement_facts, validate_extraction
from backend.app.requirements.ontology import ONTOLOGY, FIELDS
from backend.app.requirements.state import merge_requirement_state

CASES = json.loads(Path(__file__).with_name("requirement_ontology_cases.json").read_text())

def evaluate():
    total = matched = predictions = unsupported = 0
    details = []
    with patch("backend.app.agents.fact_parser.DEEPSEEK_API_KEY", ""):
        for case in CASES:
            result = extract_requirement_facts(case["text"]).extraction
            expected = {(x["field"], x["value"]) for x in case["expected"]}
            actual = {(x["field"], x["value"]) for x in result["validated_facts"]}
            actual |= {("UNMAPPED", x["claim"]) for x in result["unmapped_facts"]}
            gold = {x for x in expected if x[0] != "UNMAPPED"}
            mapped = {x for x in actual if x[0] != "UNMAPPED"}
            total += len(gold)
            matched += len(gold & mapped)
            predictions += len(mapped)
            # Exact value annotations define supported output meaning. Wrong
            # fields count as precision errors, novel values as unsupported.
            unsupported += sum(value not in {v for _, v in expected} for _, value in mapped)
            details.append({"id":case["id"], "passed":actual == expected and result["validation"]["passed"], "actual":sorted(actual), "expected":sorted(expected), "errors":result["validation"]["errors"]})
    return {"mode":"deterministic local fallback; no live model", "cases":len(CASES), "expected_mapped_facts":total, "predicted_mapped_facts":predictions, "matched_facts":matched, "mapping_coverage":matched/total, "field_mapping_precision":matched/predictions if predictions else 0, "unsupported_inference_rate":unsupported/predictions if predictions else 0, "details":details}

class OntologyTests(unittest.TestCase):
    def test_contract(self):
        self.assertEqual({x["key"] for x in ONTOLOGY["categories"]}, {"USER","GOAL","FUNCTION","CONSTRAINT","RULE","PRIORITY","SCOPE","UNMAPPED"})
        for field in FIELDS.values():
            self.assertTrue({"key","name","description","value_type","allow_multiple","examples","counter_examples"} <= field.keys())
            self.assertGreaterEqual(len(field["examples"]), 2)
            self.assertGreaterEqual(len(field["counter_examples"]), 2)

    def test_regression_metrics(self):
        report=evaluate()
        self.assertGreaterEqual(report["mapping_coverage"], .9, report)
        self.assertGreaterEqual(report["field_mapping_precision"], .9, report)
        self.assertLessEqual(report["unsupported_inference_rate"], .05, report)
        self.assertTrue(all(x["passed"] for x in report["details"]), report["details"])

    def test_uncertain_and_inferred_claims_are_separate(self):
        text="添加任务"
        claims=[dict(claim=text,evidence=text,signal_type="FEATURE",status="explicit",confidence=.4),dict(claim="添加提醒",evidence=text,signal_type="FEATURE",status="inferred",confidence=.9)]
        output=validate_extraction({"semantic_claims":claims},text)
        self.assertEqual(output["validated_facts"], [])
        self.assertEqual(len(output["unmapped_facts"]),1)
        self.assertEqual(len(output["candidate_assumptions"]),1)

    def test_uncertain_model_mapping_is_not_overridden(self):
        text="支持添加任务"
        with patch("backend.app.agents.fact_parser.DEEPSEEK_API_KEY", "test"), patch("backend.app.agents.fact_parser._invoke_parser", return_value={"semantic_claims":[dict(claim=text,evidence=text,signal_type="FEATURE",status="explicit",confidence=.4)]}):
            result=extract_requirement_facts(text)
        self.assertEqual(result.mode,"langchain")
        self.assertEqual(result.extraction["validated_facts"],[])
        self.assertEqual(result.extraction["unmapped_facts"][0]["claim"],text)

    def test_exclusions_do_not_enable_build_services(self):
        from backend.app.agents.app_builder import generate_product_proposal
        from backend.app.agents.agentic_generation import generate_build_spec
        extraction=extract_requirement_facts("做一个给学生使用的任务管理工具，可以添加任务；不需要登录；不要数据库").extraction
        state=generate_product_proposal(extraction,{},1).data
        spec=generate_build_spec(state)
        self.assertFalse(spec.prototypeConstraints.authentication)
        self.assertFalse(spec.prototypeConstraints.database)
        self.assertIn("不需要登录",spec.nonGoals)

    def test_merge_keeps_unknown_and_provenance(self):
        first=extract_requirement_facts("支持上传文件；像那种感觉").extraction
        second=extract_requirement_facts("目标用户是大学生").extraction
        merged=merge_requirement_state(second,{"fact_extraction":first})
        self.assertEqual(len(merged["validated_facts"]),2)
        self.assertEqual(len(merged["unmapped_facts"]),1)
        for fact in merged["validated_facts"]:
            self.assertEqual(fact["source_text"][fact["evidence_start"]:fact["evidence_end"]],fact["evidence"])

if __name__ == "__main__":
    print(json.dumps(evaluate(),ensure_ascii=False,indent=2))
