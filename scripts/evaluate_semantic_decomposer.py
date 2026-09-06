"""Strict one-to-one annotated evaluation; no model self-scoring or fuzzy credit.

Usage: python -m scripts.evaluate_semantic_decomposer --predictions run.json --output metrics.json
Missing/failed samples remain in recall/schema denominators. No predictions
means no semantic performance score; use --check-dataset for schema QA only.
"""
import argparse
import json
import re
from pathlib import Path
from backend.app.requirements.decomposition.schema import CandidateUnit, SemanticUnit

DEFAULT_DATASET=Path(__file__).resolve().parents[1]/'tests/data/semantic_decomposer_golden.json'
ATTRS=('polarity','scope','priority','explicitness')

def canonical(text):
    return re.sub(r'[\s，,。.;；：:、!?！？]','',text).casefold()

def concept(pred,gold):
    return isinstance(pred,dict) and pred.get('type') in gold.get('accepted_types',[gold['type']]) and canonical(str(pred.get('normalized_value',''))) in {canonical(value) for value in [gold['normalized_value'],*gold.get('accepted_values',[])]}

def evidence_overlap(pred,gold,raw):
    start=pred.get('start_offset',-1);end=pred.get('end_offset',-1)
    return any(max(start,m.start())<min(end,m.start()+len(gold['source_span'])) for m in re.finditer('(?='+re.escape(gold['source_span'])+')',raw))

def validate_dataset(cases):
    counts={};ids=set();positive=negative=0
    for case in cases:
        if case['id'] in ids: raise ValueError('Duplicate case id')
        ids.add(case['id']);counts[case['domain']]=counts.get(case['domain'],0)+1
        for label in case['units']:
            CandidateUnit.model_validate({key:label[key] for key in ('type','source_span','normalized_value',*ATTRS)})
            if label['source_span'] not in case['raw_text']: raise ValueError('Fabricated annotated span')
            if type(label['should_extract']) is not bool: raise ValueError('should_extract must be boolean')
            positive+=label['should_extract'];negative+=not label['should_extract']
    return {'cases':len(cases),'domains':counts,'positive_units':positive,'forbidden_units':negative,'annotation_schema_valid':True}

def _counts():
    return dict(gold=0,predicted=0,matched=0,unmatched=0,evidence_valid=0,samples=0,schema_valid=0,forbidden_hits=0,attributes={a:0 for a in ATTRS})

def _metrics(count):
    g,p,t=count['gold'],count['predicted'],count['matched']
    return {**count,'precision':t/p if p else 0,'recall':t/g if g else 0,'f1':2*t/(g+p) if g+p else 0,
            'evidence_coverage':count['evidence_valid']/p if p else 0,
            'unmatched_unit_rate':count['unmatched']/p if p else 0,
            'unsupported_unit_rate':None,
            'schema_valid_rate':count['schema_valid']/count['samples'] if count['samples'] else 0,
            'attribute_accuracy':{a:count['attributes'][a]/t if t else 0 for a in ATTRS}}

def evaluate(cases, predictions):
    validate_dataset(cases)
    expected={c['id'] for c in cases}
    unknown=set(predictions)-expected
    if unknown: raise ValueError('Unexpected prediction case ids')
    total=_counts();domains={};details=[]
    for case in cases:
        result=predictions.get(case['id'],{})
        gold=[u for u in case['units'] if u['should_extract']]
        forbidden=[u for u in case['units'] if not u['should_extract']]
        raw=case['raw_text'];pred=result.get('units',[])
        if not isinstance(pred,list):pred=[]
        valid=[]
        for u in pred:
            try:
                checked=SemanticUnit.model_validate(u)
                valid.append(raw[checked.start_offset:checked.end_offset]==checked.source_span)
            except Exception:valid.append(False)
        # Maximum bipartite matching; prefer attribute-agreeing edges without
        # reusing one gold unit to award credit to duplicate predictions.
        edges={i:sorted([j for j,g in enumerate(gold) if valid[i] and concept(u,g) and evidence_overlap(u,g,raw)],key=lambda j:-sum(u.get(a)==gold[j][a] for a in ATTRS)) for i,u in enumerate(pred)}
        matched_gold={}
        def assign(i,seen):
            for j in edges[i]:
                if j in seen:continue
                seen.add(j)
                if j not in matched_gold or assign(matched_gold[j],seen):
                    matched_gold[j]=i;return True
            return False
        for i in sorted(edges,key=lambda i:len(edges[i])):assign(i,set())
        unmatched=sum(not any(concept(u,g) and valid[i] and evidence_overlap(u,g,raw) for g in gold) for i,u in enumerate(pred))
        attrs={a:sum(pred[i].get(a)==gold[j][a] for j,i in matched_gold.items()) for a in ATTRS}
        hits=sum(any(concept(u,f) for f in forbidden) for u in pred)
        for count in (total,domains.setdefault(case['domain'],_counts())):
            count['gold']+=len(gold);count['predicted']+=len(pred);count['matched']+=len(matched_gold)
            count['unmatched']+=unmatched;count['evidence_valid']+=sum(valid);count['samples']+=1
            count['schema_valid']+=result.get('model_schema_valid') is True
            count['forbidden_hits']+=hits
            for a in ATTRS:count['attributes'][a]+=attrs[a]
        details.append({'id':case['id'],'domain':case['domain'],'matched':len(matched_gold),'gold':len(gold),'predicted':len(pred),'forbidden_hits':hits,'missed_values':[u['normalized_value'] for j,u in enumerate(gold) if j not in matched_gold],'extra_values':[u.get('normalized_value') if isinstance(u,dict) else None for i,u in enumerate(pred) if i not in matched_gold.values()]})
    overall=_metrics(total);by_domain={d:_metrics(c) for d,c in domains.items()}
    industry=[v for d,v in by_domain.items() if d not in {'complex','hallucination_trap'}]
    macro=sum(d['f1'] for d in industry)/len(industry) if industry else 0
    gates={'precision':overall['precision']>=.9,'recall':overall['recall']>=.9,'f1':overall['f1']>=.9,
           'schema':overall['schema_valid_rate']>=.99,'evidence':overall['evidence_coverage']==1,
           'unsupported':False,
           'polarity':overall['attribute_accuracy']['polarity']>=.95,'scope':overall['attribute_accuracy']['scope']>=.95,
           'priority':overall['attribute_accuracy']['priority']>=.9,'domain_macro_f1':macro>=.9,
           'each_industry':all(v['precision']>=.85 and v['recall']>=.85 for v in industry)}
    return {'scoring_method':'strict normalized-value/type matching with evidence overlap; unmatched units include synonyms and annotation granularity differences, not a hallucination estimate', 'unsupported_rate_status':'requires independent semantic review; forbidden_hits reports only explicitly annotated traps', 'overall':overall,'domains':by_domain,'industry_macro_f1':macro,'gates':gates,'passed':all(gates.values()),'details':details}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--dataset',type=Path,default=DEFAULT_DATASET)
    parser.add_argument('--predictions',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--check-dataset',action='store_true')
    args=parser.parse_args();cases=json.loads(args.dataset.read_text())
    if args.check_dataset:report=validate_dataset(cases)
    elif args.predictions:report=evaluate(cases,json.loads(args.predictions.read_text()))
    else:parser.error('Provide actual predictions or --check-dataset; no synthetic performance fallback')
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k not in {'details','domains'}},ensure_ascii=False))

if __name__=='__main__':main()
