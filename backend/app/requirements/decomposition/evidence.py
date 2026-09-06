"""Verify literal evidence and align normalized evidence back to raw text."""
import re
from .schema import CandidateUnit, ProcessedText, SemanticUnit

def occurrences(text, span):
    return [m.start() for m in re.finditer('(?='+re.escape(span)+')',text)]

def ground_candidate(candidate: CandidateUnit, processed: ProcessedText, identifier: str) -> SemanticUnit:
    raw=processed.raw_text
    starts=occurrences(raw,candidate.source_span)
    if candidate.start_offset is not None and len(starts)!=1:
        starts=[s for s in starts if s==candidate.start_offset]
        if not starts: raise ValueError('Invalid explicit raw evidence offset')
    if not starts and candidate.start_offset is None:
        normalized=occurrences(processed.normalized_text,candidate.source_span)
        if len(normalized)!=1: raise ValueError('Evidence absent or ambiguous after normalization')
        pos=normalized[0];end_pos=pos+len(candidate.source_span)
        start=processed.offset_mapping[pos].start
        end=processed.offset_mapping[end_pos-1].end
    elif len(starts)==1:
        start=starts[0];end=start+len(candidate.source_span)
    else:
        raise ValueError('Repeated evidence needs an explicit offset')
    return SemanticUnit(**{**candidate.model_dump(),'source_span':raw[start:end],'start_offset':start},id=identifier,end_offset=end)

def literal_support(unit: SemanticUnit) -> bool:
    """Only a conservative lexical gate, NOT a semantic entailment proof.

Paraphrases failing this test need the verifier before entering confirmed units.
"""
    clean=lambda text: re.sub(r'[\s，,。.;；：:、!?！？]','',text).casefold()
    return clean(unit.normalized_value) in clean(unit.source_span)
