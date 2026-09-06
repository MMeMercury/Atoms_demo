"""Evaluate removal decisions against explicit duplicate/protected fixtures."""
import json
from pathlib import Path
from backend.app.requirements.decomposition.schema import SemanticUnit
from backend.app.requirements.decomposition.dedup import deduplicate

DATASET=Path(__file__).resolve().parents[1]/'tests/data/semantic_dedup_cases.json'

def evaluate_dedup(cases):
    removed=correct=protected=false_merge=expected=0
    details=[]
    for case in cases:
        units=[SemanticUnit.model_validate(u) for u in case['units']]
        _,actual=deduplicate(units)
        actual=set(actual);gold=set(case['expected_removed'])
        keep={u.id for u in units}-gold
        removed+=len(actual);correct+=len(actual&gold);expected+=len(gold)
        protected+=len(keep);false_merge+=len(actual&keep)
        details.append({'id':case['id'],'expected_removed':sorted(gold),'actual_removed':sorted(actual)})
    return {'evaluation':'deterministic labelled fixtures, not model semantic accuracy','cases':len(cases),'removed':removed,'correct_removals':correct,'expected_removals':expected,'protected_units':protected,'false_removals':false_merge,'duplicate_removal_precision':correct/removed if removed else None,'duplicate_removal_recall':correct/expected if expected else None,'false_merge_rate':false_merge/protected if protected else None,'details':details}

if __name__=='__main__':
    report=evaluate_dedup(json.loads(DATASET.read_text()))
    output=Path('reports/semantic_decomposer/dedup_metrics.json');output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='details'}))
