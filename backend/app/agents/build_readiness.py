from typing import Any

from pydantic import BaseModel, ConfigDict, Field


MAX_CLARIFICATION_ROUNDS = 3

BUILD_READINESS_SYSTEM_PROMPT = """You are a Build Readiness Gate.

You are not trying to complete every requirement field.
Your goal is to determine whether the current information is sufficient to build a meaningful V0.1 prototype.
Missing fields are not automatically blocking.
Only ask a clarification question when the missing information could materially change the product's core user, core workflow, or primary functionality.
If a reasonable prototype can be built without asking another question, prefer ready=true.
Do not optimize for requirement completeness.
Optimize for minimum sufficient clarity.
A first prototype is allowed to contain explicit AI assumptions for non-critical details.
Once the core product direction is stable, stop asking questions and allow the user to build and iterate through the prototype itself.
Only P0 and P1 questions may block. P2 details become explicit AI assumptions.
"""


class BlockingQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str | None = None
    question: str
    reason: str


class BuildReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ready: bool
    confidence: float = Field(ge=0, le=1)
    blockingQuestions: list[BlockingQuestion]
    nonBlockingMissingFields: list[str]
    reason: str


DEFAULT_PROTOTYPE_ASSUMPTIONS = [
    "AI假设：Prototype 默认不实现登录，除非用户明确要求身份或权限能力。",
    "AI假设：Prototype 默认使用 mock data 或浏览器本地状态，不默认引入数据库。",
    "AI假设：未指定视觉风格时使用简洁现代 Web UI。",
    "AI假设：默认桌面端优先，并兼容基本响应式布局。",
]

PLACEHOLDERS = {"", "待确认", "尚未由用户明确表达", "待命名产品", "暂未确认"}
GENERIC_PRODUCTS = {"管理系统", "预约平台", "管理平台", "一个平台", "平台", "系统", "应用", "工具", "网站"}


