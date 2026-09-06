import json
from pathlib import Path
import unittest
from pydantic import ValidationError
from backend.app.requirements.dialogue_act_schema import ACT_DEFINITIONS, DialogueAct, DialogueActBatch, RequirementTarget
from backend.app.requirements.dialogue_act_classifier import classify_dialogue_acts

CASES = json.loads(Path(__file__).with_name("dialogue_act_cases.json").read_text())

def evaluate():
    details=[]
    for case in CASES:
        context=[RequirementTarget.model_validate(t) for t in case.get("targets",[])]
        batch=classify_dialogue_acts(case["text"],context)
        actual=[a.act for a in batch.acts]
        details.append({"id":case["id"],"text":case["text"],"expected":case["expected"],"actual":actual,"correct":actual==case["expected"]})
    correct=sum(row["correct"] for row in details)
    return {"mode":"deterministic rule baseline; manually annotated regression set, not a blind evaluation", "metric":"exact ordered act sequence per input; UNKNOWN included", "samples":len(details),"correct":correct,"act_classification_accuracy":correct/len(details),"details":details}

class DialogueActTests(unittest.TestCase):
    def test_accuracy(self):
        report=evaluate()
        self.assertGreaterEqual(report["samples"],30)
        self.assertGreaterEqual(report["act_classification_accuracy"],.9,report)

    def test_every_act_has_three_executable_examples(self):
        for act,definition in ACT_DEFINITIONS.items():
            self.assertTrue(definition["definition"])
            self.assertGreaterEqual(len(definition["examples"]),3)
            for text in definition["examples"]:
                with self.subTest(act=act,text=text):
                    self.assertEqual([x.act for x in classify_dialogue_acts(text).acts],[act])

    def test_all_samples_retain_source_and_roundtrip(self):
        for case in CASES:
            batch=classify_dialogue_acts(case["text"])
            self.assertEqual(DialogueActBatch.model_validate_json(batch.model_dump_json()),batch)
            for act in batch.acts:
                span=act.source_span
                self.assertEqual(case["text"][span.start:span.end],span.text)

    def test_multiple_acts(self):
        self.assertEqual([a.act for a in classify_dialogue_acts("新增搜索并删除登录，然后确认报表").acts],["ADD","REMOVE","CONFIRM"])

    def test_defer_keeps_future_and_is_not_removal(self):
        act=classify_dialogue_acts("登录以后再做").acts[0]
        self.assertEqual((act.act,act.scope),("DEFER","FUTURE"))

    def test_negative_context_distinguishes_remove_and_reject(self):
        for status,expected in [("CONFIRMED","REMOVE"),("PROPOSED","REJECT")]:
            act=classify_dialogue_acts("不要登录",[RequirementTarget(id="login",text="登录",status=status)]).acts[0]
            self.assertEqual(act.act,expected)
            self.assertEqual(act.target_id,"login")
            self.assertFalse(act.needs_resolution)

    def test_no_arbitrary_pronoun_resolution(self):
        targets=[RequirementTarget(id="x",text="登录",status="CONFIRMED")]
        act=classify_dialogue_acts("删除这个功能",targets).acts[0]
        self.assertTrue(act.needs_resolution)
        self.assertIsNone(act.target_id)

    def test_ambiguous_duplicate_target(self):
        targets=[RequirementTarget(id=str(i),text="登录",status="CONFIRMED") for i in (1,2)]
        act=classify_dialogue_acts("删除登录",targets).acts[0]
        self.assertTrue(act.needs_resolution)
        self.assertIsNone(act.target_id)

    def test_modify_preserves_old_and_new(self):
        act=classify_dialogue_acts("把目标用户从教师改为学生").acts[0]
        self.assertEqual(act.target_text,"目标用户从教师")
        self.assertEqual(act.replacement,"学生")

    def test_relative_priority_not_invented(self):
        act=classify_dialogue_acts("优先实现搜索").acts[0]
        self.assertEqual(act.act,"PRIORITIZE")
        self.assertEqual(act.priority,"UNSPECIFIED")

    def test_unknown_low_confidence(self):
        for text in ["再看看吧","也许增加登录","不要删除登录","是否取消搜索？","删除登录？"]:
            with self.subTest(text=text):
                act=classify_dialogue_acts(text).acts[0]
                self.assertEqual(act.act,"UNKNOWN")
                self.assertLessEqual(act.confidence,.5)

    def test_schema_guards(self):
        payload=classify_dialogue_acts("登录以后再做").model_dump()
        for key,value in [("scope","V0"),("act","INVALID"),("confidence",1.5),("replacement","x")]:
            item=dict(payload["acts"][0]);item[key]=value
            with self.subTest(key=key), self.assertRaises(ValidationError):
                DialogueAct.model_validate(item)
        del payload["acts"][0]["source_span"]
        with self.assertRaises(ValidationError):
            DialogueActBatch.model_validate(payload)

    def test_evidence_cannot_be_fabricated(self):
        payload=classify_dialogue_acts("新增搜索").model_dump()
        payload["source_text"]="删除登录"
        with self.assertRaises(ValidationError):
            DialogueActBatch.model_validate(payload)

    def test_json_schema(self):
        schema=DialogueActBatch.model_json_schema()
        self.assertFalse(schema["additionalProperties"])
        self.assertIn("DialogueAct",schema["$defs"])

    def test_blank_rejected(self):
        for value in ["", "  "]:
            with self.assertRaises(ValueError):
                classify_dialogue_acts(value)

if __name__=="__main__":
    print(json.dumps(evaluate(),ensure_ascii=False,indent=2))
