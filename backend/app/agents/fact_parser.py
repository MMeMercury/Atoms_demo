import json
import re
from dataclasses import dataclass
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict, Field

from backend.app.config.settings import DEEPSEEK_API_KEY, DEEPSEEK_BASE_URL, DEEPSEEK_MODEL
from backend.app.agents.reference_resolver import ambiguity_matches_resolved_reference, find_product_reference_mentions
from backend.app.agents.requirement_understanding import SIGNAL_TO_ONTOLOGY, extract_semantic_structure
from backend.app.agents.research_resolver import resolve_references_with_research


from backend.app.requirements.ontology import ONTOLOGY_FIELDS, MAPPING_THRESHOLD, FIELDS

OntologyField = Literal[tuple(sorted(ONTOLOGY_FIELDS))]
FactStatus = Literal["explicit", "normalized_explicit"]

FORBIDDEN_OUTPUT_KEYS = {
    "candidate_modules",
    "ai_suggestions",
    "assumptions",
    "technical_solution",
    "pages",
    "database",
    "api_design",
}


class ValidatedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    field: OntologyField
    value: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=500)
    evidence_start: int = Field(ge=0)
    evidence_end: int = Field(ge=1)
    status: FactStatus
    confidence: float = Field(ge=0, le=1)
    source_claim_ids: list[str] = Field(default_factory=list)


class Ambiguity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expression: str
    reason: str
    branches: list[str] = Field(default_factory=list)


class Correction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field: str
    previous_value: str
    new_value: str
    evidence: str


class ParserTraceStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    stage: Literal["signal_extraction", "decomposition", "reference_resolution", "ontology_mapping", "inference_guard", "missing_analysis", "validation"]
    title: str
    description: str
    fact_ids: list[str]
    evidence: list[str]


class FactExtractionSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_text: str
    validated_facts: list[ValidatedFact]
    confirmed_facts: list[ValidatedFact] = Field(default_factory=list)
    user_facts: list[ValidatedFact] = Field(default_factory=list)
    normalized_facts: list[ValidatedFact] = Field(default_factory=list)
    signals: list[dict[str, Any]] = Field(default_factory=list)
    semantic_claims: list[dict[str, Any]] = Field(default_factory=list)
    unmapped_facts: list[dict[str, Any]] = Field(default_factory=list)
    candidate_assumptions: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, str]] = Field(default_factory=list)
    ambiguities: list[Ambiguity]
    missing_fields: list[str]
    corrections: list[Correction]
    resolved_references: list[dict[str, Any]]
    unresolved_references: list[dict[str, Any]] = Field(default_factory=list)
    research_attempts: list[dict[str, Any]] = Field(default_factory=list)
    rejected_inferences: list[dict[str, str]]
    analysis_trace: list[ParserTraceStep]
    validation: dict[str, Any]


@dataclass(frozen=True)
class FactParserResult:
    extraction: dict[str, Any]
    mode: str


PARSER_SYSTEM_PROMPT = """You are an atomic requirement fact extractor.

Your job is NOT to classify the whole user message into one field.
First decompose the message into the smallest independently verifiable semantic facts.
A single sentence may generate multiple facts and may map to multiple ontology fields. Text already used as evidence for one field may also support another field.
One ontology field may contain multiple independent facts. Never merge a list of capabilities into one large value.

Do not treat semantic normalization as inference. Removing conversational filler, changing voice, nominalizing, using a direct synonym, or resolving an unambiguous reference is allowed. If a meaning is directly entailed by the user's words, it is an explicit fact even when wording is normalized. Mark verbatim or near-verbatim facts as explicit and normalized wording as normalized_explicit.
Only information that introduces new business meaning absent from the original text counts as inference. Never invent product features, user pain points, pages, authentication, databases, APIs, CRUD, or technical architecture.

Every extracted fact must be supported by an exact evidence span from current_text. evidence_start is inclusive and evidence_end is exclusive. The source slice must exactly equal evidence.
Only determine missing fields AFTER atomic decomposition, ontology mapping, and evidence extraction are complete.


Ambiguity is only for expressions whose unresolved meaning would materially change product scope. Do not flag words such as 智能、方便、高效、更好 by themselves.
Corrections are only for explicit changes such as 改为、不是…而是…、删除、取消、调整为.

Parse meaning before mapping ontology. First return requirement signals and
atomic semantic claims. Supported signals: PRODUCT_IDEA, USER_PROBLEM,
USER_GROUP, GOAL, FEATURE, WORKFLOW, BUSINESS_RULE, CONSTRAINT,
REFERENCE_PRODUCT, PREFERENCE, CORRECTION, REJECTION, EXAMPLE, UNKNOWN.
Every semantic_claim contains id, claim, evidence, evidence_start, evidence_end,
signal_type, status and confidence. Preserve information that does not fit the
ontology; never force PREFERENCE, EXAMPLE or UNKNOWN into an unrelated field.
Return only JSON with: source_text, signals, semantic_claims, relations,
corrections, rejected_inferences. Ontology mapping is performed and validated by
a separate deterministic program after your response."""

PARSER_SYSTEM_PROMPT += "\nField boundaries: " + json.dumps(FIELDS, ensure_ascii=False)

PARSER_SYSTEM_PROMPT += """
Additional signals: USER_ROLE (business role), USAGE_SCENARIO (usage context), PRIORITY (named capability importance), IN_SCOPE (version inclusion). WORKFLOW preserves action order. REJECTION means explicit excluded capability. Uncertain classifications must have confidence below 0.8 and will be retained as UNMAPPED.


The input payload may contain resolved_references produced by a separate verified reference resolver.
Do not report a resolved product name as an ambiguity. External reference summaries are context for disambiguation only: never copy capabilities from them into validated_facts unless the user explicitly requested those capabilities in current_text.
"""


