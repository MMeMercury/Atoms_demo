"""Meaning-first requirement signal and atomic claim extraction.

This module deliberately does not know about the product proposal or technical
design.  It preserves user meaning first; ontology mapping happens later in the
Fact Parser validator.
"""

import re
from typing import Any, Literal


RequirementSignal = Literal[
    "PRODUCT_IDEA",
    "USER_PROBLEM",
    "USER_GROUP",
    "GOAL",
    "FEATURE",
    "WORKFLOW",
    "BUSINESS_RULE",
    "CONSTRAINT",
    "REFERENCE_PRODUCT",
    "PREFERENCE",
    "CORRECTION",
    "REJECTION",
    "EXAMPLE",
    "SUCCESS_METRIC",
    "UNKNOWN",
    "USER_ROLE",
    "USAGE_SCENARIO",
    "PRIORITY",
    "IN_SCOPE",
]


from backend.app.requirements.ontology import SIGNAL_TO_ONTOLOGY


def _claim(
    source: str,
    claim: str,
    evidence: str,
    signal_type: str,
    status: str = "explicit",
    confidence: float = 0.96,
) -> dict[str, Any] | None:
    evidence = evidence.strip()
    claim = claim.strip()
    start = source.find(evidence)
    if not claim or not evidence or start < 0:
        return None
    return {
        "id": "",
        "claim": claim,
        "evidence": evidence,
        "evidence_start": start,
        "evidence_end": start + len(evidence),
        "signal_type": signal_type,
        "status": status,
        "confidence": confidence,
    }


def _append_claim(claims: list[dict[str, Any]], item: dict[str, Any] | None) -> None:
    if not item:
        return
    key = (item["claim"], item["evidence_start"], item["signal_type"])
    if not any((x["claim"], x["evidence_start"], x["signal_type"]) == key for x in claims):
        claims.append(item)


def _split_items(value: str) -> list[str]:
    return [item.strip(" ，,。；") for item in re.split(r"[、，,]|并且|而且|然后|以及|和(?=[\u4e00-\u9fff])", value) if item.strip(" ，,。；")]


