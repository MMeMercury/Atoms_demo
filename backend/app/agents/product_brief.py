from backend.app.requirements.ontology import field_label
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


BriefSource = Literal["User Fact", "AI Normalization", "AI Suggestion", "AI Assumption"]

PRODUCT_BRIEF_SYSTEM_PROMPT = """You are producing a minimum sufficient Product Brief, not a full PRD.

Your goal is to make the V0.1 product scope clear enough for the user to confirm and for a prototype to be built.
Do not expand the document merely because more product management sections could be written.
Do not generate technical architecture, database schemas, API designs, security plans, analytics plans, risk registers, or detailed test plans unless explicitly required at this stage.
Prefer omission over premature specification.
Avoid repeating the same requirement as module + user story + functional requirement + workflow + acceptance test.
Express each product idea once at the most useful level.
Stop when the prototype scope is clear.

The brief has exactly six sections: product definition; target users and core problem/value; 3-6 V0.1 core capabilities; one core user flow; 3-5 important non-goals; non-blocking open items.
Every item must retain its source as User Fact, AI Normalization, AI Suggestion, or AI Assumption.
"""


class BriefItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=300)
    source: BriefSource


class ProductBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    productDefinition: list[BriefItem] = Field(min_length=1, max_length=2)
    targetUsersAndCoreProblem: list[BriefItem] = Field(min_length=1, max_length=4)
    coreCapabilities: list[BriefItem] = Field(min_length=1, max_length=6)
    coreUserFlow: list[BriefItem] = Field(min_length=2, max_length=7)
    nonGoals: list[BriefItem] = Field(min_length=1, max_length=5)
    nonBlockingOpenItems: list[BriefItem] = Field(max_length=10)


FIELD_LABELS = {
    "business_rule": "详细业务规则可在 Prototype 验证后继续确认",
    "success_metric": "正式产品成功指标尚未确认",
    "constraint": "正式部署与技术约束尚未确认",
    "usage_scenario": "更多使用场景暂不阻塞第一版",
    "user_problem": "更完整的用户问题背景可后续补充",
    "business_goal": "量化业务目标可在第一版反馈后补充",
    "target_users": "次要用户群体尚未确认",
    "explicit_feature": "扩展能力不阻塞当前核心闭环",
}


def _source_for_status(status: str) -> BriefSource:
    return "User Fact" if status == "explicit" else "AI Normalization"


def _fact_items(extraction: dict[str, Any], field: str) -> list[BriefItem]:
    return [
        BriefItem(text=str(fact.get("value")), source=_source_for_status(str(fact.get("status"))))
        for fact in extraction.get("validated_facts") or []
        if isinstance(fact, dict) and fact.get("field") == field and fact.get("value") and fact.get("status") in {"explicit", "normalized_explicit"}
    ]


def _append_unique(items: list[BriefItem], item: BriefItem, limit: int) -> None:
    key = "".join(item.text.lower().split())
    if key and not any("".join(existing.text.lower().split()) == key for existing in items):
        if len(items) < limit:
            items.append(item)


def _non_goals(product: str) -> list[BriefItem]:
    if any(word in product for word in ("金融", "投顾", "投资")):
        values = ["不执行自动交易", "不生成个性化投资组合", "不管理用户真实资产"]
    elif any(word in product for word in ("课程", "学习", "作业")):
        values = ["不建设完整教务后台", "不处理课程付费", "不扩展到复杂权限体系"]
    else:
        values = ["不建设完整运营后台", "不引入非核心协作流程", "不实现正式生产级账号与权限体系"]
    return [BriefItem(text=value, source="AI Assumption") for value in values]


