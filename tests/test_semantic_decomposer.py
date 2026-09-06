"""Offline contract and safety tests; mocks are not semantic benchmark scores."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from pydantic import ValidationError
from backend.app.requirements.decomposition.schema import CandidateUnit, ExtractorOutput, SemanticUnit
from backend.app.requirements.decomposition.text_processor import process_text
from backend.app.requirements.decomposition.evidence import ground_candidate
from backend.app.requirements.decomposition.rules import normalize_rules
from backend.app.requirements.decomposition.dedup import deduplicate
from backend.app.requirements.decomposition.pipeline import decompose
from scripts.evaluate_semantic_decomposer import DEFAULT_DATASET, evaluate, validate_dataset
from scripts.benchmark_semantic_decomposer import run


def candidate(span='商品搜索', value=None, **kw):
    return CandidateUnit(type='FEATURE',source_span=span,normalized_value=value or span,polarity=kw.pop('polarity','POSITIVE'),priority=kw.pop('priority','UNSPECIFIED'),scope=kw.pop('scope','UNSPECIFIED'),explicitness=kw.pop('explicitness','EXPLICIT'),**kw)

def unit(span='商品搜索', value=None, identifier='u1', **kw):
    return ground_candidate(candidate(span,value,**kw),process_text(span),identifier)

class Fake:
    model='fixture-only'
    def __init__(self,candidates=(),audit=None):
        self.candidates=candidates;self.audit=audit;self.calls=0
    def extract(self,processed): return {'units':[u.model_dump() for u in self.candidates]}
    def verify(self,raw,units):
        self.calls+=1
        if isinstance(self.audit,Exception):raise self.audit
        return self.audit or {'unsupported_unit_ids':[],'missing_spans':[],'corrections':[]}

class DecomposerTests(unittest.TestCase):
    def test_schema_forbids_inferred_internal_fields(self):
        for name,value in [('ontology_key','feature'),('confidence',.9),('polarity','MAYBE'),('source_span',' ')]:
            data=candidate().model_dump();data[name]=value
            with self.subTest(name=name),self.assertRaises(ValidationError):CandidateUnit.model_validate(data)
        self.assertIn('source_span',CandidateUnit.model_json_schema()['required'])

    def test_all_new_types_validate(self):
        for kind in ['PRODUCT','USER','ROLE','PROBLEM','GOAL','FEATURE','WORKFLOW','CONSTRAINT','PREFERENCE','DATA','INTEGRATION','METRIC','EXAMPLE','UNKNOWN']:
            data=candidate().model_dump();data['type']=kind
            CandidateUnit.model_validate(data)

    def test_normalization_preserves_every_raw_character(self):
        raw='ＡＰＩ  \t响应，\r\n²①😀　保留'
        p=process_text(raw)
        self.assertEqual(p.normalized_text,'API 响应,\n²①😀 保留')
        self.assertEqual(len(p.raw_to_normalized),len(raw))
        self.assertEqual(''.join(raw[x.start:x.end] for x in p.offset_mapping),raw)
        for i,n in enumerate(p.raw_to_normalized):
            self.assertLessEqual(p.offset_mapping[n].start,i)
            self.assertGreater(p.offset_mapping[n].end,i)

    def test_blank_input_rejected(self):
        for value in ['', ' \n',None]:
            with self.assertRaises(ValueError):process_text(value)

    def test_normalized_span_maps_to_original(self):
        raw='支持ＡＰＩ  调用。'
        result=ground_candidate(candidate('API 调用'),process_text(raw),'u')
        self.assertEqual(result.source_span,'ＡＰＩ  调用')
        self.assertEqual(raw[result.start_offset:result.end_offset],result.source_span)

    def test_fabricated_evidence_rejected(self):
        with self.assertRaises(ValueError):ground_candidate(candidate('自动交易'),process_text('行情查询'),'u')

    def test_unique_evidence_realigns_incorrect_model_offset(self):
        u=ground_candidate(candidate("搜索",start_offset=0),process_text("支持搜索"),"u")
        self.assertEqual(u.start_offset,2)

    def test_repeated_evidence_requires_exact_offset(self):
        p=process_text('搜索，搜索')
        with self.assertRaises(ValueError):ground_candidate(candidate('搜索'),p,'u')
        self.assertEqual(ground_candidate(candidate('搜索',start_offset=3),p,'u').start_offset,3)
        with self.assertRaises(ValueError):ground_candidate(candidate('搜索',start_offset=1),p,'u')

    def test_negative_and_numerical_bound(self):
        self.assertEqual(normalize_rules(unit('第一版不做交易','交易')).polarity,'NEGATIVE')
        self.assertEqual(normalize_rules(unit('费用不超过500元',polarity='NEGATIVE')).polarity,'POSITIVE')

    def test_workflow_after_is_not_future(self):
        self.assertEqual(normalize_rules(unit('审核以后才能发布')).scope,'UNSPECIFIED')
        self.assertEqual(normalize_rules(unit('推荐以后再做','推荐')).scope,'FUTURE')

    def test_qualifiers_do_not_leak_between_clauses(self):
        raw='第一版不做交易，未来支持搜索'
        a=normalize_rules(unit(raw,'交易'));b=normalize_rules(unit(raw,'搜索'))
        self.assertEqual((a.polarity,a.scope),('NEGATIVE','V0'))
        self.assertEqual((b.polarity,b.scope),('POSITIVE','FUTURE'))

    def test_unstated_priority_not_assumed_normal(self):
        self.assertEqual(normalize_rules(unit('支持搜索','搜索',priority='NORMAL')).priority,'UNSPECIFIED')
        self.assertEqual(normalize_rules(unit('V0支持搜索','搜索',priority='HIGH')).priority,'UNSPECIFIED')

    def test_tentative_and_high(self):
        u=normalize_rules(unit('核心可能是推荐','推荐'))
        self.assertEqual((u.priority,u.explicitness),('HIGH','TENTATIVE'))

    def test_example_never_becomes_feature(self):
        u=normalize_rules(unit('像Notion那样',explicitness='EXAMPLE'))
        self.assertEqual(u.type,'EXAMPLE')

    def test_exact_duplicate_removed(self):
        kept,removed=deduplicate([unit(),unit(identifier='u2')])
        self.assertEqual(removed,['u2']);self.assertEqual(len(kept),1)

    def test_protected_attributes_never_merge(self):
        for field,value in [('polarity','NEGATIVE'),('scope','FUTURE'),('priority','HIGH'),('explicitness','TENTATIVE')]:
            with self.subTest(field=field):
                self.assertEqual(len(deduplicate([unit(),unit(identifier='u2',**{field:value})])[0]),2)

    def test_coarse_parent_requires_all_exact_children(self):
        raw='商品搜索和商品推荐'
        parent=unit(raw,identifier='parent')
        first=unit(raw,'商品搜索',identifier='first');second=unit(raw,'商品推荐',identifier='second')
        self.assertEqual(deduplicate([parent,first,second])[1],['parent'])
        self.assertEqual(deduplicate([parent,first])[1],[])

    def test_shared_object_parent_is_removed_only_with_matching_children(self):
        raw='商品搜索和推荐'
        parent=unit(raw,identifier='parent')
        first=unit(raw,'商品搜索',identifier='first')
        second=unit(raw,'商品推荐',identifier='second')
        self.assertEqual(deduplicate([parent,first,second])[1],['parent'])
        unrelated=unit(raw,'用户推荐',identifier='other')
        self.assertEqual(deduplicate([parent,first,unrelated])[1],[])

    def test_unconfigured_and_malformed_model_are_not_success(self):
        self.assertEqual(decompose('教育平台').status,'unavailable')
        with patch.object(Fake,'extract',return_value={'units':[{'type':'INVALID'}]}):
            result=decompose('教育平台',Fake())
        self.assertFalse(result.model_schema_valid);self.assertEqual(result.units[0].type,'UNKNOWN')

    def test_evidence_failure_is_retained_as_unknown(self):
        result=decompose('教育平台',Fake([candidate('直播课堂')]))
        self.assertEqual(result.units[0].type,'UNKNOWN');self.assertEqual(len(result.rejected),1)

    def test_paraphrase_requires_entailment_audit(self):
        c=candidate('普通炒股的人','个人投资者')
        self.assertEqual(decompose(c.source_span,Fake([c]),False).units[0].type,'UNKNOWN')
        self.assertEqual(decompose(c.source_span,Fake([c]),True).units[0].normalized_value,'个人投资者')

    def test_verifier_removes_unsupported_meaning(self):
        c=candidate('普通炒股的人','证券交易员')
        fake=Fake([c],{'unsupported_unit_ids':['unit_001'],'missing_spans':[],'corrections':[]})
        result=decompose(c.source_span,fake)
        self.assertTrue(result.verifier_used);self.assertEqual(result.units[0].type,'UNKNOWN')

    def test_bad_verifier_cannot_authorize_paraphrases(self):
        for audit in [RuntimeError('offline'),{'unsupported_unit_ids':['bogus'],'missing_spans':[],'corrections':[]},{'unsupported_unit_ids':[],'missing_spans':['invented'],'corrections':[]}]:
            with self.subTest(audit=audit):
                result=decompose('普通炒股的人',Fake([candidate('普通炒股的人','个人投资者')],audit))
                self.assertFalse(result.verifier_used);self.assertEqual(result.units[0].type,'UNKNOWN')

    def test_uncovered_clause_preserved(self):
        r=decompose('商品搜索，感觉很奇怪',Fake([candidate()]))
        self.assertEqual([u.type for u in r.units],['FEATURE','UNKNOWN'])

    def test_dataset_quotas_and_literal_labels(self):
        report=validate_dataset(json.loads(DEFAULT_DATASET.read_text()))
        self.assertEqual(report['cases'],200)
        self.assertEqual(report['domains'],dict(finance=20,education=20,commerce=20,recruitment=20,saas=20,ai_tools=15,social=10,games=10,medical=10,iot=10,hallucination_trap=20,complex=25))
        self.assertGreaterEqual(report['forbidden_units'],20)

class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.cases=[{'id':'one','domain':'saas','raw_text':'商品搜索','units':[{**candidate().model_dump(),'should_extract':True}]}]
        self.prediction={'model_schema_valid':True,'units':[unit().model_dump()]}

    def test_perfect_fixture_only(self):
        r=evaluate(self.cases,{'one':self.prediction})['overall']
        self.assertEqual((r['precision'],r['recall'],r['f1']),(1,1,1))

    def test_duplicate_does_not_get_second_credit(self):
        self.prediction['units']*=2
        r=evaluate(self.cases,{'one':self.prediction})['overall']
        self.assertEqual(r['precision'],.5);self.assertEqual(r['recall'],1)

    def test_missing_results_stay_in_denominator(self):
        r=evaluate(self.cases,{})['overall']
        self.assertEqual(r['gold'],1);self.assertEqual(r['schema_valid_rate'],0);self.assertEqual(r['recall'],0)

    def test_wrong_attribute_is_counted(self):
        self.prediction['units'][0]['polarity']='NEGATIVE'
        r=evaluate(self.cases,{'one':self.prediction})['overall']
        self.assertEqual(r['attribute_accuracy']['polarity'],0)

    def test_bad_evidence_never_matches(self):
        self.prediction['units'][0]['start_offset']=1
        r=evaluate(self.cases,{'one':self.prediction})['overall']
        self.assertEqual(r['matched'],0);self.assertEqual(r['evidence_coverage'],0)

    def test_malformed_prediction_is_counted_without_crashing(self):
        self.prediction['units']=[None]
        r=evaluate(self.cases,{'one':self.prediction})['overall']
        self.assertEqual(r['predicted'],1);self.assertEqual(r['matched'],0)

    def test_dedup_labelled_metrics(self):
        from scripts.evaluate_semantic_dedup import evaluate_dedup, DATASET
        r=evaluate_dedup(json.loads(DATASET.read_text()))
        self.assertGreaterEqual(r['duplicate_removal_precision'],.95)
        self.assertLess(r['false_merge_rate'],.03)
        self.assertEqual(r['duplicate_removal_recall'],1)

    def test_benchmark_without_authorization_is_blocked(self):
        with TemporaryDirectory() as temp:
            r=run([{'model_env':'ABSENT_MODEL','key_env':'ABSENT_KEY','base_url_env':'ABSENT_BASE'}],DEFAULT_DATASET,Path(temp))
        self.assertEqual(r['runs'][0]['status'],'blocked');self.assertIsNone(r['runs'][0]['metrics'])
        self.assertFalse(r['all_models_completed'])

class DecomposerApiTests(unittest.TestCase):
    def test_health_uses_same_browser_detection_as_preview(self):
        from backend.app.main import health_check
        with patch('backend.app.main._browser_executable',return_value='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),patch('backend.app.main.shutil.which',return_value='/usr/bin/npm'):
            self.assertEqual(health_check()['checks']['browser'],'ok')

    def test_default_request_never_invokes_provider(self):
        from backend.app.main import semantic_decompose, SemanticDecomposeRequest
        with patch('backend.app.requirements.decomposition.llm.LLMExtractor') as client:
            result=semantic_decompose(SemanticDecomposeRequest(text='教育平台'),None)
        client.assert_not_called()
        self.assertEqual(result['status'],'unavailable')

    def test_endpoint_requires_authentication(self):
        from fastapi.testclient import TestClient
        from backend.app.main import app
        with TestClient(app) as client:
            response=client.post('/api/requirements/decompose',json={'text':'教育平台'})
        self.assertIn(response.status_code,[401,403])

    def test_explicit_request_passes_through_typed_pipeline(self):
        from backend.app.main import semantic_decompose, SemanticDecomposeRequest
        from backend.app.config import settings
        with patch.object(settings,'DEEPSEEK_API_KEY','fixture-not-a-key'),patch('backend.app.requirements.decomposition.llm.LLMExtractor',return_value=Fake([candidate()])):
            result=semantic_decompose(SemanticDecomposeRequest(text='商品搜索',allow_external_processing=True),None)
        self.assertEqual(result['units'][0]['normalized_value'],'商品搜索')
        self.assertNotIn('requirement_state',result)

if __name__=='__main__':unittest.main()
