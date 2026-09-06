"""Only remove exact duplicates or provable, fully covered conjunction parents."""
import re
from .schema import SemanticUnit

ATTRS=('type','polarity','scope','priority','explicitness')
def _compatible(a,b): return all(getattr(a,k)==getattr(b,k) for k in ATTRS)
def _overlap(a,b): return max(a.start_offset,b.start_offset)<min(a.end_offset,b.end_offset)
def _key(value): return re.sub(r'\s+','',value).casefold()

def deduplicate(units: list[SemanticUnit]) -> tuple[list[SemanticUnit],list[str]]:
    kept=[];removed=[]
    for unit in units:
        if any(_compatible(unit,k) and _key(unit.normalized_value)==_key(k.normalized_value) and _overlap(unit,k) for k in kept):
            removed.append(unit.id)
        else: kept.append(unit)
    survivors=[]
    for parent in kept:
        parts=[part.strip() for part in re.split(r'和|以及|、|并且',parent.normalized_value)]
        children=[c for c in kept if c.id!=parent.id and _compatible(parent,c) and _overlap(parent,c)]
        values={_key(c.normalized_value) for c in children}
        def covered(part,index):
            value=_key(part)
            if value in values:return True
            if index==0:return False
            # Shared object must already be explicit in the first exact child
            # and in a later child: 商品搜索和推荐 / 商品搜索 / 商品推荐.
            first=_key(parts[0])
            return first in values and any(v.endswith(value) and len(v)>len(value)
                and len(v[:-len(value)])>=2 and first.startswith(v[:-len(value)])
                and len(first)>len(v[:-len(value)]) for v in values)
        if len(parts)>1 and all(parts) and all(covered(part,i) for i,part in enumerate(parts)):
            removed.append(parent.id)
        else: survivors.append(parent)
    return survivors,removed
