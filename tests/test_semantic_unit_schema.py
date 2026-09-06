import copy
import json
from pathlib import Path
import unittest

from pydantic import ValidationError
from backend.app.requirements.semantic_unit_schema import SemanticUnit, SemanticUnitBatch

CASES = json.loads(Path(__file__).with_name("semantic_unit_cases.json").read_text())

class SemanticUnitSchemaTests(unittest.TestCase):
    def payload(self):
        return {key:copy.deepcopy(value) for key,value in CASES[0].items() if key != "id"}

    def test_ten_complex_inputs_round_trip(self):
        self.assertEqual(len(CASES),10)
        for case in CASES:
            with self.subTest(case=case["id"]):
                payload={k:v for k,v in case.items() if k != "id"}
                batch=SemanticUnitBatch.model_validate(payload)
                self.assertGreater(len(batch.units),1)
                self.assertEqual(SemanticUnitBatch.model_validate_json(batch.model_dump_json()),batch)

    def test_all_seven_fields_required(self):
        fields={"type","source_span","normalized_value","polarity","priority","scope","explicitness"}
        self.assertEqual(set(SemanticUnit.model_json_schema()["required"]),fields)
        for field in fields:
            payload=self.payload()["units"][0]
            del payload[field]
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SemanticUnit.model_validate(payload)

    def test_bad_values_rejected(self):
        for field,value in [("type","MADE_UP"),("polarity","YES"),("priority","HIGH"),("scope","SOON"),("explicitness","CONFIRMED"),("normalized_value","   ")]:
            payload=self.payload()["units"][0]
            payload[field]=value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SemanticUnit.model_validate(payload)

    def test_no_temporary_fields(self):
        payload=self.payload()["units"][0]
        payload["temporary_rule"]="extra"
        with self.assertRaises(ValidationError):
            SemanticUnit.model_validate(payload)

    def test_fabricated_source_span_rejected(self):
        payload=self.payload()
        payload["units"][0]["source_span"]["text"]="x"*len(payload["units"][0]["source_span"]["text"])
        with self.assertRaises(ValidationError):
            SemanticUnitBatch.model_validate(payload)

    def test_invalid_offsets_rejected(self):
        for start,end in [(-1,2),(3,2),(0,999),(True,2),("0",2)]:
            payload=self.payload()
            payload["units"][0]["source_span"].update(start=start,end=end)
            with self.subTest(start=start,end=end), self.assertRaises(ValidationError):
                SemanticUnitBatch.model_validate(payload)

    def test_qualifiers_are_independent(self):
        batch=SemanticUnitBatch.model_validate({k:v for k,v in CASES[8].items() if k != "id"})
        unit=batch.units[-1]
        self.assertEqual((unit.polarity,unit.scope,unit.explicitness),("NEGATIVE","FUTURE","TENTATIVE"))
        unit=self.payload()["units"][0]
        unit["explicitness"]="INFERRED"
        self.assertEqual(SemanticUnit.model_validate(unit).explicitness,"INFERRED")

    def test_shared_spans_and_unicode(self):
        batch=SemanticUnitBatch.model_validate({k:v for k,v in CASES[1].items() if k != "id"})
        self.assertEqual(batch.units[1].source_span,batch.units[2].source_span)
        batch=SemanticUnitBatch.model_validate({k:v for k,v in CASES[9].items() if k != "id"})
        self.assertEqual(batch.units[0].source_span.start,1)

    def test_empty_batch_rejected(self):
        with self.assertRaises(ValidationError):
            SemanticUnitBatch.model_validate({"source_text":"需求", "units":[]})

    def test_json_schema_export(self):
        schema=SemanticUnitBatch.model_json_schema()
        self.assertEqual(schema["additionalProperties"],False)
        self.assertIn("SourceSpan",schema["$defs"])
        self.assertIn("SemanticUnit",schema["$defs"])
        json.dumps(schema)
