import re
from typing import Any


KNOWN_PRODUCT_REFERENCES: dict[str, dict[str, str]] = {
    "atoms": {
        "canonical_name": "Atoms",
        "category": "AI Agent 应用生成与发布平台",
        "summary": "通过多智能体协作完成产品规划、全栈应用生成、预览、修改与发布。",
        "source_url": "https://atoms.dev/ai-agents",
        "source_label": "Atoms 官方网站",
    },
}


REFERENCE_PATTERNS = (
    r"(?:类似|像|参考|对标|仿照)\s*[“\"']?(?P<name>[A-Za-z][A-Za-z0-9 ._-]{1,40}?)[”\"']?\s*(?:的|一样的|这样)?(?:产品|平台|应用|工具|网站|系统)?(?=[，。；,]|$)",
    r"[“\"']?(?P<name>[A-Za-z][A-Za-z0-9 ._-]{1,40}?)[”\"']?\s*(?:类似的|风格的)(?:产品|平台|应用|工具|网站|系统)",
    r"(?:类似|像|参考|对标|仿照)\s*[“\"']?(?P<name>[A-Za-z][A-Za-z0-9._-]{1,40})[”\"']?\s*(?:的)?(?:东西|产品|风格)",
)


def _normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def find_product_reference_mentions(source: str) -> list[dict[str, Any]]:
    mentions: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for pattern in REFERENCE_PATTERNS:
        for match in re.finditer(pattern, source, re.IGNORECASE):
            raw_name = match.group("name").strip()
            start, end = match.span("name")
            if (start, end) in seen:
                continue
            seen.add((start, end))
            mentions.append({
                "mention": source[start:end],
                "mention_start": start,
                "mention_end": end,
                "normalized_name": _normalize_name(raw_name),
            })
    return mentions


def resolve_product_references(source: str) -> list[dict[str, Any]]:
    resolved: list[dict[str, Any]] = []
    for mention in find_product_reference_mentions(source):
        item = KNOWN_PRODUCT_REFERENCES.get(str(mention.get("normalized_name") or ""))
        if item:
            resolved.append({
                "mention": mention["mention"],
                "mention_start": mention["mention_start"],
                "mention_end": mention["mention_end"],
                **item,
                "resolution": "verified_catalog",
                "verification_status": "verified_official",
                "official_source_count": 1,
            })
    return resolved


def ambiguity_matches_resolved_reference(expression: str, references: list[dict[str, Any]]) -> bool:
    normalized = _normalize_name(expression)
    if not normalized:
        return False
    return any(
        normalized in {_normalize_name(str(item.get("mention", ""))), _normalize_name(str(item.get("canonical_name", "")))}
        for item in references
    )
