"""Run explicitly configured models on the SAME unlabelled cross-domain inputs.

Requires --allow-external-processing. Credentials are read from environment,
never written into manifests/results. No credentials means BLOCKED, not mocked.
Run verifier on/off ablations using --without-verifier and separate output dirs.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import time
from pathlib import Path
from backend.app.config import settings  # loads the existing local .env
from backend.app.requirements.decomposition.llm import LLMExtractor
from backend.app.requirements.decomposition.pipeline import decompose
from backend.app.requirements.decomposition.prompts import PROMPT_VERSION
from backend.app.requirements.decomposition.schema import SCHEMA_VERSION
from scripts.evaluate_semantic_decomposer import DEFAULT_DATASET,evaluate,validate_dataset

def run(manifest,dataset,output_dir,allow=False,verify=True,workers=2):
    cases=json.loads(dataset.read_text());validate_dataset(cases)
    output_dir.mkdir(parents=True,exist_ok=True)
    runs=[]
    for number,config in enumerate(manifest):
        model=os.getenv(config['model_env'],'')
        key=os.getenv(config['key_env'],'')
        base_url=os.getenv(config['base_url_env'],'')
        name=config.get('name',f'model_{number+1}')
        missing=[label for label,value in [('model',model),('key',key),('base_url',base_url)] if not value]
        if not allow or missing:
            runs.append({'name':name,'status':'blocked','missing':missing,'reason':'EXTERNAL_PROCESSING_NOT_AUTHORIZED' if not allow else 'MODEL_CONFIGURATION_MISSING','metrics':None})
            continue
        prefix=f'model_{number+1}'
        raw_file=output_dir/(prefix+'_predictions.json')
        results={};baseline_results={};candidates={}
        started=time.monotonic()
        extractor=LLMExtractor(model,key,base_url)
        def predict(case):
            # No domain, expected labels, or forbidden units are sent to model.
            class Recording:
                model=extractor.model
                candidate=None
                def extract(self,processed):
                    self.candidate=extractor.extract(processed)
                    return self.candidate
                def verify(self,raw,units): return extractor.verify(raw,units)
            recording=Recording()
            result=decompose(case['raw_text'],recording,verify).model_dump()
            class Replay:
                model=extractor.model
                def extract(self,processed):
                    if recording.candidate is None: raise ValueError('Original extraction failed')
                    return recording.candidate
            baseline=decompose(case['raw_text'],Replay(),False).model_dump()
            return case['id'],result,baseline,recording.candidate.model_dump() if hasattr(recording.candidate,'model_dump') else recording.candidate
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures=[pool.submit(predict,case) for case in cases]
            for future in as_completed(futures):
                identifier,result,baseline,candidate=future.result();results[identifier]=result;baseline_results[identifier]=baseline;candidates[identifier]=candidate
                if len(results)%10==0: print(f'{model}: {len(results)}/{len(cases)}',flush=True)
                # Incremental checkpoint, so failures don't erase paid results.
                raw_file.write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
        (output_dir/(prefix+'_without_verifier_predictions.json')).write_text(json.dumps(baseline_results,ensure_ascii=False,indent=2)+'\n')
        baseline_metrics=evaluate(cases,baseline_results)
        (output_dir/(prefix+'_without_verifier_metrics.json')).write_text(json.dumps(baseline_metrics,ensure_ascii=False,indent=2)+'\n')
        (output_dir/(prefix+'_extraction_candidates.json')).write_text(json.dumps(candidates,ensure_ascii=False,indent=2)+'\n')
        metrics=evaluate(cases,results)
        (output_dir/(prefix+'_metrics.json')).write_text(json.dumps(metrics,ensure_ascii=False,indent=2)+'\n')
        runs.append({'name':name,'model':model,'status':'completed' if any(r['model_schema_valid'] for r in results.values()) else 'failed','metrics':prefix+'_metrics.json','passed':metrics['passed'],'elapsed_seconds':round(time.monotonic()-started,2),'verifier_ablation':{'method':'same extraction candidates, pipeline replay without verifier; no second model extraction','precision_gain':metrics['overall']['precision']-baseline_metrics['overall']['precision'],'recall_loss':baseline_metrics['overall']['recall']-metrics['overall']['recall']}})
    summary={'provider_configuration':{'deepseek_v4_thinking':'disabled','temperature':0,'workers':workers},'schema_version':SCHEMA_VERSION,'prompt_version':PROMPT_VERSION,'dataset_sha256':hashlib.sha256(dataset.read_bytes()).hexdigest(),'verifier_enabled':verify,'runs':runs,'all_models_completed':len({r.get('model') for r in runs if r.get('model')})>=2 and all(r['status']=='completed' for r in runs)}
    (output_dir/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    return summary

def main():
    p=argparse.ArgumentParser();p.add_argument('--models',type=Path,required=True);p.add_argument('--dataset',type=Path,default=DEFAULT_DATASET)
    p.add_argument('--output-dir',type=Path,required=True);p.add_argument('--allow-external-processing',action='store_true');p.add_argument('--without-verifier',action='store_true');p.add_argument('--workers',type=int,default=2,choices=range(1,5))
    a=p.parse_args();print(json.dumps(run(json.loads(a.models.read_text()),a.dataset,a.output_dir,a.allow_external_processing,not a.without_verifier,a.workers),ensure_ascii=False))

if __name__=='__main__':main()
