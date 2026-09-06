from backend.app.requirements.state import merge_requirement_state
import html
import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.app.agents.build_readiness import BUILD_READINESS_SYSTEM_PROMPT, apply_build_readiness
from backend.app.agents.fact_parser import extract_requirement_facts, validate_extraction
from backend.app.agents.product_brief import PRODUCT_BRIEF_SYSTEM_PROMPT, build_product_brief, product_brief_text
from backend.app.config.settings import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL


@dataclass(frozen=True)
class AgentResult:
    content: str
    mode: str
    data: dict[str, Any] | None = None


def _model(temperature: float = 0.25) -> ChatOpenAI:
    return ChatOpenAI(
        model=DEEPSEEK_MODEL,
        api_key=DEEPSEEK_API_KEY,
        base_url=DEEPSEEK_BASE_URL,
        temperature=temperature,
        timeout=90,
        max_retries=1,
    )


def _invoke(system_prompt: str, user_prompt: str, temperature: float = 0.25) -> str:
    response = _model(temperature).invoke(
        [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    )
    return str(response.content).strip()


def _extract_json(raw: str) -> dict[str, Any]:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    decoder = json.JSONDecoder()
    candidates = [cleaned]
    candidates.extend(cleaned[index:] for index, char in enumerate(cleaned) if char == "{")
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            value, _ = decoder.raw_decode(candidate.lstrip())
        except (json.JSONDecodeError, TypeError) as exc:
            last_error = exc
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("模型未返回 JSON 对象") from last_error


def _text_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _normalize_analysis(data: dict[str, Any], round_number: int) -> dict[str, Any]:
    state: dict[str, Any] = {
        "product_name": str(data.get("product_name") or "待命名产品").strip(),
        "target_users": _text_list(data.get("target_users")),
        "user_problem": str(data.get("user_problem") or "待确认").strip(),
        "business_goal": str(data.get("business_goal") or "待确认").strip(),
        "scenarios": _text_list(data.get("scenarios")),
        "constraints": _text_list(data.get("constraints")),
        "confirmed_facts": _text_list(data.get("confirmed_facts")),
        "explicit_facts": _text_list(data.get("explicit_facts")),
        "assumptions": _text_list(data.get("assumptions")),
        "candidate_modules": [],
        "ai_suggestions": [],
        "pending_items": _text_list(data.get("pending_items")),
        "conflicts": [],
        "questions": [],
        "changes": [],
        "readiness_score": max(0, min(100, int(data.get("readiness_score") or 0))),
        "ready_for_document": bool(data.get("ready_for_document")),
        "build_readiness": data.get("build_readiness") if isinstance(data.get("build_readiness"), dict) else {},
        "clarification_fact_counts": [int(x) for x in data.get("clarification_fact_counts") or [] if isinstance(x, int)],
        "workflow_state": str(data.get("workflow_state") or "EVALUATE_READINESS"),
        "round_number": round_number,
    }
    for item in data.get("candidate_modules") or []:
        if isinstance(item, dict) and item.get("name"):
            state["candidate_modules"].append({
                "name": str(item["name"]).strip(),
                "description": str(item.get("description") or "").strip(),
                "source": "用户明确" if str(item.get("source")) == "用户明确" else "AI建议",
                "priority": str(item.get("priority") or "V0.1候选").strip(),
            })
    for item in data.get("ai_suggestions") or []:
        if isinstance(item, dict) and item.get("suggestion"):
            state["ai_suggestions"].append({
                "suggestion": str(item["suggestion"]).strip(),
                "rationale": str(item.get("rationale") or "用于形成最小可验证闭环").strip(),
            })
    for item in data.get("conflicts") or []:
        if isinstance(item, dict) and item.get("description"):
            state["conflicts"].append({
                "description": str(item["description"]).strip(),
                "impact": str(item.get("impact") or "可能影响范围或验收结果").strip(),
            })
    for item in (data.get("questions") or [])[:3]:
        if isinstance(item, dict) and item.get("question"):
            state["questions"].append({
                "question": str(item["question"]).strip(),
                "why_it_matters": str(item.get("why_it_matters") or "答案会影响需求范围").strip(),
                "category": str(item.get("category") or "待确认").strip(),
                "options": _text_list(item.get("options"))[:4],
            })
    for item in data.get("changes") or []:
        if isinstance(item, dict) and item.get("change"):
            state["changes"].append({
                "change": str(item["change"]).strip(),
                "reason": str(item.get("reason") or "根据本轮用户补充更新").strip(),
            })
    if state["questions"]:
        state["ready_for_document"] = False
    return state


def _analysis_text(state: dict[str, Any]) -> str:
    sections = [
        ("产品或功能名称", [state["product_name"]]),
        ("目标用户", state["target_users"] or ["待确认"]),
        ("用户问题", [state["user_problem"]]),
        ("业务目标", [state["business_goal"]]),
        ("核心场景", state["scenarios"] or ["待确认"]),
        ("已知限制", state["constraints"] or ["暂未确认"]),
        ("用户明确表达", state["explicit_facts"] or ["暂未提取到可独立确认的事实"]),
        ("已确认事实", state["confirmed_facts"] or ["暂未形成经过多轮确认的事实"]),
        ("V0.1候选模块", [f"{x['name']}：{x['description']}（{x['source']}）" for x in state["candidate_modules"]] or ["待形成候选模块"]),
        ("AI建议", [f"{x['suggestion']}；理由：{x['rationale']}" for x in state["ai_suggestions"]] or ["本轮未新增建议"]),
        ("AI假设", state["assumptions"] or ["本轮未新增假设"]),
        ("待确认", state["pending_items"] or ["暂无"]),
    ]
    if state["conflicts"]:
        sections.append(("信息冲突", [f"{x['description']}；影响：{x['impact']}" for x in state["conflicts"]]))
    if state["changes"]:
        sections.append(("本轮变化", [f"{x['change']}；原因：{x['reason']}" for x in state["changes"]]))
    if state["questions"]:
        sections.append(("本轮关键问题", [
            f"{i + 1}. {x['question']}（{x['category']}；影响：{x['why_it_matters']}）"
            for i, x in enumerate(state["questions"])
        ]))
    readiness = state.get("build_readiness") or {}
    if readiness:
        sections.append(("Prototype 构建就绪判断", [
            "可以构建" if readiness.get("ready") else "需要澄清阻塞问题",
            str(readiness.get("reason") or ""),
            "非阻塞缺失：" + ("、".join(readiness.get("nonBlockingMissingFields") or []) or "无"),
        ]))
    sections.append(("需求就绪度", [f"{state['readiness_score']} 分（仅展示，不作为字段完整率门槛）"]))
    return "\n\n".join(f"{title}\n" + "\n".join(items) for title, items in sections)


def _extract_explicit_facts(source: str) -> list[str]:
    facts: list[str] = []
    for sentence in re.split(r"[。；;\n]+", source):
        sentence = sentence.strip(" ，,：:")
        if len(sentence) >= 3 and sentence not in facts:
            facts.append(sentence)
    return facts[:8]


def _extract_target_users(source: str) -> list[str]:
    users: list[str] = []
    patterns = [r"(?:面向|给|供)([^，。；]{2,20}?)(?:使用|用|提供)", r"(?:目标用户|用户)(?:是|为|包括)\s*([^，。；]{2,24})"]
    for pattern in patterns:
        for match in re.findall(pattern, source):
            value = match.strip(" 的")
            if value and value not in users:
                users.append(value)
    for known_role in ("个人用户", "团队成员", "业务管理者", "管理员", "商家", "店主", "学生", "教师", "家长", "运营人员"):
        if known_role in source and not any(known_role in user for user in users):
            users.append(known_role)
    return users[:4]


def _candidate_modules(source: str, previous: list[dict[str, Any]]) -> list[dict[str, str]]:
    modules = [dict(item) for item in previous if isinstance(item, dict) and item.get("name")]
    mappings = [
        (("市场", "行情"), "市场信息聚合", "汇总与用户目标相关的市场变化信息，具体数据范围待确认"),
        (("投顾", "投资建议"), "投资建议工作区", "组织建议、依据与用户反馈，具体建议边界待确认"),
        (("投资", "组合"), "投资组合分析", "分析用户关注的投资对象组合，是否进入 V0.1 待确认"),
        (("宠物",), "宠物档案", "集中维护宠物基础信息，作为健康记录的归属入口"),
        (("疫苗", "用药", "健康"), "健康记录", "记录疫苗、用药或健康事件并形成时间线"),
        (("提醒", "通知"), "提醒计划", "围绕已记录事项设置时间并反馈执行状态"),
        (("任务", "待办", "看板"), "任务工作区", "围绕任务创建、推进和完成形成主流程"),
        (("客户", "CRM", "线索"), "客户与线索", "沉淀客户信息并跟踪关键进展"),
        (("销售", "商机"), "销售流程", "展示从机会进入到结果确认的阶段变化"),
        (("课程", "学习", "学员"), "学习内容与目标", "组织学习对象并追踪阶段结果"),
        (("预约", "预订"), "预约流程", "选择对象和时间并确认预约结果"),
        (("商品", "商城", "电商"), "商品浏览", "发现、筛选并查看候选商品"),
        (("购物车", "订单", "购买"), "购买流程", "从选择商品到确认结果形成交易主链"),
        (("旅行", "行程", "目的地"), "行程规划", "组织目的地、日期和活动安排"),
        (("数据", "分析", "仪表盘", "指标"), "数据概览", "呈现用户明确关注的指标与变化"),
    ]
    for keywords, name, description in mappings:
        if any(keyword.lower() in source.lower() for keyword in keywords) and not any(x.get("name") == name for x in modules):
            modules.append({"name": name, "description": description, "source": "AI建议", "priority": "V0.1候选"})
    feature_match = re.search(r"(?:包含|包括|支持|需要)([^。；\n]+)", source)
    if feature_match:
        feature_text = re.split(r"，(?:目标|用于|希望|面向)(?:是|为)?", feature_match.group(1), maxsplit=1)[0]
        for value in re.split(r"[、，,及和与]", feature_text):
            value = re.sub(r"(?:等)?(?:功能|模块)?$", "", value.strip())
            if 2 <= len(value) <= 16 and not any(x.get("name") == value for x in modules):
                modules.append({"name": value, "description": f"落实用户明确提出的“{value}”能力", "source": "用户明确", "priority": "V0.1候选"})
    if not modules:
        topic = source[:28].strip(" ，。")
        modules.append({"name": "核心任务入口", "description": f"围绕“{topic}”完成一次最核心的用户任务", "source": "AI建议", "priority": "V0.1候选"})
    if len(modules) < 4:
        suggestions = [
            {"name": "结果与反馈", "description": "让用户能确认关键操作是否成功以及下一步做什么", "source": "AI建议", "priority": "V0.1候选"},
            {"name": "历史与进度", "description": "在产品确实需要持续追踪时保留结果变化", "source": "AI建议", "priority": "待确认"},
        ]
        for item in suggestions:
            if len(modules) >= 4:
                break
            if not any(x.get("name") == item["name"] for x in modules):
                modules.append(item)
    return modules[:6]


def _fallback_analysis(
    prompt: str,
    history: list[dict[str, str]],
    previous_state: dict[str, Any],
    round_number: int,
) -> dict[str, Any]:
    source = prompt.strip()
    all_user_text = "\n".join(
        str(x.get("content", "")).strip() for x in history if x.get("role") == "user"
    ).strip() or source
    first_request = next(
        (str(x.get("content", "")).strip() for x in history if x.get("role") == "user"),
        source,
    )
    named_product = re.search(r"(?:使用的|用的)([^，。；]{2,30})", first_request)
    product_name = named_product.group(1) if named_product else re.sub(
        r"^(帮我|请|我想|需要一个|需要|创建一个|创建|做一个|设计一个)", "", first_request
    )
    product_name = product_name.split("，", 1)[0].split("。", 1)[0][:32] or "待命名产品"
    user_messages = [str(x.get("content", "")).strip() for x in history if x.get("role") == "user"]
    confirmed = list(previous_state.get("confirmed_facts") or [])
    explicit_facts = list(previous_state.get("explicit_facts") or [])
    for fact in _extract_explicit_facts(source):
        if fact not in explicit_facts:
            explicit_facts.append(fact)
    if round_number > 1 and user_messages:
        fact = f"第 {round_number} 轮确认：{user_messages[-1]}"
        if fact not in confirmed:
            confirmed.append(fact)
    target_users = list(previous_state.get("target_users") or [])
    for user in _extract_target_users(all_user_text):
        if user not in target_users:
            target_users.append(user)
    modules = _candidate_modules(all_user_text, list(previous_state.get("candidate_modules") or []))
    granular_facts: list[str] = [f"产品名称或形态：{product_name}"]
    if target_users:
        granular_facts.append(f"目标用户：{'、'.join(target_users)}")
    user_named_modules = [str(x.get("name")) for x in modules if x.get("source") == "用户明确"]
    if user_named_modules:
        granular_facts.append(f"用户明确提出的内容：{'、'.join(user_named_modules)}")
    goal_match = re.search(r"(?:目标|目的是|希望)(?:是|为)?([^。；\n]+)", all_user_text)
    if goal_match:
        granular_facts.append(f"用户目标：{goal_match.group(1).strip(' ，,：:')}")
    explicit_facts = granular_facts + [x for x in explicit_facts if x not in granular_facts]
    if round_number > 1:
        for module in modules:
            name = str(module.get("name", ""))
            if not name:
                continue
            if re.search(rf"(?:删除|不要|不需要|移除)[^。；\n]{{0,8}}{re.escape(name)}|{re.escape(name)}[^。；\n]{{0,8}}(?:删除|不要|不需要|移除)", source):
                module["priority"] = "删除"
            elif re.search(rf"(?:后置|以后|下一版)[^。；\n]{{0,8}}{re.escape(name)}|{re.escape(name)}[^。；\n]{{0,8}}(?:后置|以后|下一版)", source):
                module["priority"] = "后置"
            elif name in source:
                module["priority"] = "V0.1已确认"
    module_names = [x["name"] for x in modules]
    questions: list[dict[str, Any]] = []
    if round_number == 1:
        if not target_users:
            questions.append({
                "category": "核心用户分歧",
                "question": "这个 V0.1 首先为哪一类用户解决问题？",
                "why_it_matters": "不同主用户会改变首页入口、信息重点和主流程。",
                "options": ["个人用户", "团队成员", "业务管理者", "补充其他用户"],
            })
        questions.append({
            "category": "V0.1范围分歧",
            "question": f"候选模块中，V0.1 必须形成闭环的是哪些：{'、'.join(module_names[:4])}？",
            "why_it_matters": "先确认最小闭环，避免在产品方向未定时扩张实现范围。",
            "options": module_names[:4],
        })
        questions.append({
            "category": "核心结果分歧",
            "question": "用户完成一次核心操作后，最需要立即得到什么结果？",
            "why_it_matters": "结果定义会决定主流程终点和后续验收标准。",
            "options": ["得到明确结果", "形成可追踪记录", "推动下一步协作", "获得提醒或建议"],
        })
    elif round_number == 2:
        questions = [
            {
                "category": "主流程收敛",
                "question": f"在 {'、'.join(module_names[:3])} 之间，用户最常发生的一条完整操作路径是什么？",
                "why_it_matters": "它会决定 V0.1 的页面顺序和产品主干。",
                "options": ["创建后立即查看结果", "先浏览再选择操作", "持续记录并回顾", "多人提交后确认"],
            },
            {
                "category": "业务规则分歧",
                "question": "哪一条业务规则最不能由产品替用户决定？",
                "why_it_matters": "这类规则错误会让候选方案即使能运行也无法真实使用。",
                "options": ["谁可以操作", "状态如何变化", "何时提醒或截止", "结果如何确认"],
            },
            {
                "category": "非目标确认",
                "question": "哪些候选能力明确不进入 V0.1？",
                "why_it_matters": "明确非目标能让方案真正收敛，而不是不断叠加模块。",
                "options": module_names[-3:] if len(module_names) >= 3 else module_names,
            },
        ]
    raw_state = {
        "product_name": previous_state.get("product_name") or product_name,
        "target_users": target_users,
        "user_problem": previous_state.get("user_problem") or f"围绕“{first_request[:100]}”完成用户当前难以高效完成的核心任务，具体替代方式待确认。",
        "business_goal": previous_state.get("business_goal") or "先验证核心任务是否形成可用闭环，量化业务目标在产品范围收敛后确认。",
        "scenarios": list(previous_state.get("scenarios") or []),
        "constraints": list(previous_state.get("constraints") or []),
        "confirmed_facts": confirmed,
        "explicit_facts": explicit_facts,
        "candidate_modules": modules,
        "ai_suggestions": [
            {"suggestion": f"V0.1 优先验证“{module_names[0]}”到结果反馈的单条闭环", "rationale": "先证明用户价值，再决定是否扩展模块和技术能力"},
        ],
        "assumptions": ["AI假设：候选模块只是讨论起点，未标记为“用户明确”的模块都可以删除或后置。"],
        "pending_items": [x["category"] for x in questions],
        "conflicts": list(previous_state.get("conflicts") or []),
        "questions": questions,
        "changes": ([{"change": "已记录本轮用户补充并更新需求上下文", "reason": "避免重复询问已经回答的信息"}] if round_number > 1 else []),
        "readiness_score": min(92, 40 + (round_number - 1) * 26),
        "ready_for_document": not questions,
    }
    return _normalize_analysis(raw_state, round_number)


def analyze_requirements(
    prompt: str,
    history: list[dict[str, str]] | None = None,
    previous_state: dict[str, Any] | None = None,
    round_number: int = 1,
) -> AgentResult:
    history, previous_state = history or [], previous_state or {}
    parsed = extract_requirement_facts(prompt, previous_state.get("fact_extraction") or {})
    proposed = generate_product_proposal(
        parsed.extraction,
        previous_state=previous_state,
        round_number=round_number,
    )
    state = dict(proposed.data or {})
    state["fact_extraction"] = parsed.extraction
    state["parser_mode"] = parsed.mode
    return AgentResult(proposed.content, proposed.mode, state)


def _fallback_product_proposal(
    extraction: dict[str, Any],
    previous_state: dict[str, Any],
    round_number: int,
) -> dict[str, Any]:
    facts = extraction.get("validated_facts") or extraction.get("explicit_facts") or []
    fact_values = [str(item.get("value")) for item in facts if isinstance(item, dict)]
    by_field: dict[str, list[str]] = {}
    for item in facts:
        if isinstance(item, dict):
            by_field.setdefault(str(item.get("field")), []).append(str(item.get("value")))

    product_name = (by_field.get("product_name") or by_field.get("product_type") or [previous_state.get("product_name") or "待命名产品"])[0]
    target_users = by_field.get("target_users") or list(previous_state.get("target_users") or [])
    explicit_modules = [
        {"name": value, "description": f"落实事实提取器识别出的明确能力“{value}”", "source": "用户明确", "priority": "V0.1候选"}
        for value in by_field.get("explicit_feature", [])
    ]
    fact_text = "；".join(fact_values)
    proposal_seed = explicit_modules + list(previous_state.get("candidate_modules") or [])
    suggested_modules = _candidate_modules(fact_text, proposal_seed)
    modules: list[dict[str, Any]] = []
    for item in explicit_modules + suggested_modules:
        existing = next((x for x in modules if x.get("name") == item.get("name")), None)
        if existing:
            if item.get("source") == "用户明确":
                existing.update(item)
        else:
            modules.append(item)
    corrections = extraction.get("corrections") or []
    for correction in corrections:
        previous_value = str(correction.get("previous_value") or "")
        new_value = str(correction.get("new_value") or "")
        for module in modules:
            if previous_value and previous_value in str(module.get("name")):
                module["priority"] = "删除" if new_value == "已删除" else "已修正"

    module_names = [str(x.get("name")) for x in modules if x.get("priority") != "删除"]
    missing = set(extraction.get("missing_fields") or [])
    questions: list[dict[str, Any]] = []
    if round_number == 1:
        if "target_users" in missing:
            questions.append({"category": "核心用户分歧", "question": "V0.1 首先服务哪一类核心用户？", "why_it_matters": "目标用户会改变产品入口和核心任务。", "options": ["个人用户", "团队成员", "业务管理者", "补充其他用户"]})
        questions.append({"category": "候选范围分歧", "question": f"哪些候选模块必须进入 V0.1：{'、'.join(module_names[:4])}？", "why_it_matters": "需要先确认最小产品闭环，候选模块并不等于最终需求。", "options": module_names[:4]})
        if "business_goal" in missing:
            questions.append({"category": "核心结果分歧", "question": "用户完成核心任务后，产品必须产生什么结果？", "why_it_matters": "结果定义决定主流程终点。", "options": ["得到即时结果", "形成可追踪记录", "推动下一步协作", "获得提醒或建议"]})
    elif round_number == 2:
        questions = [
            {"category": "主流程收敛", "question": f"围绕 {'、'.join(module_names[:3])}，最常发生的完整操作路径是什么？", "why_it_matters": "主路径决定 V0.1 产品骨架。", "options": ["输入后得到结果", "浏览后选择操作", "持续记录并回顾", "提交后由他人确认"]},
            {"category": "关键规则", "question": "哪一条业务规则必须由你明确决定？", "why_it_matters": "产品方案生成器不能替用户决定关键业务规则。", "options": ["谁可以操作", "状态如何变化", "何时提醒", "结果如何确认"]},
            {"category": "非目标", "question": "哪些候选能力明确不进入 V0.1？", "why_it_matters": "明确非目标才能真正收敛范围。", "options": module_names[-4:]},
        ]
    explicit_strings = [f"{item.get('field')}：{item.get('value')}" for item in facts if isinstance(item, dict)]
    state = {
        "product_name": product_name,
        "target_users": target_users,
        "user_problem": (by_field.get("user_problem") or ["尚未由用户明确表达"])[0],
        "business_goal": (by_field.get("business_goal") or ["尚未由用户明确表达"])[0],
        "scenarios": by_field.get("usage_scenario") or [],
        "constraints": by_field.get("constraint") or [],
        "explicit_facts": explicit_strings,
        "confirmed_facts": list(previous_state.get("confirmed_facts") or []),
        "candidate_modules": modules,
        "ai_suggestions": [{"suggestion": f"优先验证“{module_names[0] if module_names else '核心任务'}”到结果反馈的单条闭环", "rationale": "先验证产品价值，再扩展候选模块"}],
        "assumptions": [
            "AI假设：所有 AI建议 模块均可删除或后置，不视为用户事实。",
            *[
                "AI假设：" + str(item.get("claim") or "")
                for item in extraction.get("candidate_assumptions") or []
                if isinstance(item, dict) and item.get("claim")
            ],
        ],
        "pending_items": [x["category"] for x in questions],
        "conflicts": [],
        "questions": questions[:3],
        "changes": [{"change": f"识别到 {len(corrections)} 项用户修正", "reason": "事实提取器检测到明确修正表达"}] if corrections else [],
        "readiness_score": min(95, 42 + (round_number - 1) * 27),
        "ready_for_document": not questions,
    }
    return _normalize_analysis(state, round_number)


def generate_product_proposal(
    extraction: dict[str, Any],
    previous_state: dict[str, Any] | None = None,
    round_number: int = 1,
) -> AgentResult:
    previous_state = previous_state or {}
    source = str(extraction.get("source_text") or "")
    checked = validate_extraction(extraction, source)
    if not checked["validation"]["passed"]:
        raise ValueError("事实提取结果未通过程序校验")
    checked = merge_requirement_state(checked, previous_state)
    if DEEPSEEK_API_KEY:
        system_prompt = """你是产品方案生成器。你只能读取已经通过程序校验的 atomic semantic claims、validated_facts、unmapped_facts 和 candidate_assumptions，不得重新解析用户原文，也不得修改、补写、合并或重新解释用户事实。unmapped_facts 必须被保留为偏好、例子、引用或未知信息；candidate_assumptions 只能作为候选，不能写入用户明确事实。
你的职责是：基于事实提出 V0.1 候选产品模块；将每个模块标记为“用户明确”或“AI建议”；提出可选择的产品方向和必要 AI 假设；找出影响目标用户、核心闭环、业务规则或非目标的关键分歧。
产品需求收敛前禁止生成页面设计、技术方案、认证、数据库、CRUD、API 或代码。
问题只是候选项，最终是否继续追问由独立 Build Readiness Gate 决定。不得为了填满 ontology 主动询问 success_metric、constraint、business_rule 或 usage_scenario。
只返回合法 JSON，字段与上一阶段产品方案状态一致：product_name、target_users、user_problem、business_goal、scenarios、constraints、confirmed_facts、candidate_modules、ai_suggestions、assumptions、pending_items、conflicts、questions、changes、readiness_score、ready_for_document。candidate_modules 每项含 name、description、source、priority；questions 每项含 question、why_it_matters、category、options。\n\n""" + BUILD_READINESS_SYSTEM_PROMPT + "\n\n" + PRODUCT_BRIEF_SYSTEM_PROMPT
        payload = {"validated_fact_extraction": checked, "previous_product_state": previous_state, "round_number": round_number}
        try:
            state = _normalize_analysis(_extract_json(_invoke(system_prompt, json.dumps(payload, ensure_ascii=False), 0.18)), round_number)
            state["explicit_facts"] = [f"{x['field']}：{x['value']}" for x in checked["validated_facts"]]
            state["fact_extraction"] = checked
            state = apply_build_readiness(checked, state, previous_state, round_number)
            if state["build_readiness"]["ready"]:
                state["product_brief"] = build_product_brief(checked, state).model_dump()
                return AgentResult(product_brief_text(state["product_brief"]), "langchain", state)
            state["product_brief"] = {}
            return AgentResult(_analysis_text(state), "langchain", state)
        except Exception as exc:
            # Requirement discovery must remain usable when the model wraps JSON
            # in prose, returns truncated output, times out, or changes format.
            # The deterministic proposal consumes only already validated facts.
            state = _fallback_product_proposal(checked, previous_state, round_number)
            state["proposal_recovery"] = {
                "recovered_with_fallback": True,
                "model_error_type": type(exc).__name__,
                "message": "Product Proposal 模型输出无效，已使用确定性方案生成器继续。",
            }
            state["fact_extraction"] = checked
            state = apply_build_readiness(checked, state, previous_state, round_number)
            if state["build_readiness"]["ready"]:
                state["product_brief"] = build_product_brief(checked, state).model_dump()
                return AgentResult(product_brief_text(state["product_brief"]), "local-fallback", state)
            state["product_brief"] = {}
            return AgentResult(_analysis_text(state), "local-fallback", state)
    state = _fallback_product_proposal(checked, previous_state, round_number)
    state["fact_extraction"] = checked
    state = apply_build_readiness(checked, state, previous_state, round_number)
    if state["build_readiness"]["ready"]:
        state["product_brief"] = build_product_brief(checked, state).model_dump()
        return AgentResult(product_brief_text(state["product_brief"]), "local-fallback", state)
    state["product_brief"] = {}
    return AgentResult(_analysis_text(state), "local-fallback", state)


def write_prd(
    prompt: str,
    analysis: str,
    requirement_state: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
) -> AgentResult:
    requirement_state, history = requirement_state or {}, history or []
    if DEEPSEEK_API_KEY:
        content = _invoke(
            """你是资深产品经理和解决方案架构师。只有在产品需求已经完成多轮收敛后才执行本任务。先根据 explicit_facts、confirmed_facts 和已接受的 candidate_modules 生成产品需求定稿，再据此生成技术方案和验收标准。
禁止套用通用认证、数据库、CRUD、管理后台或微服务模板。只有当已确认的用户场景、业务规则或模块确实需要某项技术能力时才引入，并说明“哪条产品需求导致这个技术决策”。如果产品只需要本地单用户交互原型，应明确不引入后端、账户或数据库。
依次包含：产品定义、已确认依据、V0.1范围、非目标、目标用户、核心场景、用户故事、功能需求、业务规则、正常流程、异常与边界、技术范围判断、技术方案、数据与接口（仅在需要时）、权限与安全（仅在需要时）、验收标准、风险与依赖、数据指标、剩余待确认、质量评审。
每项功能需求写触发条件、处理过程、预期结果；每个技术选择写产品依据；验收使用 Given、When、Then；未确认信息保留“AI假设”或“待确认”。不得虚构，不写代码，不使用 Markdown、表格或 README 风格符号。""",
            json.dumps({"original_requirement": prompt, "analysis": analysis, "confirmed_state": requirement_state, "conversation_history": history}, ensure_ascii=False),
            0.2,
        )
        return AgentResult(content, "langchain")
    return AgentResult(_fallback_prd(prompt, requirement_state), "local-fallback")


def _legacy_fallback_prd(prompt: str, state: dict[str, Any]) -> str:
    product = str(state.get("product_name") or prompt.strip()[:48] or "待命名产品")
    users = "、".join(state.get("target_users") or ["待确认的核心使用者"])
    facts = "；".join(state.get("confirmed_facts") or ["用户希望将当前想法转化为可执行产品需求"])
    pending = "；".join(state.get("pending_items") or ["上线范围、业务规则与量化目标仍需最终确认"])
    return f"""需求背景
产品暂定名称为{product}。已确认信息：{facts}。本方案以真实问题和业务闭环为中心，不预设只交付前端 Demo。

产品目标
让{users}完成从进入系统、执行核心任务到获得明确结果的完整流程。成功指标由业务方确认。

非目标
未确认的扩展能力、虚构的第三方数据、替用户作出的高风险业务决策不纳入本期。

目标用户
{users}。使用频率、设备环境和组织关系待确认。

用户痛点
现有替代流程尚未获得充分事实支持。AI假设：当前流程存在信息分散、重复操作或结果不可追踪中的至少一种，须由用户确认。

核心场景
用户在明确身份和权限后进入产品，发起核心业务对象，系统校验并持久化数据，用户查看结果并追踪状态。

用户故事
作为核心使用者，我希望完成关键任务并看到明确结果，以便确认任务是否成功。
作为管理角色，我希望按权限管理业务数据，以便保证数据边界和业务规则得到执行。

功能需求
身份进入：触发条件是访问受保护功能；处理过程是校验身份、加载权限与用户数据；预期结果是用户只操作有权访问的内容。
核心对象创建：触发条件是提交有效表单；处理过程是前端校验、后端复验、数据库写入并返回唯一标识；预期结果是创建结果立即可见且刷新后仍存在。
查询与更新：触发条件是打开列表或修改记录；处理过程是后端依据身份与条件读写数据；预期结果是显示最新状态且不同用户数据隔离。
异常反馈：触发条件是输入无效、网络失败或权限不足；处理过程是保留可恢复输入并返回明确错误；预期结果是用户知道原因和下一步操作。

非功能需求
关键页面适配桌面与移动屏幕；操作具备加载、成功、空状态和失败反馈；敏感信息不得写入客户端日志；性能、容量和恢复目标待确认。

业务规则
所有数据操作在服务端校验身份与资源归属。幂等、状态流转、删除与恢复规则待确认。

信息架构与前端交互
前端包含身份入口、核心工作区、对象列表或详情、创建编辑入口和反馈状态。提交期间阻止重复操作，失败时保留输入。

后端服务与接口
后端负责认证、授权、业务规则、数据读写和错误响应。接口覆盖身份状态、核心对象的创建、查询、更新和必要的删除或归档。

数据模型与持久化
基础实体包含用户、角色或权限关系、核心业务对象和必要的状态记录。用户数据包含所有者标识；备份、保留和迁移策略待技术评审。

角色权限与安全
受保护接口要求认证，资源按用户或组织隔离，密码或令牌不明文存储。个人信息、支付与行业合规范围待确认。

正常流程
用户完成身份验证，提交有效业务信息，后端校验保存，前端显示成功，刷新后仍可查看。

异常流程
身份失效时阻止写入并引导认证。输入无效时指出字段且不丢失其他内容。服务失败时不误报成功并允许安全重试。

边界条件
空数据有明确引导；超长输入前后端限制一致；重复点击不产生不可识别的重复记录；用户不能修改请求标识访问他人数据。

验收标准
Given 用户已登录且输入有效，When 提交核心表单，Then 系统创建记录并在刷新后继续展示。
Given 用户未登录或令牌失效，When 调用受保护接口，Then 系统拒绝请求且不写入数据。
Given 用户甲与用户乙各自有数据，When 用户乙访问用户甲的数据，Then 系统拒绝且数据不变。
Given 后端暂时不可用，When 用户提交，Then 页面保留输入、显示可恢复错误且不误报成功。

优先级
最高优先级是身份与数据隔离、核心业务闭环、持久化和异常反馈。管理能力、统计和集成顺序待确认。

风险与依赖
业务规则、角色权限、数据来源和成功指标尚未全部确认，可能导致范围变化。外部系统需确认接口权限与测试环境。

数据指标
从核心流程完成率、提交成功率、异常率、任务耗时和留存中选择与业务目标相关的指标；目标值不得由 AI 虚构。

待确认问题
{pending}。

本轮变化
需求范围从默认单页 Demo 调整为依据真实需求识别前端、后端、数据、权限与依赖。原因是避免在业务目标和系统边界未明确时过早限制实现形式。

质量评审
问题所在位置：目标用户、业务规则与数据指标仍有待确认项。为什么是问题：它们直接影响权限、接口、数据库和验收口径。可能影响：范围返工、数据隔离错误或无法验收。建议修改：进入构建前确认剩余问题，并把答案转为已确认事实和 Given-When-Then 标准。""".strip()


def _fallback_prd(prompt: str, state: dict[str, Any]) -> str:
    product = str(state.get("product_name") or prompt.strip()[:48] or "待命名产品")
    users = "、".join(state.get("target_users") or ["待确认的核心用户"])
    explicit = state.get("explicit_facts") or [prompt.strip()]
    confirmed = state.get("confirmed_facts") or []
    modules = [x for x in state.get("candidate_modules") or [] if isinstance(x, dict) and x.get("name")]
    if not modules:
        modules = [{"name": "核心任务入口", "description": "完成用户提出的主要任务", "source": "AI建议", "priority": "V0.1候选"}]
    accepted = [
        x for x in modules
        if x.get("priority") not in ("后置", "删除")
        and (x.get("source") == "用户明确" or x.get("priority") in ("V0.1已确认", "已修正"))
    ]
    if not accepted:
        accepted = [{"name": "待重新定义的核心任务", "description": "用户已移除现有候选模块，需要重新确认 V0.1 闭环", "source": "AI建议", "priority": "待确认"}]
    module_names = [str(x["name"]) for x in accepted]
    module_scope = "\n".join(
        f"{x['name']}：{x.get('description', '')}。来源：{x.get('source', 'AI建议')}。"
        for x in accepted
    )
    functional = "\n".join(
        f"{x['name']}：触发条件是用户进入或发起与“{x['name']}”相关的核心任务；处理过程是依据已确认业务规则完成{x.get('description', '对应操作')}；预期结果是用户获得明确、可理解且可继续行动的结果。"
        for x in accepted
    )
    acceptance = "\n".join(
        f"Given 用户处于已确认的核心场景，When 用户完成“{x['name']}”的主要操作，Then 系统呈现与“{x.get('description', x['name'])}”一致的结果和下一步反馈。"
        for x in accepted[:4]
    )
    evidence_blob = json.dumps(
        {"prompt": prompt, "explicit": explicit, "confirmed": confirmed, "accepted_modules": accepted},
        ensure_ascii=False,
    )
    needs_auth = any(word in evidence_blob for word in ("登录", "账号", "角色", "权限", "多人", "团队", "用户隔离"))
    needs_persistence = any(word in evidence_blob for word in ("保存", "记录", "历史", "进度", "同步", "数据库", "跨设备", "提醒"))
    needs_backend = needs_auth or needs_persistence or any(word in evidence_blob for word in ("后端", "接口", "第三方", "审批", "支付"))
    technology_lines = ["前端：围绕已确认的 V0.1 模块组织最短主流程，并为关键操作提供即时反馈。产品依据是需要用可交互界面验证核心闭环。"]
    if needs_backend:
        technology_lines.append("后端：提供由已确认业务规则驱动的服务接口，不预先生成与产品无关的通用 CRUD。产品依据是需求中存在跨会话数据、多人规则或外部协作。")
    else:
        technology_lines.append("后端：V0.1 暂不引入。当前已确认产品需求可以通过单用户交互原型验证，没有证据要求服务端能力。")
    if needs_persistence:
        technology_lines.append("数据：只持久化支撑核心场景的业务对象和必要状态。产品依据是需求包含记录、历史、进度、提醒或跨会话延续。")
    else:
        technology_lines.append("数据：V0.1 仅保留当前会话状态，不预设数据库。若用户确认需要刷新后保留、跨设备或多人共享，再补充数据模型。")
    if needs_auth:
        technology_lines.append("身份与权限：按已确认角色定义最小权限边界。产品依据是需求明确包含登录、角色、多人协作或数据隔离。")
    else:
        technology_lines.append("身份与权限：V0.1 不引入登录。当前需求没有明确的角色隔离依据。")
    technical = "\n".join(technology_lines)
    facts_text = "\n".join(f"用户明确：{x}" for x in explicit)
    if confirmed:
        facts_text += "\n" + "\n".join(f"多轮确认：{x}" for x in confirmed)
    suggestions = state.get("ai_suggestions") or []
    suggestion_text = "\n".join(
        f"AI建议：{x.get('suggestion')}。理由：{x.get('rationale')}。" for x in suggestions if isinstance(x, dict)
    ) or "本轮没有新增 AI 建议。"
    pending = "；".join(state.get("pending_items") or ["没有阻塞 V0.1 的关键分歧"])
    return f"""产品定义
{product} 服务于{users}，重点不是堆叠功能，而是围绕用户提出的问题形成一条可验证的核心任务闭环。

已确认依据
{facts_text}

V0.1范围
{module_scope}

AI建议与假设
{suggestion_text}
AI假设：未标记为“用户明确”的模块仍可删除或后置，不作为用户事实。

非目标
不引入未被用户确认、且无法直接支撑核心任务的通用后台、账户体系、数据库、统计看板或扩展模块。

目标用户
{users}。

核心场景
用户进入产品后，围绕“{' → '.join(module_names)}”完成一次最短主流程，并获得明确结果。

用户故事
作为{users}，我希望通过{'、'.join(module_names)}完成核心任务，以便得到可判断、可继续行动的结果。

功能需求
{functional}

业务规则
仅实现澄清过程中已经确认的规则。任何涉及谁能操作、状态如何变化、何时提醒或结果如何确认的规则，不得由技术模板自动补全。

正常流程
用户进入核心入口，按 V0.1 模块顺序完成必要操作，系统反馈结果和下一步。

异常与边界
输入不足时指出缺少的信息；操作无法完成时保留可恢复内容；候选模块没有真实数据时展示与产品场景一致的空状态；不展示虚假成功。

技术范围判断
是否引入后端、数据库和身份系统由已确认产品需求决定，而不是默认配置。本次判断结果如下。

技术方案
{technical}

验收标准
{acceptance}
Given 用户尚未提供完成核心任务所需的信息，When 用户尝试继续，Then 系统指出具体缺口且不虚构处理结果。

风险与依赖
候选模块如果尚未经过逐项接受或删除，可能造成 V0.1 范围漂移。外部数据和技术依赖只有在用户明确确认后才进入实现范围。

数据指标
优先衡量核心任务完成率、完成时长和中断位置。指标目标值必须由用户或真实业务数据确认。

剩余待确认
{pending}。

质量评审
问题所在位置：仍标记为 AI 建议或待确认的模块。为什么是问题：它们不能等同于用户需求。可能影响：实现了可运行但不解决真实问题的功能。建议修改：在构建前逐项确认 V0.1 保留、删除和后置模块，并把关键业务分歧写成明确规则。""".strip()


def build_demo(prompt: str, prd: str) -> AgentResult:
    if DEEPSEEK_API_KEY:
        raw = _invoke(
            """你是高级前端工程师 Agent。根据确认的需求方案生成可运行、视觉现代的单文件 Web 交互原型，用于验证核心流程。只输出完整 HTML，从 <!doctype html> 开始，不要 Markdown 或解释。CSS 与 JavaScript 全部内联，不使用外部包或网络请求。至少实现一个真实交互，并提供空、成功或错误反馈。不要访问父窗口、Cookie，不使用 eval。后端和数据库只能表现为明确的原型状态，不能假装真实服务已经实现。""",
            f"原始需求：\n{prompt}\n\n已确认需求方案：\n{prd}",
            0.4,
        )
        code = _extract_html(raw)
        if code:
            return AgentResult(code, "langchain")
    return AgentResult(_fallback_demo(prompt), "local-fallback")


def _extract_html(raw: str) -> str | None:
    cleaned = re.sub(r"^```(?:html)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    start = cleaned.lower().find("<!doctype html")
    if start < 0:
        start = cleaned.lower().find("<html")
    if start < 0 or "<script" not in cleaned.lower() or "</html>" not in cleaned.lower():
        return None
    return cleaned[start:]


def _fallback_demo(prompt: str) -> str:
    title = html.escape(prompt.strip().split("\n", 1)[0][:70] or "已确认需求应用")
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>
*{{box-sizing:border-box}}body{{margin:0;font-family:Inter,system-ui,sans-serif;background:#f4f6fb;color:#172033}}button,input,textarea{{font:inherit}}.shell{{max-width:1100px;margin:auto;padding:32px 22px}}header{{display:flex;justify-content:space-between;align-items:center}}.brand{{font-weight:800}}.brand i{{color:#7257e8;font-style:normal}}.badge{{padding:6px 10px;border-radius:20px;background:#e9e5ff;color:#5940c7;font-size:12px}}h1{{font-size:clamp(30px,5vw,50px);letter-spacing:-.04em;margin:50px 0 10px}}.sub{{color:#697188;line-height:1.65}}.stats{{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:28px 0}}.stat,.panel{{background:#fff;border:1px solid #dfe3ec;border-radius:16px}}.stat{{padding:18px}}.stat small{{color:#7c8496}}.stat strong{{display:block;font-size:28px;margin-top:7px}}.grid{{display:grid;grid-template-columns:340px 1fr;gap:14px}}.panel{{padding:20px}}label{{display:block;font-size:12px;color:#70788a;margin:11px 0 6px}}input,textarea{{width:100%;padding:11px;border:1px solid #d7dce7;border-radius:9px}}textarea{{min-height:80px}}.primary{{width:100%;border:0;border-radius:9px;background:#7257e8;color:#fff;padding:11px;margin-top:13px;font-weight:700}}#list{{display:grid;gap:9px}}.item{{display:flex;align-items:center;gap:11px;padding:13px;border:1px solid #e3e6ed;border-radius:11px}}.item.done strong{{text-decoration:line-through;color:#8a91a1}}.check{{width:23px;height:23px;border:1px solid #bbc2d0;border-radius:7px;background:white}}.done .check{{background:#39b980;color:white}}.copy{{flex:1}}.copy strong,.copy span{{display:block}}.copy span{{font-size:12px;color:#828a9a;margin-top:4px}}.delete{{border:0;background:transparent;color:#9aa1ae}}.empty{{padding:50px;text-align:center;color:#8b92a1;border:1px dashed #d8dce5;border-radius:11px}}.toast{{position:fixed;right:20px;bottom:20px;padding:10px 14px;background:#172033;color:white;border-radius:9px;opacity:0;transform:translateY(8px);transition:.2s}}.toast.show{{opacity:1;transform:none}}@media(max-width:720px){{.grid,.stats{{grid-template-columns:1fr}}}}
</style></head><body><main class="shell"><header><div class="brand"><i>◆</i> ATOMS PROTOTYPE</div><span class="badge">已确认需求</span></header><h1>{title}</h1><p class="sub">这是用于验证核心流程的可运行交互原型。新增、完成和删除会立即更新页面状态。</p><section class="stats"><div class="stat"><small>全部记录</small><strong id="total">0</strong></div><div class="stat"><small>已完成</small><strong id="done">0</strong></div><div class="stat"><small>完成率</small><strong id="rate">0%</strong></div></section><section class="grid"><form class="panel" id="form"><h2>创建记录</h2><label>标题<input id="title" maxlength="60" required></label><label>说明<textarea id="description" maxlength="180"></textarea></label><button class="primary">添加记录</button></form><div class="panel"><h2>业务记录</h2><div id="list"></div></div></section></main><div class="toast" id="toast"></div><script>
const state=[{{id:1,title:'验证核心流程',description:'确认主要操作能够完整闭环',done:true}},{{id:2,title:'补充异常场景',description:'验证失败反馈和空状态',done:false}}];const list=document.querySelector('#list');function esc(s){{const d=document.createElement('div');d.textContent=s;return d.innerHTML}}function render(){{list.innerHTML=state.length?state.map(x=>`<article class="item ${{x.done?'done':''}}"><button class="check" data-action="toggle" data-id="${{x.id}}">${{x.done?'✓':''}}</button><div class="copy"><strong>${{esc(x.title)}}</strong><span>${{esc(x.description||'暂无说明')}}</span></div><button class="delete" data-action="delete" data-id="${{x.id}}">×</button></article>`).join(''):'<div class="empty">暂无记录</div>';document.querySelector('#total').textContent=state.length;const n=state.filter(x=>x.done).length;document.querySelector('#done').textContent=n;document.querySelector('#rate').textContent=state.length?Math.round(n/state.length*100)+'%':'0%'}}function toast(t){{const e=document.querySelector('#toast');e.textContent=t;e.classList.add('show');setTimeout(()=>e.classList.remove('show'),1300)}}document.querySelector('#form').addEventListener('submit',e=>{{e.preventDefault();const t=document.querySelector('#title'),d=document.querySelector('#description');state.unshift({{id:Date.now(),title:t.value.trim(),description:d.value.trim(),done:false}});e.target.reset();render();toast('记录已添加')}});list.addEventListener('click',e=>{{const b=e.target.closest('button');if(!b)return;const id=Number(b.dataset.id),i=state.findIndex(x=>x.id===id);if(i<0)return;if(b.dataset.action==='toggle'){{state[i].done=!state[i].done;toast(state[i].done?'已完成':'已恢复')}}else{{state.splice(i,1);toast('记录已删除')}}render()}});render();
</script></body></html>'''
