"""Conservative Chinese MVP classifier; no model calls or state side effects.

Rules classify evidence clauses, then resolve targets by exact context match.
Unresolved pronouns never select an arbitrary existing requirement. This is a
baseline for the annotated regression set, not a general semantic guarantee.
"""
import re
from .dialogue_act_schema import DialogueAct, DialogueActBatch, RequirementTarget
from .semantic_unit_schema import SourceSpan

# Split different intentions, not objects within a single action. Commas and
# semicolons also delimit evidence; offsets always refer to the original text.
_SEPARATOR = re.compile(r"[，,。；;！!？?\n]+|(?:并且|然后|同时|而且|并|但)(?=(?:请)?(?:新增|增加|添加|删除|移除|取消|确认|同意|拒绝|不同意|优先|暂缓|把|将|不要))")
_TENTATIVE = re.compile(r"也许|可能|或许|要不|是不是|能否|是否|考虑|再看看|没想好|似乎|大概|吗$|不太|说过|他说|她说|例如|比如|[‘’“”\"]")


def _classify(text):
    """Return action, target, replacement, priority, scope, confidence."""
    unknown = ("UNKNOWN", text, None, "UNSPECIFIED", "UNSPECIFIED", 0.3)
    value = re.sub(r"^请", "", text).strip()
    if _TENTATIVE.search(value) or re.match(r"不要(?:删除|移除|取消|修改|延后)|别(?:删|改)|不再延后", value):
        return unknown
    if re.fullmatch(r"(?:就)?按(?:这个|该)方案(?:做|执行)", value):
        return "CONFIRM", "这个方案", None, "UNSPECIFIED", "UNSPECIFIED", .95
    patterns = [
        ("DEFER", r"(?:把|将)?(?P<target>.+?)(?:先不做[，,]?)?(?:以后再做|以后做|未来再做|下一版再做|放到下一版|放到Future|延后到.+|推迟到.+)$"),
        ("DEFER", r"(?:暂缓|延后实现|以后再做)(?P<target>.+)$"),
        ("PRIORITIZE", r"(?:把|将)?(?P<target>.+?)优先级(?:设为|为|提升到|降到|改为)(?P<priority>P[0-3])$"),
        ("PRIORITIZE", r"(?:优先实现|优先完成|先实现)(?P<target>.+)$"),
        ("MODIFY", r"(?:把|将)?(?P<target>.+?)(?:改为|改成|替换为|调整为)(?P<replacement>.+)$"),
        ("REMOVE", r"(?:删除|移除|取消|去掉|撤销)(?P<target>.+)$"),
        ("REJECT", r"(?:拒绝|不同意|不接受|否决)(?P<target>.+)$"),
        ("REJECT", r"(?:不要|不需要)(?P<target>.+)$"),
        ("CONFIRM", r"(?:确认|同意|接受|确定采用)(?P<target>.+)$"),
        ("ADD", r"(?:新增|增加|添加|加上|支持|需要)(?P<target>.+)$"),
    ]
    for act, pattern in patterns:
        match = re.fullmatch(pattern, value, re.I)
        if match:
            target = match.group("target").strip()
            groups = match.groupdict()
            if not target or target in {"一下", "一点", "一些"}:
                return unknown
            return (act, target, groups.get("replacement"), (groups.get("priority") or "UNSPECIFIED").upper(), "FUTURE" if act == "DEFER" else "UNSPECIFIED", .95)
    return unknown


def classify_dialogue_acts(source_text: str, targets: list[RequirementTarget] | None = None) -> DialogueActBatch:
    if not isinstance(source_text, str) or not source_text.strip():
        raise ValueError("source_text must not be blank")
    targets = targets or []
    acts = []
    cursor = 0
    chunks = []
    for separator in _SEPARATOR.finditer(source_text):
        chunks.append((cursor, separator.start()))
        cursor = separator.end()
    chunks.append((cursor, len(source_text)))
    for start, end in chunks:
        raw = source_text[start:end]
        value = raw.strip()
        if not value:
            continue
        start += len(raw) - len(raw.lstrip())
        end = start + len(value)
        act, target, replacement, priority, scope, confidence = _classify(value)
        if source_text[end:end+1] in {"?", "？"}:
            act, target, replacement, priority, scope, confidence = "UNKNOWN", value, None, "UNSPECIFIED", "UNSPECIFIED", .3
        if act == "MODIFY":
            # “目标用户从教师” identifies the field rather than a new target.
            lookup = target.split("从", 1)[0]
        else:
            lookup = target
        matches = [item for item in targets if item.text == lookup]
        resolved = matches[0] if len(matches) == 1 else None
        # A bare negative removes an adopted requirement, but declines a new
        # proposal. Explicit reject verbs retain REJECT even for existing items.
        if act == "REJECT" and re.match(r"(?:请)?(?:不要|不需要)", value) and resolved and resolved.status == "CONFIRMED":
            act = "REMOVE"
        needs_resolution = act == "UNKNOWN" or (act != "ADD" and resolved is None)
        if act == "ADD" and re.search(r"这个|那个|它|该功能", target):
            needs_resolution = True
        acts.append(DialogueAct(act=act, source_span=SourceSpan(text=value,start=start,end=end), target_text=target,
            target_id=resolved.id if resolved and act != "UNKNOWN" else None, replacement=replacement,
            priority=priority, scope=scope, confidence=confidence, needs_resolution=needs_resolution))
    if not acts:
        value = source_text.strip()
        start = source_text.index(value)
        acts.append(DialogueAct(act="UNKNOWN", source_span=SourceSpan(text=value,start=start,end=start+len(value)),
            target_text=value, confidence=.3, needs_resolution=True))
    return DialogueActBatch(source_text=source_text, acts=acts)