def _response_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"]
        return json.dumps(content, ensure_ascii=False)
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content or "")


def _extract_json_object(content: Any) -> dict[str, Any]:
    raw = _response_text(content).strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE)
    if not raw:
        raise ValueError("事实提取器返回了空响应")

    decoder = json.JSONDecoder()
    candidates = [raw]
    candidates.extend(raw[index:] for index, char in enumerate(raw) if char == "{")
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            value, _ = decoder.raw_decode(candidate.lstrip())
        except (json.JSONDecodeError, TypeError) as exc:
            last_error = exc
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("事实提取器未返回有效 JSON 对象") from last_error


def _invoke_parser(payload: dict[str, Any]) -> dict[str, Any]:
    model = ChatOpenAI(
        model=DEEPSEEK_MODEL,
        api_key=DEEPSEEK_API_KEY,
        base_url=DEEPSEEK_BASE_URL,
        temperature=0,
        timeout=90,
        max_retries=1,
    )
    response = model.invoke([
        SystemMessage(content=PARSER_SYSTEM_PROMPT),
        HumanMessage(content=json.dumps(payload, ensure_ascii=False)),
    ])
    return _extract_json_object(response.content)


def _fact(
    source: str,
    field: str,
    value: str,
    evidence: str,
    status: str = "explicit",
    confidence: float = 0.96,
) -> dict[str, Any] | None:
    evidence = evidence.strip()
    value = value.strip()
    start = source.find(evidence)
    if not value or not evidence or start < 0:
        return None
    return {
        "field": field,
        "value": value,
        "evidence": evidence,
        "evidence_start": start,
        "evidence_end": start + len(evidence),
        "status": status,
        "confidence": confidence,
    }


def _append(facts: list[dict[str, Any]], item: dict[str, Any] | None) -> None:
    if not item:
        return
    key = (item["field"], item["value"], item["evidence_start"], item["evidence_end"])
    if not any((x["field"], x["value"], x["evidence_start"], x["evidence_end"]) == key for x in facts):
        facts.append(item)


def _extract_product_and_embedded_user(source: str, facts: list[dict[str, Any]]) -> None:
    action_product = re.search(
        r"(?:(?:我想|我要|我希望)?(?:做|创建|设计|开发|搭建|构建|生成))(?:一个|一款)?可以(?P<actions>(?:添加|创建|完成|删除|编辑|查看|记录)(?:[、，和与](?:添加|创建|完成|删除|编辑|查看|记录))*)(?P<object>[^，。；]{2,12}?)的(?P<kind>管理应用|管理系统|工具|平台|应用)",
        source,
    )
    if action_product:
        evidence = action_product.group("object") + "的" + action_product.group("kind")
        _append(facts, _fact(source, "product_type", action_product.group("object") + action_product.group("kind"), evidence, "normalized_explicit"))
        capability_evidence = "可以" + action_product.group("actions") + action_product.group("object")
        for action in re.split(r"[、，和与]", action_product.group("actions")):
            _append(facts, _fact(source, "explicit_feature", action + action_product.group("object"), capability_evidence, "normalized_explicit"))
        return
    embedded = re.search(
        r"(?:(?:我想|我要|我希望)?(?:做|创建|设计|开发|搭建|构建|生成))(?:一个|一款)?给(?P<user>[^，。；]{1,24}?)(?P<use>使用|用)的(?P<product>[^，。；]+?(?:平台|系统|工具|助手|应用|APP|App|app|AI|机器人|网站|小程序|页面|页))(?=能够|可以|用于|帮助|并且|，|,|。|；|$)",
        source,
    )
    if embedded:
        _append(facts, _fact(source, "target_users", embedded.group("user"), f"给{embedded.group('user')}{embedded.group('use')}", "normalized_explicit"))
        _append(facts, _fact(source, "product_type", embedded.group("product"), embedded.group("product")))
        return
    product = re.search(
        r"(?:(?:我想|我要|我希望)?(?:做|创建|设计|开发|搭建|构建|生成))(?:一个|一款)?(?P<product>[^，。；]+?(?:平台|系统|工具|助手|应用|APP|App|app|AI|机器人|网站|小程序|页面|页))(?=能够|可以|用于|帮助|并且|，|,|。|；|$)",
        source,
    )
    if product:
        _append(facts, _fact(source, "product_type", product.group("product"), product.group("product")))
        return
    described = re.search(
        r"给[^，。；]{1,24}(?:使用|用)的(?P<product>[^，。；]+?(?:平台|系统|工具|助手|应用|APP|App|app|AI|机器人|网站|小程序|页面|页))(?=，|,|。|；|$)",
        source,
    )
    if described:
        _append(facts, _fact(source, "product_type", described.group("product"), described.group("product")))


def _extract_targets(source: str, facts: list[dict[str, Any]]) -> None:
    patterns = [
        r"给(?P<user>[^，。；]{1,24}?)(?:使用|用)",
        r"(?:目标用户|用户)是(?P<user>[^，。；]{1,24})",
        r"(?:面向|服务于)(?P<user>[^，。；]{1,24})",
        r"帮助(?P<user>[^，。；]{1,16}?)(?=进行|完成|实现|获得|降低|提高|减少|使用|做)",
        r"让(?P<user>[^，。；]{1,16}?)(?=使用|可以|能够)",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, source):
            evidence = match.group(0)
            _append(facts, _fact(source, "target_users", match.group("user").strip("的 "), evidence, "normalized_explicit"))
    operations = re.search(r"我们的(?P<user>运营|客服|销售|财务|审核|市场|研发)(?:人员|团队)?", source)
    if operations:
        value = operations.group("user") + ("人员" if operations.group("user") in {"运营", "客服", "财务", "审核"} else "团队")
        _append(facts, _fact(source, "target_users", value, operations.group(0), "normalized_explicit"))


