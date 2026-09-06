import json
from pathlib import Path
import unittest
from pydantic import ValidationError
from backend.app.agents.global_intent_router import route_intent, RoutingContext, IntentRoute, WORKFLOWS

CASES=json.loads(Path(__file__).with_name("global_intent_cases.json").read_text())

def evaluate(cases=CASES):
    labels=list(WORKFLOWS)
    confusion={gold:{pred:0 for pred in labels} for gold in labels}
    details=[]
    for case in cases:
        prediction=route_intent(case["text"],RoutingContext.model_validate(case.get("context",{})))
        confusion[case["expected"]][prediction.primary_intent]+=1
        details.append({"id":case["id"],"expected":case["expected"],"actual":prediction.primary_intent,"correct":prediction.primary_intent==case["expected"],"secondary":prediction.secondary_intent})
    scores={}
    for label in labels:
        tp=confusion[label][label]
        fp=sum(confusion[other][label] for other in labels if other!=label)
        fn=sum(confusion[label][other] for other in labels if other!=label)
        scores[label]={"support":sum(confusion[label].values()),"precision":tp/(tp+fp) if tp+fp else 0,"recall":tp/(tp+fn) if tp+fn else 0,"f1":2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0}
    req=scores["REQUIREMENT"]["support"];code=scores["CODING"]["support"]
    return {"samples":len(cases),"mode":"deterministic baseline; manually annotated regression set, not blind evaluation", "macro_f1":sum(v["f1"] for v in scores.values())/3,"per_class":scores,"confusion_matrix":confusion,"requirement_to_coding_rate":confusion["REQUIREMENT"]["CODING"]/req if req else 0,"coding_to_requirement_rate":confusion["CODING"]["REQUIREMENT"]/code if code else 0,"cross_route_rate":(confusion["REQUIREMENT"]["CODING"]+confusion["CODING"]["REQUIREMENT"])/(req+code) if req+code else 0,"unknown_abstentions_on_known":confusion["REQUIREMENT"]["UNKNOWN"]+confusion["CODING"]["UNKNOWN"],"details":details}

class GlobalIntentRouterTests(unittest.TestCase):
    def test_macro_f1_and_cross_routing(self):
        report=evaluate()
        self.assertGreaterEqual(report["samples"],100)
        self.assertGreaterEqual(report["macro_f1"],.9,report)
        self.assertLess(report["requirement_to_coding_rate"],.05,report)
        self.assertLess(report["coding_to_requirement_rate"],.05,report)
        self.assertLess(report["cross_route_rate"],.05,report)

    def test_secondary_intents(self):
        for case in CASES:
            if "secondary" in case:
                with self.subTest(text=case["text"]):
                    self.assertEqual(route_intent(case["text"]).secondary_intent,case["secondary"])

    def test_unknown_never_guesses_from_workspace_only(self):
        for text in ["继续","改一下","React","这个不对"]:
            route=route_intent(text,RoutingContext(has_workspace=True))
            self.assertEqual(route.primary_intent,"UNKNOWN")
            self.assertLessEqual(route.confidence,.5)
            self.assertEqual(route.workflow,"CLARIFICATION")

    def test_planning_does_not_trigger_coding_from_technical_terms(self):
        for text in ["必须使用React作为技术约束","只讨论接口需求，暂不编写代码","需求中不要添加数据库"]:
            self.assertEqual(route_intent(text).primary_intent,"REQUIREMENT")

    def test_explicit_choice(self):
        self.assertEqual(route_intent("改一下",selected_intent="CODING").primary_intent,"CODING")
        with self.assertRaises(ValueError):route_intent("改一下",selected_intent="INVALID")

    def test_serializable_schema_and_validation(self):
        route=route_intent("编写函数")
        self.assertEqual(IntentRoute.model_validate_json(route.model_dump_json()),route)
        self.assertIn("primary_intent",IntentRoute.model_json_schema()["required"])
        payload=route.model_dump();payload["workflow"]="CLARIFICATION"
        with self.assertRaises(ValidationError):IntentRoute.model_validate(payload)

    def test_blank_and_oversize(self):
        for text in ["", "  ", "x"*5001]:
            with self.assertRaises(ValueError):route_intent(text)

    def test_short_answer_requires_question_context(self):
        self.assertEqual(route_intent("大学生").primary_intent,"UNKNOWN")
        self.assertEqual(route_intent("大学生",RoutingContext(requirement_question_pending=True,answer_options=["大学生"])).primary_intent,"REQUIREMENT")

    def test_metric_formula_counts_unknown_errors(self):
        report=evaluate([{"id":"r","text":"你好","expected":"REQUIREMENT"},{"id":"c","text":"写代码","expected":"CODING"},{"id":"u","text":"继续","expected":"UNKNOWN"}])
        self.assertEqual(report["unknown_abstentions_on_known"],1)
        self.assertAlmostEqual(report["macro_f1"],(0+1+2/3)/3)

    def test_programming_product_is_requirement(self):
        self.assertEqual(route_intent("我想做一个支持编写代码的学习工具").primary_intent,"REQUIREMENT")
        self.assertEqual(route_intent("不需要写代码，先梳理目标用户").primary_intent,"REQUIREMENT")

    def test_coding_first_mixed_request(self):
        route=route_intent("先解释代码，再确认需求")
        self.assertEqual(route.primary_intent,"CODING")
        self.assertEqual(route.secondary_intent,"REQUIREMENT")
