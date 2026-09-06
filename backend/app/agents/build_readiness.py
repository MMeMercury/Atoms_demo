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
Model the remaining product decisions as a dependency tree. Ask only the current
frontier: a decision may be asked only after all of its prerequisite decisions
are settled. Do not ask a parent decision and its dependent decision together.
Look up externally verifiable facts when a trusted source is available, but let
the user decide product trade-offs. When the frontier is empty, require an
explicit shared-understanding confirmation before code generation starts.
"""


class BlockingQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str | None = None
    question: str
    reason: str
    decision_id: str = ""
    title: str = ""
    prerequisites: list[str] = Field(default_factory=list)
    options: list[str] = Field(default_factory=list)
    recommendation: str = ""
    answer_prefix: str = ""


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
    # Only an ontology-mapped explicit feature can settle the core capability.
    # A business rule, rejection or unmapped preference must not become a
    # feature merely because the proposal generator displayed a candidate card.
    explicit_features = facts.get("explicit_feature") or []
    product_known = _known(product)
    product_specific = product_known and product_base not in GENERIC_PRODUCTS
    core_value_known = goal_known or problem_known
    core_capability_known = bool(explicit_features)
    core_direction_known = product_specific and (core_value_known or core_capability_known)
    references = extraction.get("resolved_references") or []
    unresolved_references = extraction.get("unresolved_references") or []
    semantic_ambiguities = extraction.get("ambiguities") or []
    atoms_reference = "atoms" in product.lower() or any(
        str(item.get("canonical_name") or "").lower() == "atoms"
        for item in references if isinstance(item, dict)
    )

    current_count = len(extraction.get("validated_facts") or [])
    fact_counts = [int(x) for x in previous_state.get("clarification_fact_counts") or [] if isinstance(x, int)]
    fact_counts = (fact_counts + [current_count])[-3:]
    diminishing_returns = len(fact_counts) >= 2 and fact_counts[-1] <= 1 and fact_counts[-2] <= 1

    blockers: list[BlockingQuestion] = []
    if unresolved_references:
        mention = str(unresolved_references[0].get("mention") or "该产品")
        blockers.append(BlockingQuestion(
            field="product_type",
            question=f"我没有找到能确认“{mention}”身份的官方来源。你指的是哪个产品？",
            reason="搜索失败或搜索结果缺少官方来源时继续猜测，会把后续产品范围建立在错误事实之上。",
            decision_id="reference_identity",
            title="确认外部产品引用",
            options=["提供该产品的官方链接", "说明它所属的产品类别", "描述你想参考的具体能力", "不再参考这个产品"],
            recommendation="建议提供官方链接；如果没有链接，只描述你真正想参考的能力也可以继续收敛需求。",
            answer_prefix=f"“{mention}”指的是：",
        ))
    elif semantic_ambiguities and any(isinstance(item, dict) and item.get("branches") for item in semantic_ambiguities):
        ambiguity = next(item for item in semantic_ambiguities if isinstance(item, dict) and item.get("branches"))
        blockers.append(BlockingQuestion(
            field="product_type",
            question=f"“{ambiguity.get('expression')}”当前存在几个会改变主流程的合理方向，你要做哪一种？",
            reason=str(ambiguity.get("reason") or "不同解释会生成明显不同的 BuildSpec。"),
            decision_id="product_direction",
            title="选择产品业务分支",
            options=[str(item) for item in ambiguity.get("branches") or []] + ["补充其他业务场景"],
            recommendation="选择与你当前真实使用场景最接近的一项，并补充谁在什么情况下使用。",
            answer_prefix="产品方向是：",
        ))
    elif not product_specific and facts.get("user_problem") and any("Excel" in value for value in facts.get("user_problem") or []):
        blockers.append(BlockingQuestion(
            field="product_type",
            question="你希望这项自动化最终交付一个合并后的 Excel，还是一个可查看统计结果的页面？",
            reason="两种结果分别对应文件处理工具和持续使用的数据产品，会显著改变 Prototype 的输入、输出和交互。",
            decision_id="product_direction",
            title="确认问题解决形态",
            options=["生成一个合并后的 Excel", "生成统计结果页面", "两者都要，但先生成 Excel", "补充其他结果形态"],
            recommendation="如果当前主要痛点是月底人工合并，建议 V0.1 先生成合并后的 Excel，以最短路径验证价值。",
            answer_prefix="期望的最终结果是：",
        ))
    elif not product_specific and not core_capability_known:
        blockers.append(BlockingQuestion(
            field="product_type",
            question="这个产品主要管理或处理什么对象，以及主要由谁使用？",
            reason="当前描述可能对应多个完全不同的产品结构，无法安全确定核心对象、用户和主流程。",
            decision_id="product_direction",
            title="确定产品根节点",
            options=["补充一个真实使用场景", "说明主要处理的对象", "说明当前要替代的流程", "直接补充其他方向"],
            recommendation="建议先描述一个真实使用场景，并指出谁正在处理什么对象；这比先列功能更容易确定产品根节点。",
            answer_prefix="产品主要处理：",
        ))
    else:
        if not target_users and round_number < MAX_CLARIFICATION_ROUNDS:
            blockers.append(BlockingQuestion(
                field="target_users",
                question="第一版主要给哪一类用户使用？",
                reason="主要用户会显著改变产品入口、信息结构和核心操作路径。",
                decision_id="primary_audience",
                title="选择第一版核心用户",
                prerequisites=["product_direction"],
                options=(
                    ["独立开发者和创业者", "产品经理和业务人员", "企业内部产品团队", "其他核心用户"]
                    if atoms_reference else
                    ["个人用户", "一线业务人员", "团队管理者", "其他核心用户"]
                ),
                recommendation=(
                    "如果目标是验证类似 Atoms 的低门槛应用生成路径，建议 V0.1 先服务独立开发者和创业者；单一核心用户能让后续任务链更快收敛。"
                    if atoms_reference else
                    "建议只选择一类最常使用、问题最强烈的核心用户，其他角色先列为后续范围。"
                ),
                answer_prefix="目标用户是：",
            ))
        elif not (core_value_known or core_capability_known) and round_number < MAX_CLARIFICATION_ROUNDS:
            blockers.append(BlockingQuestion(
                field="explicit_feature",
                question="用户进入产品后，第一件必须完成的核心任务是什么？",
                reason="缺少核心任务会产生多个不同 workflow，无法确定 Prototype 的主要交互闭环。",
                decision_id="core_task",
                title="确定首个可验证闭环",
                prerequisites=["product_direction", "primary_audience"],
                options=(
                    ["描述需求并得到可确认的产品方案", "确认方案后生成可运行应用", "生成后通过对话继续修改应用", "补充其他核心任务"]
                    if atoms_reference else
                    ["输入信息并得到结果", "创建并持续管理记录", "提交后推动下一步协作", "补充其他核心任务"]
                ),
                recommendation=(
                    "建议把第一条闭环定义为“描述需求 → 澄清并确认方案 → 生成可运行应用”；它最能验证类似 Atoms 平台的核心价值。"
                    if atoms_reference else
                    "建议选择一条从用户输入到可见结果的最短闭环，先不要并列多个同等重要的主流程。"
                ),
                answer_prefix="第一版核心任务是：",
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
    # A proposal model may suggest capabilities, but cannot rewrite user facts.
    facts = _facts_by_field(extraction)
    state["confirmed_facts"] = [x["value"] for x in extraction.get("validated_facts") or [] if x.get("status") in {"explicit", "normalized_explicit"}]
    state["target_users"] = facts.get("target_users", [])
    for field in ("business_goal", "user_problem"):
        state[field] = "；".join(facts.get(field, [])) or "尚未由用户明确表达"
    readiness, fact_counts = evaluate_build_readiness(extraction, state, previous_state, round_number)
    payload = readiness.model_dump()
    state["build_readiness"] = payload
    state["clarification_fact_counts"] = fact_counts
    state["readiness_score"] = round(readiness.confidence * 100)
    state["ready_for_document"] = readiness.ready
    state["workflow_state"] = "REQUIREMENT_READY" if readiness.ready else "CLARIFY"
    state["pending_items"] = [item.question for item in readiness.blockingQuestions]
    previous_grilling = previous_state.get("grilling_state") if isinstance(previous_state, dict) else {}
    previous_grilling = previous_grilling if isinstance(previous_grilling, dict) else {}
    question_numbers = dict(previous_grilling.get("question_numbers") or {})
    next_number = max(1, int(previous_grilling.get("next_question_number") or 1))
    for item in readiness.blockingQuestions:
        if item.decision_id and item.decision_id not in question_numbers:
            question_numbers[item.decision_id] = next_number
            next_number += 1
    settled_decisions = []
    settled_product = str(state.get("product_name") or "").strip()
    settled_product_base = settled_product.removeprefix("一个").removeprefix("一款").removeprefix("个").strip()
    if settled_product not in PLACEHOLDERS and settled_product_base not in GENERIC_PRODUCTS:
        settled_decisions.append("product_direction")
    if state.get("target_users"):
        settled_decisions.append("primary_audience")
    facts = _facts_by_field(extraction)
    if facts.get("explicit_feature") or _known(state.get("business_goal")) or _known(state.get("user_problem")):
        settled_decisions.append("core_task")
    state["grilling_state"] = {
        "round": round_number,
        "frontier": [item.decision_id for item in readiness.blockingQuestions if item.decision_id],
        "settled_decisions": settled_decisions,
        "question_numbers": question_numbers,
        "next_question_number": next_number,
        "awaiting_shared_confirmation": readiness.ready,
        "fact_finding": extraction.get("resolved_references") or [],
    }
    state["questions"] = [
        {
            "id": f"Q{question_numbers.get(item.decision_id, index + 1)}",
            "field": item.field,
            "decision_id": item.decision_id,
            "title": item.title,
            "question": item.question,
            "why_it_matters": item.reason,
            "category": "GRILLING FRONTIER · PIVOT" if not item.prerequisites else "GRILLING FRONTIER",
            "prerequisites": item.prerequisites,
            "options": item.options,
            "recommendation": item.recommendation,
            "answer_prefix": item.answer_prefix,
        }
        for index, item in enumerate(readiness.blockingQuestions)
    ]
    if readiness.ready:
        assumptions = list(state.get("assumptions") or [])
        for assumption in DEFAULT_PROTOTYPE_ASSUMPTIONS:
            if assumption not in assumptions:
                assumptions.append(assumption)
        state["assumptions"] = assumptions
    return state