def _extract_goals_and_problems(source: str, facts: list[dict[str, Any]]) -> None:
    lower_cost = re.search(r"帮助(?P<user>[^，。；]{1,16}?)进行成本更低的投资", source)
    if lower_cost:
        _append(facts, _fact(source, "business_goal", f"降低{lower_cost.group('user')}投资成本", lower_cost.group(0), "normalized_explicit"))
    direct_lower_cost = re.search(r"帮助(?P<user>[^，。；]{1,16}?)降低投资成本", source)
    if direct_lower_cost:
        _append(facts, _fact(source, "business_goal", f"降低{direct_lower_cost.group('user')}投资成本", direct_lower_cost.group(0), "normalized_explicit"))

    problem = re.search(r"(?:现在|目前)?每天要?手动汇总十几个Excel", source, re.IGNORECASE)
    if problem:
        _append(facts, _fact(source, "user_problem", "每天需要手动汇总十几个 Excel", problem.group(0), "normalized_explicit"))
    manual = re.search(r"(?:现在|目前)[^，。；]{0,40}(?:全部|主要)?(?:靠人工|手动)[^，。；]*", source)
    if manual and not problem:
        _append(facts, _fact(source, "user_problem", manual.group(0).replace("现在", "").replace("目前", "").strip(), manual.group(0), "normalized_explicit"))

    auto_reference = re.search(r"自动完成这件事情", source)
    if auto_reference and ("Excel" in source or "excel" in source):
        _append(facts, _fact(source, "business_goal", "自动完成 Excel 汇总", auto_reference.group(0), "normalized_explicit"))
        _append(facts, _fact(source, "explicit_feature", "自动汇总 Excel", auto_reference.group(0), "normalized_explicit"))

    for match in re.finditer(r"(?:目标是|目的是|希望能够|希望)(?P<goal>[^。；]+)", source):
        goal = match.group("goal").strip("，, ")
        if "控制在" in goal and re.search(r"\d", goal):
            continue
        if auto_reference and "自动完成这件事情" in match.group(0):
            continue
        _append(facts, _fact(source, "business_goal", goal, match.group(0), "normalized_explicit"))


def _extract_features(source: str, facts: list[dict[str, Any]]) -> None:
    market = re.search(r"提供(?:关于)?市场变化(?:的)?建议", source)
    if market:
        _append(facts, _fact(source, "explicit_feature", "提供市场变化建议", market.group(0), "normalized_explicit"))

    upload = re.search(r"上传课程PDF", source, re.IGNORECASE)
    if upload:
        _append(facts, _fact(source, "explicit_feature", "上传课程 PDF", upload.group(0), "normalized_explicit"))
    pdf_qa = re.search(r"课程PDF进行问答", source, re.IGNORECASE)
    if pdf_qa:
        _append(facts, _fact(source, "explicit_feature", "基于课程 PDF 问答", pdf_qa.group(0), "normalized_explicit"))
    progress = re.search(r"记录(?:每天的)?学习进度", source)
    if progress:
        _append(facts, _fact(source, "explicit_feature", "记录学习进度", progress.group(0), "normalized_explicit"))

    feature_list = re.search(r"(?:(?:平台)?需要|包含)(?P<items>[^。；，]+(?:[、和与][^。；，]+)*)", source)
    if feature_list and not ("必须" in feature_list.group(0) or "只能" in feature_list.group(0)):
        for part in re.split(r"[、，,及和与]|并且|然后", feature_list.group("items")):
            part = part.strip()
            if 2 <= len(part) <= 36:
                _append(facts, _fact(source, "explicit_feature", part, part))
    if not any(fact.get("field") == "explicit_feature" for fact in facts):
        capability = re.search(r"(?:可以|能够|支持)(?P<items>[^。；]+)", source)
        if capability:
            for part in re.split(r"[、，,]|并且|然后", capability.group("items")):
                value = part.strip()
                if 2 <= len(value) <= 36:
                    _append(facts, _fact(source, "explicit_feature", value, value))


def _extract_rules_constraints_metrics_scenarios(source: str, facts: list[dict[str, Any]]) -> None:
    for match in re.finditer(r"[^，。；]{1,30}(?:超过|低于|达到)[^，。；]{1,18}必须[^，。；]+", source):
        _append(facts, _fact(source, "business_rule", match.group(0).strip(), match.group(0).strip()))
    for match in re.finditer(r"(?:退款金额)?超过\d+(?:元|万|%)?必须[^，。；]+", source):
        _append(facts, _fact(source, "business_rule", match.group(0), match.group(0)))

    metric = re.search(r"(?P<metric>(?:平均)?(?:响应|处理|加载)?时间)[^，。；]{0,10}?(?P<target>\d+(?:\.\d+)?(?:秒|分钟|小时)(?:以内|以下|之内))", source)
    if metric:
        _append(facts, _fact(source, "success_metric", f"{metric.group('metric')}{metric.group('target')}", metric.group(0), "normalized_explicit"))
    accuracy = re.search(r"(?:准确率|成功率|转化率)[^，。；]{0,8}(?:超过|达到|不低于)\d+(?:\.\d+)?%", source)
    if accuracy:
        _append(facts, _fact(source, "success_metric", accuracy.group(0), accuracy.group(0)))

    for match in re.finditer(r"(?:不能|只能|必须部署在|必须使用)[^，。；]+", source):
        if "必须转人工" not in match.group(0):
            _append(facts, _fact(source, "constraint", match.group(0), match.group(0)))
    scenario = re.search(r"(?P<context>[^，。；]{2,36})(?:以后|之后|时)让AI[^，。；]+", source, re.IGNORECASE)
    if scenario:
        _append(facts, _fact(source, "usage_scenario", scenario.group("context") + "后的处理场景", scenario.group(0), "normalized_explicit"))


