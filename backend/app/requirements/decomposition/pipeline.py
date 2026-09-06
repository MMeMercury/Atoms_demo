"""Model extraction with evidence, local rules, conservative dedup and audit.

No model means explicit UNKNOWN fallback, never claimed successful extraction.
"""
import re
from .schema import ExtractorOutput, VerifierOutput, SemanticUnit, DecompositionResult, RejectedUnit
from .text_processor import process_text
from .evidence import ground_candidate, literal_support
from .rules import normalize_rules
from .dedup import deduplicate

def should_verify(raw_text,units):
    return len(units)>=4 or len(raw_text)>180 or any(u.polarity=='NEGATIVE' or not literal_support(u) for u in units) or len({u.scope for u in units})>1 or any(max(a.start_offset,b.start_offset)<min(a.end_offset,b.end_offset) for i,a in enumerate(units) for b in units[i+1:])

def _unknown(raw,start,end,identifier):
    span=raw[start:end]
    return SemanticUnit(id=identifier,type='UNKNOWN',source_span=span,normalized_value=span,start_offset=start,end_offset=end,polarity='UNKNOWN',priority='UNSPECIFIED',scope='UNSPECIFIED',explicitness='EXPLICIT')

def decompose(raw_text,extractor=None,use_verifier=True):
    processed=process_text(raw_text)
    if extractor is None:
        return DecompositionResult(status='unavailable',processed=processed,units=[_unknown(raw_text,0,len(raw_text),'unit_unknown')],issues=['LLM_NOT_CONFIGURED_OR_NOT_AUTHORIZED'])
    rejected=[];issues=[];units=[];removed=[];used=False;missing=[]
    try:
        output=ExtractorOutput.model_validate(extractor.extract(processed))
    except Exception as error:
        return DecompositionResult(status='degraded',model=extractor.model,processed=processed,units=[_unknown(raw_text,0,len(raw_text),'unit_unknown')],issues=['EXTRACTOR_ERROR:'+type(error).__name__])
    for index,candidate in enumerate(output.units):
        try:
            units.append(normalize_rules(ground_candidate(candidate,processed,f'unit_{index+1:03}')))
        except ValueError as error:
            rejected.append(RejectedUnit(value=candidate.normalized_value,reason=str(error)))
    units,removed=deduplicate(units)
    audit_ok=False
    if use_verifier and units and should_verify(raw_text,units):
        try:
            audit=VerifierOutput.model_validate(extractor.verify(raw_text,units))
            ids={u.id for u in units}
            if not set(audit.unsupported_unit_ids)<=ids or any(c.unit_id not in ids for c in audit.corrections):
                raise ValueError('Verifier referenced an unknown unit')
            if any(not span.strip() or span not in raw_text for span in audit.missing_spans):
                raise ValueError('Verifier fabricated missing evidence')
            updates={}
            for correction in audit.corrections:
                if correction.unit_id in updates: raise ValueError('Duplicate verifier correction')
                updates[correction.unit_id]=correction.model_dump(exclude_none=True,exclude={'unit_id'})
            retained=[]
            for unit in units:
                if unit.id in audit.unsupported_unit_ids:
                    rejected.append(RejectedUnit(value=unit.normalized_value,reason='Verifier: unsupported meaning or attribute'))
                else:
                    retained.append(SemanticUnit.model_validate({**unit.model_dump(),**updates.get(unit.id,{})}))
            units=retained;missing=list(dict.fromkeys(audit.missing_spans));used=True;audit_ok=True
        except Exception as error:
            issues.append('VERIFIER_ERROR:'+type(error).__name__)
    if not audit_ok:
        retained=[]
        for unit in units:
            if not literal_support(unit):
                rejected.append(RejectedUnit(value=unit.normalized_value,reason='Paraphrase requires a successful entailment audit'))
            else: retained.append(unit)
        units=retained
    for part in re.finditer(r'[^，,。；;\n]+',raw_text):
        if part.group().strip() and not any(max(part.start(),u.start_offset)<min(part.end(),u.end_offset) for u in units):
            units.append(_unknown(raw_text,part.start(),part.end(),f'unknown_{len(units)+1}'))
    for span in missing:
        start=raw_text.find(span);end=start+len(span)
        if not any(u.source_span==span for u in units):
            units.append(_unknown(raw_text,start,end,f'missing_{len(units)+1}'))
    if not units: units=[_unknown(raw_text,0,len(raw_text),'unit_unknown')]
    units,second_removed=deduplicate(units);removed+=second_removed
    units.sort(key=lambda u:(u.start_offset,u.end_offset,u.id))
    return DecompositionResult(status='degraded' if rejected or issues or missing else 'ok',model=extractor.model,model_schema_valid=True,processed=processed,units=units,rejected=rejected,removed_duplicates=removed,verifier_used=used,verifier_missing_spans=missing,issues=issues)