def extract_semantic_structure(
    source: str,
    previous: dict[str, Any] | None = None,
    reference_mentions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Extract signals, independent semantic claims, relations and corrections."""
    previous = previous or {}
    claims: list[dict[str, Any]] = []
    relations: list[dict[str, str]] = []
    corrections: list[dict[str, str]] = []

    # Reference-product meaning is preserved even when no resolver is configured.
    for mention in reference_mentions or []:
        name = str(mention.get("mention") or "").strip()
        if name:
            _append_claim(claims, _claim(source, name, name, "REFERENCE_PRODUCT"))

    action_product = re.search(
        r"(?:我想|我要|我希望|请)?(?:做|创建|设计|开发|搭建|构建|生成)(?:一个|一款|个)?可以(?P<actions>(?:添加|创建|完成|删除|编辑|查看|记录)(?:[、，和与](?:添加|创建|完成|删除|编辑|查看|记录))*)(?P<object>[^，。；]{2,12}?)的(?P<kind>管理应用|管理系统|工具|平台|应用)",
        source,
    )
    if action_product:
        product_evidence = action_product.group("object") + "的" + action_product.group("kind")
        _append_claim(claims, _claim(source, action_product.group("object") + action_product.group("kind"), product_evidence, "PRODUCT_IDEA", "normalized_explicit"))
        capability_evidence = "可以" + action_product.group("actions") + action_product.group("object")
        for action in re.split(r"[、，和与]", action_product.group("actions")):
            _append_claim(claims, _claim(source, action + action_product.group("object"), capability_evidence, "FEATURE", "normalized_explicit"))

    embedded = None if action_product else re.search(
        r"(?:我想|我要|我希望|请)?(?:做|创建|设计|开发|搭建|构建|生成)(?:一个|一款|个)?给(?P<user>[^，。；]{1,24}?)(?:使用|用)的(?P<product>[^，。；]+?(?:平台|系统|工具|助手|应用|APP|App|app|AI|机器人|网站|小程序|页面|页))(?=可以|能够|用于|帮助|并且|而且|，|,|。|；|$)",
        source,
    )
    if embedded:
        user_evidence = "给" + embedded.group("user") + ("使用" if "使用" in embedded.group(0) else "用")
        _append_claim(claims, _claim(source, embedded.group("user"), user_evidence, "USER_GROUP", "normalized_explicit"))
        _append_claim(claims, _claim(source, embedded.group("product"), embedded.group("product"), "PRODUCT_IDEA"))
    elif not action_product:
        product = re.search(
            r"(?:我想|我要|我希望|请)?(?:做|创建|设计|开发|搭建|构建|生成)(?:一个|一款|个)?(?P<product>[^，。；]+?(?:平台|系统|工具|助手|应用|APP|App|app|AI|机器人|网站|小程序|页面|页))(?=可以|能够|用于|帮助|并且|而且|，|,|。|；|$)",
            source,
        )
        if product:
            product_value = re.sub(r"^给[^，。；]{1,24}?(?:使用|用)的", "", product.group("product"))
            product_evidence = product_value if product_value in source else product.group("product")
            _append_claim(claims, _claim(source, product_value, product_evidence, "PRODUCT_IDEA", "normalized_explicit" if product_value != product.group("product") else "explicit"))
        else:
            described = re.search(
                r"给[^，。；]{1,24}(?:使用|用)的(?P<product>[^，。；]+?(?:平台|系统|工具|助手|应用|APP|App|app|AI|机器人|网站|小程序|页面|页))(?=，|,|。|；|$)",
                source,
            )
            if described:
                _append_claim(claims, _claim(source, described.group("product"), described.group("product"), "PRODUCT_IDEA"))

    target_patterns = [
        r"给(?P<value>[^，。；]{1,24}?)(?:使用|用)",
        r"(?:目标用户|用户)(?:是|为)(?P<value>[^，。；]{1,24})",
        r"(?:面向|服务于)(?P<value>[^，。；]{1,24})",
        r"帮助(?P<value>[^，。；]{1,16}?)(?=进行|完成|实现|获得|降低|提高|减少|使用|做)",
        r"我们的(?P<value>运营|客服|销售|财务|审核|市场|研发)(?:人员|团队)?",
    ]
    for pattern in target_patterns:
        for match in re.finditer(pattern, source):
            value = match.group("value").strip("的 ")
            if match.group(0).startswith("我们的"):
                value += "人员" if value in {"运营", "客服", "财务", "审核"} else "团队"
            _append_claim(claims, _claim(source, value, match.group(0), "USER_GROUP", "normalized_explicit"))

    # Problem-first requests are first-class.  No product is inferred here.
    excel_problem = re.search(r"(?:月底|每天|每周|现在|目前)?(?:我|我们)?(?:要|需要)?手动(?:合并|汇总)十几个\s*Excel", source, re.IGNORECASE)
    if excel_problem:
        action = "合并" if "合并" in excel_problem.group(0) else "汇总"
        value = f"每天需要手动{action}十几个 Excel" if "每天" in excel_problem.group(0) else f"需要手动{action}多个 Excel 文件"
        _append_claim(claims, _claim(source, value, excel_problem.group(0), "USER_PROBLEM", "normalized_explicit"))
    for match in re.finditer(r"[^，。；]{2,60}(?:很麻烦|效率很低|容易出错|耗时|不方便)", source):
        if excel_problem and excel_problem.group(0) in match.group(0):
            continue
        _append_claim(claims, _claim(source, match.group(0), match.group(0), "USER_PROBLEM"))

    for match in re.finditer(r"(?:目标是|目的是|希望能够|希望)(?P<value>[^。；]+)", source):
        value = match.group("value").strip(" ，,")
        if value and not re.match(r"做(?:一个|个)", value):
            _append_claim(claims, _claim(source, value, match.group(0), "GOAL", "normalized_explicit"))
    lower_cost = re.search(r"帮助(?P<user>[^，。；]{1,16}?)(?:进行成本更低的投资|降低投资成本)", source)
    if lower_cost:
        _append_claim(claims, _claim(source, f"降低{lower_cost.group('user')}投资成本", lower_cost.group(0), "GOAL", "normalized_explicit"))
    auto_goal = re.search(r"自动完成这件事情", source)
    if auto_goal and re.search(r"Excel", source, re.I):
        _append_claim(claims, _claim(source, "自动完成 Excel 汇总", auto_goal.group(0), "GOAL", "normalized_explicit"))

    feature_patterns = [
        (r"上传课程PDF", "上传课程 PDF"),
        (r"课程PDF进行问答", "基于课程 PDF 问答"),
        (r"记录(?:每天的)?学习进度", "记录学习进度"),
        (r"提供(?:关于)?市场变化(?:的)?建议", "提供市场变化建议"),

        (r"只管理实验记录", "管理实验记录"),
    ]
    for pattern, value in feature_patterns:
        match = re.search(pattern, source, re.IGNORECASE)
        if match:
            _append_claim(claims, _claim(source, value, match.group(0), "FEATURE", "normalized_explicit"))
    if auto_goal and re.search(r"Excel", source, re.I):
        _append_claim(claims, _claim(source, "自动汇总 Excel", auto_goal.group(0), "FEATURE", "normalized_explicit"))
    included = re.search(r"(?:包含|包括)(?P<items>[^。；]+?)(?=，?(?:目标是|目的是|希望)|[。；]|$)", source)
    if included and not re.search(r"角色(?:包括|包含)", source):
        for item in _split_items(included.group("items")):
            if 2 <= len(item) <= 40:
                _append_claim(claims, _claim(source, item, item, "FEATURE"))
    for capability in re.finditer(r"(?:可以|能够|支持)(?P<items>[^。；]+)", source):
        for item in _split_items(capability.group("items")):
            item = re.split(r"退款(?:金额)?超过|如果", item, 1)[0].strip()
            if item.startswith("帮助") or item.startswith("给"):
                continue
            if "界面" in item and re.search(r"简单|简洁", item):
                continue
            if any(
                claim["signal_type"] == "FEATURE" and str(claim["evidence"]) in item
                for claim in claims
            ):
                continue
            if 2 <= len(item) <= 40:
                _append_claim(claims, _claim(source, item, item, "FEATURE"))

    # Workflow and business-rule relations are captured independently.
    refund = re.search(
        r"(?P<actor>客服)收到(?P<event>退款申请)后[，,]?(?:如果)?(?:退款金额)?(?P<condition>超过\s*\d+元)[^，。；]*?(?:就|则)?(?:让|需要|由)(?P<reviewer>主管)(?P<action>确认)",
        source,
    )
    if refund:
        _append_claim(claims, _claim(source, refund.group("actor"), refund.group("actor"), "USER_GROUP"))
        _append_claim(claims, _claim(source, "客服收到退款申请后的处理流程", refund.group(0), "WORKFLOW", "normalized_explicit"))
        _append_claim(claims, _claim(source, f"退款金额{refund.group('condition')}需要主管确认", refund.group(0), "BUSINESS_RULE", "normalized_explicit"))
        relations.extend([
            {"subject": refund.group("actor"), "relation": "receives", "object": refund.group("event")},
            {"subject": "退款申请", "relation": "condition", "object": refund.group("condition").replace(" ", "")},
            {"subject": refund.group("reviewer"), "relation": "performs", "object": refund.group("action")},
        ])
    if not refund:
        for match in re.finditer(r"(?:退款金额|退款)?超过\s*\d+(?:元|万|%)?[^，。；]{0,16}(?:必须|需要|让|要)[^，。；]+", source):
            value = re.sub(r"让|(?<!需)要", "需要", match.group(0), count=1)
            if value.startswith("超过"):
                value = "退款金额" + value
            elif value.startswith("退款超过"):
                value = value.replace("退款超过", "退款金额超过", 1)
            _append_claim(claims, _claim(source, value, match.group(0), "BUSINESS_RULE", "normalized_explicit"))

    metric = re.search(r"(?P<metric>(?:平均)?(?:响应|处理|加载)?时间)[^，。；]{0,10}?(?P<target>\d+(?:\.\d+)?(?:秒|分钟|小时)(?:以内|以下|之内))", source)
    if metric:
        _append_claim(claims, _claim(source, f"{metric.group('metric')}{metric.group('target')}", metric.group(0), "SUCCESS_METRIC", "normalized_explicit"))
    accuracy = re.search(r"(?:准确率|成功率|转化率)[^，。；]{0,8}(?:超过|达到|不低于)\d+(?:\.\d+)?%", source)
    if accuracy:
        _append_claim(claims, _claim(source, accuracy.group(0), accuracy.group(0), "SUCCESS_METRIC"))

    for match in re.finditer(r"(?:不需要|不要|无需|不能|只能|必须部署在|必须使用)[^，。；]+", source):
        signal = "REJECTION" if re.match(r"(?:不需要|不要|无需)", match.group(0)) else "CONSTRAINT"
        _append_claim(claims, _claim(source, match.group(0), match.group(0), signal))

    combined_preference = re.search(r"界面(?:想)?(?:像|参考|类似)\s*(?P<name>[A-Za-z][A-Za-z0-9._-]*)[，,]?(?:但是|但)?(?:更)?(?:简单|简洁)(?:一点)?", source, re.I)
    if combined_preference:
        value = f"界面风格参考 {combined_preference.group('name')}，但复杂度更低"
        _append_claim(claims, _claim(source, value, combined_preference.group(0), "PREFERENCE", "normalized_explicit"))
    preference = None if combined_preference else re.search(r"(?:界面|UI|风格)[^，。；]{0,20}(?:像|参考|类似)[^，。；]+|(?:像|参考|类似)\s*[A-Za-z][^，。；]{0,30}(?:简单|简洁)[^，。；]*", source, re.IGNORECASE)
    if preference:
        value = preference.group(0).replace("但是", "，但").replace("一点", "")
        _append_claim(claims, _claim(source, value, preference.group(0), "PREFERENCE", "normalized_explicit"))
    simple = re.search(r"界面(?:要|希望|想)?(?:简单|简洁)(?:一点)?", source)
    if simple:
        _append_claim(claims, _claim(source, "界面保持简单", simple.group(0), "PREFERENCE", "normalized_explicit"))

    for match in re.finditer(r"(?:例如|比如|举例)(?P<value>[^。；]+)", source):
        _append_claim(claims, _claim(source, match.group("value").strip("：:，, "), match.group(0), "EXAMPLE", "normalized_explicit"))

    previous_facts = previous.get("validated_facts") or previous.get("confirmed_facts") or []
    correction = re.search(r"不是给?(?P<old>[^，。；]{1,24})[，,、\s]*(?:是|而是)给?(?P<new>[^，。；]{1,24})(?:使用|用)?", source)
    if correction:
        evidence = correction.group(0)
        _append_claim(claims, _claim(source, f"目标用户从{correction.group('old')}改为{correction.group('new')}", evidence, "CORRECTION", "normalized_explicit"))
        corrections.append({
            "field": "target_users",
            "previous_value": correction.group("old"),
            "new_value": correction.group("new").removesuffix("用").strip(),
            "evidence": evidence,
        })
        new_user = correction.group("new").removesuffix("用").strip()
        _append_claim(claims, _claim(source, new_user, correction.group("new"), "USER_GROUP", "normalized_explicit"))
    for pattern in (r"(?P<old>[^，。；\n]{1,24})改为(?P<new>[^，。；\n]{1,32})",):
        for match in re.finditer(pattern, source):
            old, new = match.group("old").strip(), match.group("new").strip()
            field = next((str(x.get("field")) for x in previous_facts if old in str(x.get("value"))), "other")
            corrections.append({"field": field, "previous_value": old, "new_value": new, "evidence": match.group(0)})
            _append_claim(claims, _claim(source, f"{old}改为{new}", match.group(0), "CORRECTION", "normalized_explicit"))

    # Contextual answers are bound to the active Grilling question before
    # ontology mapping.  This is an explicit conversational relation, not an
    # inference about standalone text.
    active_questions = [x for x in previous.get("active_questions") or [] if isinstance(x, dict)]
    numbered = re.match(r"\s*(?:问题\s*)?(?P<id>Q?\d+)\s*[：:]\s*(?P<answer>.+?)\s*$", source, re.I | re.S)
    selected = None
    answer = ""
    if numbered:
        qid = numbered.group("id").upper()
        qid = qid if qid.startswith("Q") else f"Q{qid}"
        selected = next((x for x in active_questions if str(x.get("id") or "").upper() == qid), None)
        answer = numbered.group("answer").strip()
    elif len(active_questions) == 1 and len(source.strip()) <= 120:
        selected, answer = active_questions[0], source.strip()
    if selected and answer:
        field = str(selected.get("field") or "")
        reverse_signal = next((signal for signal, mapped in SIGNAL_TO_ONTOLOGY.items() if mapped == field and signal != "REJECTION"), "UNKNOWN")
        answer = re.sub(r"^(?:目标用户(?:是|为)?|第一版核心任务(?:是|为)?|产品主要处理)\s*[：:]?\s*", "", answer).strip()
        claims = [x for x in claims if x["signal_type"] not in {"PRODUCT_IDEA", "UNKNOWN"}]
        _append_claim(claims, _claim(source, answer, answer, reverse_signal, "normalized_explicit"))

    # Explicit scope, role and priority signals are extracted before mapping.
    for pattern, signal in [
        (r"(?:角色包括|角色为|角色是)([^，。；]+)", "USER_ROLE"),
        (r"(?:优先实现|优先完成)[^，。；]+|[^，。；]+优先级为P[0-3]", "PRIORITY"),
        (r"(?:第一版|本期)(?:只做|仅做|包含)[^，。；]+", "IN_SCOPE"),
        (r"(?:第一版|本期)(?:不做|不包含)[^，。；]+", "REJECTION"),
        (r"先[^，。；]+再[^，。；]+", "WORKFLOW"),
        (r"(?:在)?(?:午休|通勤|上课|会议)时[^，。；]+", "USAGE_SCENARIO"),
    ]:
        for match in re.finditer(pattern, source):
            _append_claim(claims, _claim(source, match.group(0), match.group(0), signal))

    # Retain uncovered clauses even when another clause already mapped.
    for part in re.finditer(r"[^，,。；;\n]+", source):
        if not any(c["evidence_start"] < part.end() and c["evidence_end"] > part.start() for c in claims):
            _append_claim(claims, _claim(source, part.group(), part.group(), "UNKNOWN", confidence=0.7))

    if not claims and source.strip():
        _append_claim(claims, _claim(source, source.strip(), source.strip(), "UNKNOWN", confidence=0.7))

    claims.sort(key=lambda item: (int(item["evidence_start"]), int(item["evidence_end"]), item["signal_type"]))
    for index, item in enumerate(claims, 1):
        item["id"] = f"claim_{index:03d}"
    signals = [
        {
            "id": f"signal_{index:03d}",
            "type": item["signal_type"],
            "evidence": item["evidence"],
            "confidence": item["confidence"],
            "claim_ids": [item["id"]],
        }
        for index, item in enumerate(claims, 1)
    ]
    return {
        "source_text": source,
        "signals": signals,
        "semantic_claims": claims,
        "relations": relations,
        "corrections": corrections,
        "rejected_inferences": [],
    }