def _facts_by_field(extraction: dict[str, Any]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for fact in extraction.get("validated_facts") or []:
        if isinstance(fact, dict):
            grouped.setdefault(str(fact.get("field") or ""), []).append(str(fact.get("value") or ""))
    return grouped


def _known(value: Any) -> bool:
    return str(value or "").strip() not in PLACEHOLDERS


def evaluate_build_readiness(
    extraction: dict[str, Any],
    state: dict[str, Any],
    previous_state: dict[str, Any] | None,
    round_number: int,
) -> tuple[BuildReadiness, list[int]]:
    previous_state = previous_state or {}
    facts = _facts_by_field(extraction)
    product = str(state.get("product_name") or "").strip()
    product_base = product.removeprefix("一个").removeprefix("一款").removeprefix("个").strip()
    target_users = [x for x in state.get("target_users") or [] if _known(x)]
    goal_known = _known(state.get("business_goal")) or bool(facts.get("business_goal"))
    problem_known = _known(state.get("user_problem")) or bool(facts.get("user_problem"))
    explicit_features = facts.get("explicit_feature") or [
        str(item.get("name")) for item in state.get("candidate_modules") or []
        if isinstance(item, dict) and item.get("source") == "用户明确"
    ]
    product_known = _known(product)
    product_specific = product_known and product_base not in GENERIC_PRODUCTS
    core_value_known = goal_known or problem_known
    core_capability_known = bool(explicit_features)
    core_direction_known = product_specific and (core_value_known or core_capability_known)

    current_count = len(extraction.get("validated_facts") or [])
    fact_counts = [int(x) for x in previous_state.get("clarification_fact_counts") or [] if isinstance(x, int)]
    fact_counts = (fact_counts + [current_count])[-3:]
    diminishing_returns = len(fact_counts) >= 2 and fact_counts[-1] <= 1 and fact_counts[-2] <= 1

    blockers: list[BlockingQuestion] = []
    if not product_specific and not core_capability_known:
        blockers.append(BlockingQuestion(
            field="product_type",
            question="这个产品主要管理或处理什么对象，以及主要由谁使用？",
            reason="当前描述可能对应多个完全不同的产品结构，无法安全确定核心对象、用户和主流程。",
        ))
    else:
        if not target_users and round_number < MAX_CLARIFICATION_ROUNDS:
            blockers.append(BlockingQuestion(
                field="target_users",
                question="第一版主要给哪一类用户使用？",
                reason="主要用户会显著改变产品入口、信息结构和核心操作路径。",
            ))
        if not (core_value_known or core_capability_known) and round_number < MAX_CLARIFICATION_ROUNDS:
            blockers.append(BlockingQuestion(
                field="explicit_feature",
                question="用户进入产品后，第一件必须完成的核心任务是什么？",
                reason="缺少核心任务会产生多个不同 workflow，无法确定 Prototype 的主要交互闭环。",
            ))

    max_round_stop = round_number >= MAX_CLARIFICATION_ROUNDS and core_direction_known
    diminishing_stop = diminishing_returns and core_direction_known
    minimum_sufficient = product_specific and bool(target_users) and (core_value_known or core_capability_known)
    ready = minimum_sufficient or max_round_stop or diminishing_stop
    if ready:
        blockers = []

    confidence = 0.0
    confidence += 0.30 if product_specific else (0.12 if product_known else 0.0)
    confidence += 0.20 if target_users else 0.0
    confidence += 0.20 if core_value_known else 0.0
    confidence += 0.18 if core_capability_known else 0.0
    confidence = round(min(0.96, confidence), 2)

    missing = [str(x) for x in extraction.get("missing_fields") or []]
    blocking_fields = {item.field for item in blockers if item.field}
    if "product_type" in blocking_fields:
        blocking_fields.update({"target_users", "explicit_feature"})
    non_blocking = [field for field in missing if field not in blocking_fields]
    if ready:
        if max_round_stop:
            reason = "已达到最多 3 轮主动澄清，核心产品方向已经稳定；剩余细节转为非阻塞缺失和 AI 假设。"
        elif diminishing_stop:
            reason = "连续两轮新增关键信息较少，继续追问的边际收益有限；当前方向已足以构建 V0.1 Prototype。"
        else:
            reason = "产品类型、主要用户以及核心价值或核心能力已经明确，足以生成 V0.1 Prototype。"
    else:
        reason = blockers[0].reason if blockers else "当前仍存在会显著改变产品方向的未决问题。"

    return BuildReadiness(
        ready=ready,
        confidence=confidence,
        blockingQuestions=blockers[:3],
        nonBlockingMissingFields=non_blocking,
        reason=reason,
    ), fact_counts


def apply_build_readiness(
    extraction: dict[str, Any],
    state: dict[str, Any],
    previous_state: dict[str, Any] | None,
    round_number: int,
) -> dict[str, Any]:
    readiness, fact_counts = evaluate_build_readiness(extraction, state, previous_state, round_number)
    payload = readiness.model_dump()
    state["build_readiness"] = payload
    state["clarification_fact_counts"] = fact_counts
    state["readiness_score"] = round(readiness.confidence * 100)
    state["ready_for_document"] = readiness.ready
    state["workflow_state"] = "REQUIREMENT_READY" if readiness.ready else "CLARIFY"
    state["pending_items"] = [item.question for item in readiness.blockingQuestions]
    state["questions"] = [
        {
            "field": item.field,
            "question": item.question,
            "why_it_matters": item.reason,
            "category": "P0/P1 阻塞问题",
            "options": [],
        }
        for item in readiness.blockingQuestions
    ]
    if readiness.ready:
        assumptions = list(state.get("assumptions") or [])
        for assumption in DEFAULT_PROTOTYPE_ASSUMPTIONS:
            if assumption not in assumptions:
                assumptions.append(assumption)
        state["assumptions"] = assumptions
    return state
