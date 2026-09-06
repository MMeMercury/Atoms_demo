"""High-certainty local attribute repairs; no industry vocabulary."""
import re
from .schema import SemanticUnit

_NEG = re.compile(r'不要|不需要|不用|取消|删掉|先不做|不能|不允许|禁止|不做|不支持')
_FUTURE = re.compile(r'未来|后续|第二阶段|再考虑|(?:以后|后面)(?:再|做|考虑|接|实现|增加|支持)')
_V0 = re.compile(r'第一版|\bMVP\b|\bV0\b|先做|当前|现在',re.I)
_TENTATIVE = re.compile(r'可能|也许|我觉得|可以考虑|最好|大概|或许|再考虑')
_HIGH = re.compile(r'必须|核心|优先|最重要|重点')

def normalize_rules(unit: SemanticUnit) -> SemanticUnit:
    text=unit.source_span
    # Narrow to the clause supporting this value. Shared spans can include
    # different negations/scopes; never spread the first qualifier everywhere.
    relevant=[m.group() for m in re.finditer(r'[^，,。；;\n]+',text) if unit.normalized_value in m.group()]
    local=relevant[0] if len(relevant)==1 else text
    updates={}
    mixed=len(re.findall(r'[^，,。；;\n]+',local))>1
    if not mixed:
        double_neg=bool(re.search(r'(?:不允许|不能|不要|禁止).*(?:不|没)',local))
        if _NEG.search(local) and not double_neg:
            updates['polarity']='NEGATIVE'
        # Numerical "not exceeding" is a positive upper bound, not exclusion.
        if re.search(r'不超过|不低于|不少于',local) and not _NEG.search(local):
            updates['polarity']='POSITIVE'
        if unit.type not in {'PROBLEM','USER','ROLE','DATA','EXAMPLE'}:
            future=bool(_FUTURE.search(local))
            v0=bool(_V0.search(local))
            if future!=v0: updates['scope']='FUTURE' if future else 'V0'
        if _HIGH.search(local): updates['priority']='HIGH'
        elif re.search(r'低优先级|优先级低|次要|不重要',local): updates['priority']='LOW'
        elif re.search(r'普通优先级|优先级普通|中等优先级',local): updates['priority']='NORMAL'
        elif not re.search(r'优先|重要|紧急|首要|次要',local): updates['priority']='UNSPECIFIED'
        if _TENTATIVE.search(local): updates['explicitness']='TENTATIVE'
    if unit.type=='EXAMPLE' or unit.explicitness=='EXAMPLE':
        updates['type']='EXAMPLE';updates['explicitness']='EXAMPLE'
    return SemanticUnit.model_validate({**unit.model_dump(),**updates})