def build_product_brief(extraction: dict[str, Any], state: dict[str, Any]) -> ProductBrief:
    product = str(state.get("product_name") or "待命名产品")
    users = [str(x) for x in state.get("target_users") or []]
    goal = str(state.get("business_goal") or "")
    problem = str(state.get("user_problem") or "")

    product_facts = _fact_items(extraction, "product_type")
    product_source: BriefSource = product_facts[0].source if product_facts else "AI Normalization"
    definition = product
    if users:
        definition += f"，主要面向{'、'.join(users[:2])}"
    if goal not in {"", "待确认", "尚未由用户明确表达"}:
        definition += f"，用于{goal}"
    definition += "。"

    target_problem: list[BriefItem] = []
    for item in _fact_items(extraction, "target_users"):
        _append_unique(target_problem, BriefItem(text=f"目标用户：{item.text}", source=item.source), 4)
    if problem not in {"", "待确认", "尚未由用户明确表达"}:
        problem_items = _fact_items(extraction, "user_problem")
        source = problem_items[0].source if problem_items else "AI Normalization"
        _append_unique(target_problem, BriefItem(text=f"核心问题：{problem}", source=source), 4)
    if goal not in {"", "待确认", "尚未由用户明确表达"}:
        goal_items = _fact_items(extraction, "business_goal")
        source = goal_items[0].source if goal_items else "AI Normalization"
        _append_unique(target_problem, BriefItem(text=f"核心价值：{goal}", source=source), 4)
    if not target_problem:
        target_problem.append(BriefItem(text="核心用户与价值依据当前最小范围执行", source="AI Assumption"))

    capabilities: list[BriefItem] = []
    for item in _fact_items(extraction, "explicit_feature"):
        _append_unique(capabilities, item, 6)
    for module in state.get("candidate_modules") or []:
        if not isinstance(module, dict) or not module.get("name"):
            continue
        source: BriefSource = "User Fact" if module.get("source") == "用户明确" else "AI Suggestion"
        _append_unique(capabilities, BriefItem(text=str(module["name"]), source=source), 6)
    if not capabilities:
        capabilities.append(BriefItem(text="完成一次最核心的用户任务并获得结果反馈", source="AI Assumption"))
    while len(capabilities) < 3:
        defaults = ["核心任务入口", "结果查看与反馈", "本地状态更新"]
        _append_unique(capabilities, BriefItem(text=defaults[len(capabilities)], source="AI Assumption"), 6)

    if any(word in product for word in ("金融", "投顾", "投资")):
        flow_values = ["输入关注的市场主题", "查看筛选后的市场信息", "阅读市场变化建议", "将结果作为投资参考"]
    elif any(word in product for word in ("课程", "学习", "作业")):
        flow_values = ["进入课程列表", "查看目标课程", "记录作业完成情况", "查看更新后的完成状态"]
    else:
        flow_values = ["进入核心任务", "提供必要输入", "完成主要操作", "查看结果反馈"]
    normalized_capability_texts = {item.text for item in _fact_items(extraction, "explicit_feature")}
    flow = [
        BriefItem(
            text=value,
            source="AI Normalization" if any(token in value for token in normalized_capability_texts) else "AI Assumption",
        )
        for value in flow_values
    ]

    explicit_flow = _fact_items(extraction, "workflow")
    if explicit_flow:
        flow = explicit_flow[:6]
        if len(flow) == 1:
            flow.append(BriefItem(text="查看操作结果", source="AI Assumption"))
    exclusions = _fact_items(extraction, "out_of_scope")
    readiness = state.get("build_readiness") or {}
    open_items = [
        BriefItem(text=FIELD_LABELS.get(str(field), f"{field_label(str(field))}可后续确认"), source="AI Assumption")
        for field in readiness.get("nonBlockingMissingFields") or []
    ]
    for value in ("是否需要正式账号系统", "具体数据来源", "最终部署方式"):
        _append_unique(open_items, BriefItem(text=value, source="AI Assumption"), 10)

    return ProductBrief(
        productDefinition=[BriefItem(text=definition, source=product_source)],
        targetUsersAndCoreProblem=target_problem,
        coreCapabilities=capabilities[:6],
        coreUserFlow=flow,
        nonGoals=exclusions[:5] or _non_goals(product),
        nonBlockingOpenItems=open_items[:10],
    )


def product_brief_text(brief: dict[str, Any]) -> str:
    sections = [
        ("01 产品定义", "productDefinition"),
        ("02 目标用户与核心问题", "targetUsersAndCoreProblem"),
        ("03 V0.1 核心能力", "coreCapabilities"),
        ("04 核心用户流程", "coreUserFlow"),
        ("05 V0.1 明确不做", "nonGoals"),
        ("06 未确认但不阻塞 Build 的事项", "nonBlockingOpenItems"),
    ]
    blocks: list[str] = []
    for title, key in sections:
        values = brief.get(key) or []
        lines = [f"{index + 1}. {item['text']} [{item['source']}]" for index, item in enumerate(values)]
        blocks.append(title + "\n" + ("\n".join(lines) if lines else "无"))
    return "\n\n".join(blocks)