def _fallback_extract(source: str, previous: dict[str, Any]) -> dict[str, Any]:
    reference_context = resolve_references_with_research(source)
    mentions = [
        *reference_context.get("resolved_references", []),
        *reference_context.get("unresolved_references", []),
    ] or find_product_reference_mentions(source)
    return {
        **extract_semantic_structure(source, previous, mentions),
        **reference_context,
    }


def _validate_meaning_first(
    raw: dict[str, Any],
    source: str,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous = previous or {}
    if "resolved_references" in raw or "unresolved_references" in raw:
        reference_context = {
            "resolved_references": list(raw.get("resolved_references") or []),
            "unresolved_references": list(raw.get("unresolved_references") or []),
            "research_attempts": list(raw.get("research_attempts") or []),
        }
    else:
        reference_context = resolve_references_with_research(source)
    mentions = [
        *reference_context["resolved_references"],
        *reference_context["unresolved_references"],
    ] or find_product_reference_mentions(source)
    fallback_structure = extract_semantic_structure(source, previous, mentions)
    semantic_candidates = raw.get("semantic_claims")
    if not isinstance(semantic_candidates, list) or not semantic_candidates:
        semantic_candidates = fallback_structure["semantic_claims"]

    errors: list[str] = []
    claims: list[dict[str, Any]] = []
    assumptions: list[dict[str, Any]] = []
    seen_claims: set[tuple[str, str, str]] = set()
    valid_signals = set(SIGNAL_TO_ONTOLOGY) | {"REFERENCE_PRODUCT", "PREFERENCE", "CORRECTION", "EXAMPLE", "UNKNOWN"}
    for item in semantic_candidates:
        if not isinstance(item, dict):
            errors.append("发现非对象 SemanticClaim")
            continue
        claim = str(item.get("claim") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        signal_type = str(item.get("signal_type") or item.get("signalType") or "UNKNOWN").upper()
        status = str(item.get("status") or ("explicit" if claim == evidence else "normalized_explicit"))
        start = source.find(evidence)
        if not claim:
            errors.append("发现语义为空的 SemanticClaim")
            continue
        if not evidence or start < 0:
            errors.append(f"SemanticClaim 缺少原文证据：{claim[:30]}")
            continue
        if signal_type not in valid_signals:
            signal_type = "UNKNOWN"
        if status not in {"explicit", "normalized_explicit", "inferred"}:
            errors.append(f"不允许的 Claim 状态：{status}")
            continue
        if status == "explicit" and re.sub(r"\s+", "", claim) != re.sub(r"\s+", "", evidence):
            errors.append(f"explicit Claim 改写了原文，应标记 normalized_explicit：{claim[:30]}")
            continue
        protected_terms = ("登录", "认证", "数据库", "API", "接口", "支付", "权限", "管理后台")
        if status == "normalized_explicit" and any(term in claim and term not in evidence for term in protected_terms):
            errors.append(f"疑似将推断误标为 explicit：{claim[:30]}")
            continue
        normalized = {
            "id": "",
            "claim": claim[:500],
            "evidence": evidence[:500],
            "evidence_start": start,
            "evidence_end": start + len(evidence),
            "signal_type": signal_type,
            "status": status,
            "confidence": max(0.0, min(1.0, float(item.get("confidence", 0.96)))),
        }
        key = (claim, evidence, signal_type)
        if key in seen_claims:
            continue
        seen_claims.add(key)
        if status == "inferred":
            assumptions.append({**normalized, "source": "inference"})
        else:
            claims.append(normalized)
    if source.strip() and not claims:
        errors.append("结构合法但语义为空：未保留任何用户表达")
    for part in re.finditer(r"[^，,。；;\n]+", source):
        if not any(c["evidence_start"] < part.end() and c["evidence_end"] > part.start() for c in claims):
            claims.append({"id":"", "claim":part.group(), "evidence":part.group(), "evidence_start":part.start(), "evidence_end":part.end(), "signal_type":"UNKNOWN", "status":"explicit", "confidence":0.7})
    for item in raw.get("candidate_assumptions") or []:
        if isinstance(item, dict) and item.get("status") == "inferred" and item.get("claim"):
            if not any(x.get("claim") == item["claim"] for x in assumptions):
                assumptions.append(dict(item))
    claims.sort(key=lambda x: (x["evidence_start"], x["evidence_end"], x["signal_type"]))
    for index, claim in enumerate(claims, 1):
        claim["id"] = f"claim_{index:03d}"

    # Ontology mapping is intentionally a second pass over already validated
    # claims. Unsupported signals are retained in unmapped_facts.
    mapped_facts: list[dict[str, Any]] = []
    unmapped: list[dict[str, Any]] = []
    seen_facts: set[tuple[str, str]] = set()
    for claim in claims:
        field = SIGNAL_TO_ONTOLOGY.get(claim["signal_type"]) if claim["confidence"] >= MAPPING_THRESHOLD else None
        if not field:
            unmapped.append({
                "id": f"unmapped_{len(unmapped) + 1:03d}",
                "field": "UNMAPPED",
                "claim": claim["claim"],
                "evidence": claim["evidence"],
                "signal_type": claim["signal_type"],
                "status": claim["status"],
                "confidence": claim["confidence"],
                "source_claim_id": claim["id"],
            })
            continue
        value = claim["claim"]
        key = (field, re.sub(r"\s+", "", value).lower())
        if key in seen_facts:
            existing = next((fact for fact in mapped_facts if (fact["field"], re.sub(r"\s+", "", fact["value"]).lower()) == key), None)
            if existing and claim["id"] not in existing["source_claim_ids"]:
                existing["source_claim_ids"].append(claim["id"])
            continue
        seen_facts.add(key)
        mapped_facts.append({
            "id": "",
            "field": field,
            "value": value,
            "evidence": claim["evidence"],
            "evidence_start": claim["evidence_start"],
            "evidence_end": claim["evidence_end"],
            "status": claim["status"],
            "confidence": claim["confidence"],
            "source_claim_ids": [claim["id"]],
        })

    # Backward-compatible direct validator input remains supported, but cannot
    # bypass the semantic checks above.
    legacy_candidates = raw.get("validated_facts") or raw.get("explicit_facts") or []
    if legacy_candidates and raw.get("semantic_claims"):
        supplied = {(x.get("field"), x.get("value"), x.get("evidence")) for x in legacy_candidates if isinstance(x, dict)}
        derived = {(x["field"], x["value"], x["evidence"]) for x in mapped_facts}
        if supplied != derived:
            errors.append("提交的事实与原子语义映射不一致")
    if legacy_candidates and not raw.get("semantic_claims"):
        mapped_facts = []
        seen_facts.clear()
        for item in legacy_candidates:
            if not isinstance(item, dict):
                errors.append("发现非对象事实")
                continue
            field = str(item.get("field") or "")
            value = str(item.get("value") or "").strip()
            evidence = str(item.get("evidence") or "").strip()
            status = str(item.get("status") or ("explicit" if value == evidence else "normalized_explicit"))
            start = source.find(evidence)
            if field not in ONTOLOGY_FIELDS or not value or not evidence or start < 0:
                errors.append(f"事实字段、值或证据无效：{value[:30]}")
                continue
            if status == "inferred":
                assumptions.append({"claim": value, "evidence": evidence, "signal_type": "UNKNOWN", "status": "inferred", "confidence": float(item.get("confidence", 0.6)), "source": "legacy_inference"})
                continue
            if status not in {"explicit", "normalized_explicit"}:
                errors.append(f"不允许的事实状态：{status}")
                continue
            if field == "product_type" and (len(value) > 45 or re.search(r"(?:可以|能够|帮助|并且|同时|希望|目标是|提供关于|成本更低)", value)):
                errors.append("product_type 包含了用户、目标或能力，未完成原子拆分")
                continue
            key = (field, re.sub(r"\s+", "", value).lower())
            if key in seen_facts:
                continue
            seen_facts.add(key)
            matching_claim_ids = [
                claim["id"] for claim in claims
                if SIGNAL_TO_ONTOLOGY.get(claim["signal_type"]) == field
                and claim["evidence"] == evidence
            ]
            mapped_facts.append({
                "id": "", "field": field, "value": value[:500], "evidence": evidence[:500],
                "evidence_start": start, "evidence_end": start + len(evidence), "status": status,
                "confidence": max(0.0, min(1.0, float(item.get("confidence", 0.96)))), "source_claim_ids": matching_claim_ids,
            })

    fields = {fact["field"] for fact in mapped_facts}
    expected = _semantic_expectations(source) if not raw.get("semantic_claims") else set()
    if "workflow" in fields:
        expected.discard("explicit_feature")
    missing_semantic = sorted(expected - fields)
    if missing_semantic:
        errors.append(("检测到复合语义但未完成多字段拆分：" if len(mapped_facts) <= 1 else "明显语义尚未映射：") + "、".join(missing_semantic))
    for index, fact in enumerate(mapped_facts, 1):
        fact["id"] = f"fact_{index:03d}"

    # Problem-only input may yield a product hypothesis, but it is isolated from
    # confirmed facts and must be accepted by the user before mapping.
    if "user_problem" in fields and "product_type" not in fields:
        problem_text = "；".join(fact["value"] for fact in mapped_facts if fact["field"] == "user_problem")
        if re.search(r"Excel|表格", problem_text, re.I):
            assumptions.append({
                "id": f"assumption_{len(assumptions) + 1:03d}",
                "claim": "候选产品方向：Excel 自动汇总工具",
                "signal_type": "PRODUCT_IDEA",
                "status": "inferred",
                "confidence": 0.72,
                "source": "problem_hypothesis",
                "source_claim_ids": [fact["source_claim_ids"][0] for fact in mapped_facts if fact["field"] == "user_problem" and fact["source_claim_ids"]],
            })
    for index, item in enumerate(assumptions, 1):
        item["id"] = item.get("id") or f"assumption_{index:03d}"

    ambiguities = [
        {"expression": str(item.get("mention") or ""), "reason": str(item.get("reason") or "外部引用尚未核验")}
        for item in reference_context["unresolved_references"]
    ]
    if re.search(r"(?:做|建|创建)(?:一个|个)?预约系统", source) and not re.search(r"患者|医生|会议室|场地|服务|门店|课程", source):
        ambiguities.append({"expression": "预约系统", "reason": "可能是医疗、资源或服务预约，会显著改变 BuildSpec。", "branches": ["医疗预约", "资源预约", "服务预约"]})
    if re.search(r"(?:做|建|创建)(?:一个|个)?管理系统", source) and len(mapped_facts) <= 1:
        ambiguities.append({"expression": "管理系统", "reason": "尚未说明管理对象和核心使用者，存在多个显著不同的产品分支。"})

    relations = raw.get("relations") if isinstance(raw.get("relations"), list) else fallback_structure["relations"]
    corrections = raw.get("corrections") if isinstance(raw.get("corrections"), list) else fallback_structure["corrections"]
    corrections = [item for item in corrections if isinstance(item, dict) and str(item.get("evidence") or "") in source]
    signals = [
        {"id": f"signal_{index:03d}", "type": claim["signal_type"], "evidence": claim["evidence"], "confidence": claim["confidence"], "claim_ids": [claim["id"]]}
        for index, claim in enumerate(claims, 1)
    ]
    previous_facts = previous.get("validated_facts") or previous.get("confirmed_facts") or []
    previous_fields = {str(x.get("field")) for x in previous_facts if isinstance(x, dict)}
    missing = sorted(ONTOLOGY_FIELDS - fields - previous_fields)
    covered_claim_ids = {claim_id for fact in mapped_facts for claim_id in fact.get("source_claim_ids", [])} | {item["source_claim_id"] for item in unmapped}
    lost_claims = [claim["id"] for claim in claims if claim["id"] not in covered_claim_ids]
    if lost_claims:
        errors.append("存在未映射且未保留的语义：" + "、".join(lost_claims))

    trace: list[dict[str, Any]] = [
        {"id": "trace_001", "stage": "signal_extraction", "title": "需求信号识别", "description": f"识别出 {len(signals)} 个自然语言需求信号。", "fact_ids": [], "evidence": list(dict.fromkeys(x["evidence"] for x in claims))},
        {"id": "trace_002", "stage": "decomposition", "title": "原子语义拆分", "description": f"形成 {len(claims)} 个独立、可验证的 SemanticClaim。", "fact_ids": [x["id"] for x in mapped_facts], "evidence": list(dict.fromkeys(x["evidence"] for x in claims))},
        {"id": "trace_003", "stage": "ontology_mapping", "title": "Ontology 映射", "description": f"映射 {len(mapped_facts)} 条事实，保留 {len(unmapped)} 条 unmappedFacts。", "fact_ids": [x["id"] for x in mapped_facts], "evidence": []},
    ]
    if reference_context["resolved_references"] or reference_context["unresolved_references"]:
        trace.append({"id": f"trace_{len(trace)+1:03d}", "stage": "reference_resolution", "title": "Research Resolver", "description": f"官方来源核验成功 {len(reference_context['resolved_references'])} 项，未核验 {len(reference_context['unresolved_references'])} 项。", "fact_ids": [], "evidence": [str(x.get("mention") or "") for x in mentions]})
    trace.extend([
        {"id": f"trace_{len(trace)+1:03d}", "stage": "inference_guard", "title": "事实与推断分流", "description": f"confirmedFacts 仅含 explicit / normalized_explicit；{len(assumptions)} 项推断进入 candidateAssumptions。", "fact_ids": [], "evidence": []},
        {"id": f"trace_{len(trace)+2:03d}", "stage": "validation", "title": "语义完整性校验", "description": "证据、拆分、映射和信息保留检查通过。" if not errors else "校验未通过：" + "；".join(errors), "fact_ids": [x["id"] for x in mapped_facts], "evidence": []},
    ])
    return {
        "source_text": source,
        "signals": signals,
        "semantic_claims": claims,
        "validated_facts": mapped_facts,
        "confirmed_facts": list(mapped_facts),
        "user_facts": [f for f in mapped_facts if f["status"] == "explicit"],
        "normalized_facts": [f for f in mapped_facts if f["status"] == "normalized_explicit"],
        "unmapped_facts": unmapped,
        "candidate_assumptions": assumptions,
        "relations": relations,
        "ambiguities": ambiguities,
        "missing_fields": missing,
        "corrections": corrections,
        **reference_context,
        "rejected_inferences": list(raw.get("rejected_inferences") or []),
        "analysis_trace": trace,
        "validation": {
            "passed": not errors,
            "errors": errors,
            "claim_count": len(claims),
            "fact_count": len(mapped_facts),
            "unmapped_count": len(unmapped),
            "validator": "meaning-first-semantic-v3",
        },
    }


def _legacy_fallback_extract(source: str, previous: dict[str, Any]) -> dict[str, Any]:
    facts: list[dict[str, Any]] = []
    _extract_product_and_embedded_user(source, facts)
    _extract_targets(source, facts)
    _extract_goals_and_problems(source, facts)
    _extract_features(source, facts)
    _extract_rules_constraints_metrics_scenarios(source, facts)

    # A short clarification answer such as “独立开发者” has little standalone
    # semantics. Bind it to the active Grilling frontier question instead of
    # forcing the model to infer which requirement field it answers.
    active_questions = [
        item for item in previous.get("active_questions") or []
        if isinstance(item, dict)
    ]
    selected_question: dict[str, Any] | None = None
    answer = ""
    numbered_answer = re.match(
        r"\s*(?:问题\s*)?(?P<id>Q?\d+)\s*[：:]\s*(?P<answer>.+?)\s*$",
        source,
        re.IGNORECASE | re.DOTALL,
    )
    if numbered_answer:
        question_id = numbered_answer.group("id").upper()
        if not question_id.startswith("Q"):
            question_id = f"Q{question_id}"
        selected_question = next(
            (item for item in active_questions if str(item.get("id") or "").upper() == question_id),
            None,
        )
        answer = numbered_answer.group("answer").strip()
    elif len(active_questions) == 1 and 1 <= len(source.strip()) <= 120:
        selected_question = active_questions[0]
        answer = source.strip()

    if selected_question and answer:
        field = str(selected_question.get("field") or "")
        answer = re.sub(
            r"^(?:目标用户(?:是|为)?|第一版核心任务(?:是|为)?|产品主要处理)\s*[：:]?\s*",
            "",
            answer,
        ).strip()
        if field in ONTOLOGY_FIELDS and answer:
            # The active question is the semantic anchor. Remove product-shape
            # matches caused by verbs such as “生成” in a short answer; those
            # matches describe the answer, not a new product request.
            facts = [
                fact for fact in facts
                if str(fact.get("field") or "") not in {"product_name", "product_type"}
            ]
            _append(facts, _fact(source, field, answer, answer, "normalized_explicit"))

    corrections: list[dict[str, str]] = []
    correction_patterns = [
        r"(?P<old>[^，。；\n]{1,24})改为(?P<new>[^，。；\n]{1,32})",
        r"不是(?P<old>[^，。；\n]{1,24})[，,、而是]+(?P<new>[^，。；\n]{1,32})",
    ]
    previous_facts = previous.get("validated_facts") or previous.get("explicit_facts") or []
    for pattern in correction_patterns:
        for match in re.finditer(pattern, source):
            old, new = match.group("old").strip(), match.group("new").strip()
            field = next((str(x.get("field")) for x in previous_facts if old in str(x.get("value"))), "other")
            corrections.append({"field": field, "previous_value": old, "new_value": new, "evidence": match.group(0)})
    for match in re.finditer(r"(?:^|[，。；])(?:请)?(?:删除|取消)(?P<old>[^，。；\n]{1,32})", source):
        old = match.group("old").strip()
        field = next((str(x.get("field")) for x in previous_facts if old in str(x.get("value"))), "other")
        corrections.append({"field": field, "previous_value": old, "new_value": "已删除", "evidence": match.group(0)})

    ambiguities: list[dict[str, str]] = []
    if "管理员" in source and not any(role in source for role in ("平台管理员", "企业管理员", "项目管理员", "系统管理员")):
        ambiguities.append({"expression": "管理员", "reason": "管理员的角色范围会影响产品权限边界，但原文未说明具体类型"})

    return {
        "source_text": source,
        "validated_facts": facts,
        "ambiguities": ambiguities,
        "corrections": corrections,
        "rejected_inferences": [],
    }


def _semantic_expectations(source: str) -> set[str]:
    expected: set[str] = set()
    if re.search(r"(?:给.+?(?:使用|用)|帮助.+?(?:进行|完成|实现)|面向|我们的(?:运营|客服|销售|财务))", source):
        expected.add("target_users")
    if re.search(r"(?:成本更低|降低|提升|提高|减少|目标是|目的是|自动完成)", source):
        expected.add("business_goal")
    if re.search(r"(?:可以|能够|支持|提供|上传|记录|自动完成)", source):
        expected.add("explicit_feature")
    return expected


def validate_extraction(raw: dict[str, Any], source: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
    return _validate_meaning_first(raw, source, previous)


def _legacy_validate_extraction(raw: dict[str, Any], source: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
    previous = previous or {}
    resolved_references = resolve_references_with_research(source)["resolved_references"]
    errors: list[str] = []
    rejected: list[dict[str, str]] = [
        {"value": str(x.get("value", "")), "reason": str(x.get("reason", ""))}
        for x in raw.get("rejected_inferences") or [] if isinstance(x, dict)
    ]
    forbidden = sorted(FORBIDDEN_OUTPUT_KEYS.intersection(raw.keys()))
    if forbidden:
        errors.append(f"解析器越权输出字段：{'、'.join(forbidden)}")

    candidates = raw.get("validated_facts") or raw.get("explicit_facts") or []
    facts: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        if not isinstance(item, dict):
            errors.append("发现非对象事实")
            continue
        field = str(item.get("field") or "")
        value = str(item.get("value") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        status = str(item.get("status") or ("explicit" if value == evidence else "normalized_explicit"))
        if field not in ONTOLOGY_FIELDS:
            errors.append(f"未知事实字段：{field}")
            continue
        if not value:
            errors.append("事实值为空")
            continue
        start = source.find(evidence)
        if not evidence or start < 0:
            errors.append(f"事实缺少原文证据：{value[:30]}")
            rejected.append({"value": value[:500], "reason": "evidence 不存在于原文"})
            continue
        expected_start = item.get("evidence_start")
        expected_end = item.get("evidence_end")
        if expected_start is not None and (int(expected_start) != start or int(expected_end or -1) != start + len(evidence)):
            errors.append(f"证据位置错误：{value[:30]}")
            continue
        if status not in {"explicit", "normalized_explicit"}:
            errors.append(f"不允许的事实状态：{status}")
            continue
        if field == "product_type" and (
            len(value) > 45
            or re.search(r"(?:可以|能够|帮助|并且|同时|希望|目标是|提供关于|成本更低)", value)
        ):
            errors.append("product_type 包含了用户、目标或能力，未完成原子拆分")
            continue
        key = (field, re.sub(r"\s+", "", value).lower())
        if key in seen:
            continue
        seen.add(key)
        facts.append({
            "id": "",
            "field": field,
            "value": value[:500],
            "evidence": evidence[:500],
            "evidence_start": start,
            "evidence_end": start + len(evidence),
            "status": status,
            "confidence": max(0.0, min(1.0, float(item.get("confidence", 0.96)))),
        })

    fields = {fact["field"] for fact in facts}
    expected = _semantic_expectations(source)
    if "workflow" in fields:
        expected.discard("explicit_feature")
    missing_semantic = sorted(expected - fields)
    if len(facts) <= 1 and missing_semantic:
        errors.append(f"检测到复合语义但未完成多字段拆分：{'、'.join(missing_semantic)}")
    elif missing_semantic:
        errors.append(f"明显语义尚未映射：{'、'.join(missing_semantic)}")

    for index, fact in enumerate(facts, 1):
        fact["id"] = f"fact_{index:03d}"

    ambiguities: list[dict[str, str]] = []
    for item in raw.get("ambiguities") or []:
        if not isinstance(item, dict):
            continue
        expression, reason = str(item.get("expression") or "").strip(), str(item.get("reason") or "").strip()
        if expression and expression in source and reason and not ambiguity_matches_resolved_reference(expression, resolved_references):
            ambiguities.append({"expression": expression[:200], "reason": reason[:500]})

    corrections: list[dict[str, str]] = []
    for item in raw.get("corrections") or []:
        if not isinstance(item, dict):
            continue
        evidence = str(item.get("evidence") or "").strip()
        if evidence and evidence in source:
            corrections.append({
                "field": str(item.get("field") or "other")[:50],
                "previous_value": str(item.get("previous_value") or "")[:500],
                "new_value": str(item.get("new_value") or "")[:500],
                "evidence": evidence[:500],
            })

    previous_facts = previous.get("validated_facts") or previous.get("explicit_facts") or []
    previous_fields = {str(x.get("field")) for x in previous_facts if isinstance(x, dict)}
    missing = sorted(ONTOLOGY_FIELDS - fields - previous_fields)
    analysis_trace: list[dict[str, Any]] = [{
        "id": "trace_001",
        "stage": "decomposition",
        "title": "原子语义拆分",
        "description": f"从本轮原文识别出 {len(facts)} 个可独立验证且具有原文证据的事实。",
        "fact_ids": [fact["id"] for fact in facts],
        "evidence": list(dict.fromkeys(fact["evidence"] for fact in facts)),
    }]
    if resolved_references:
        analysis_trace.append({
            "id": f"trace_{len(analysis_trace) + 1:03d}",
            "stage": "reference_resolution",
            "title": "外部产品引用消歧",
            "description": "已通过独立的可信产品目录识别：" + "、".join(
                f"{item['mention']} = {item['category']}" for item in resolved_references
            ) + "。外部资料只用于确认指代，不会自动写入用户事实。",
            "fact_ids": [],
            "evidence": [item["mention"] for item in resolved_references],
        })
    for fact in facts:
        normalized = fact["status"] == "normalized_explicit"
        description = f"将证据映射为 {fact['field']} = {fact['value']}。"
        if normalized:
            description += "输出做了不增加业务含义的语义规范化。"
        analysis_trace.append({
            "id": f"trace_{len(analysis_trace) + 1:03d}",
            "stage": "ontology_mapping",
            "title": f"映射到 {fact['field']}",
            "description": description,
            "fact_ids": [fact["id"]],
            "evidence": [fact["evidence"]],
        })
    analysis_trace.append({
        "id": f"trace_{len(analysis_trace) + 1:03d}",
        "stage": "inference_guard",
        "title": "推断边界检查",
        "description": f"拒绝了 {len(rejected)} 项缺少原文依据的候选信息。" if rejected else "未将原文未表达的功能、页面或技术方案写入事实。",
        "fact_ids": [],
        "evidence": [],
    })
    analysis_trace.append({
        "id": f"trace_{len(analysis_trace) + 1:03d}",
        "stage": "missing_analysis",
        "title": "缺失字段计算",
        "description": "完成拆分和映射后，仍未获得证据的字段：" + ("、".join(missing) if missing else "无"),
        "fact_ids": [],
        "evidence": [],
    })
    analysis_trace.append({
        "id": f"trace_{len(analysis_trace) + 1:03d}",
        "stage": "validation",
        "title": "确定性校验",
        "description": "全部事实已通过证据区间、ontology、去重和复合语义检查。" if not errors else "校验未通过：" + "；".join(errors),
        "fact_ids": [fact["id"] for fact in facts],
        "evidence": [],
    })
    result = {
        "source_text": source,
        "validated_facts": facts,
        "ambiguities": ambiguities,
        "missing_fields": missing,
        "corrections": corrections,
        "resolved_references": resolved_references,
        "rejected_inferences": rejected,
        "analysis_trace": analysis_trace,
        "validation": {
            "passed": not errors,
            "errors": errors,
            "fact_count": len(facts),
            "validator": "deterministic-semantic-v2",
        },
    }
    if not errors:
        FactExtractionSchema.model_validate(result)
    return result


def extract_requirement_facts(source: str, previous: dict[str, Any] | None = None) -> FactParserResult:
    previous = previous or {}
    reference_context = resolve_references_with_research(source)
    mode = "local-fallback"
    model_error_type = ""
    if DEEPSEEK_API_KEY:
        try:
            raw = _invoke_parser({
                "current_text": source,
                "previous_extraction": previous,
                **reference_context,
            })
            raw = {**raw, **reference_context}
            mode = "langchain"
        except Exception as exc:
            raw = _fallback_extract(source, previous)
            model_error_type = type(exc).__name__
    else:
        raw = _fallback_extract(source, previous)
    validated = validate_extraction(raw, source, previous)
    if model_error_type:
        validated["validation"]["recovered_with_fallback"] = True
        validated["validation"]["model_error_type"] = model_error_type
    if not validated["validation"]["passed"]:
        fallback = validate_extraction(_fallback_extract(source, previous), source, previous)
        if fallback["validation"]["passed"]:
            fallback["validation"]["recovered_with_fallback"] = True
            fallback["validation"]["model_errors"] = validated["validation"]["errors"]
            validated = fallback
            mode = "local-fallback"
    return FactParserResult(extraction=validated, mode=mode)
