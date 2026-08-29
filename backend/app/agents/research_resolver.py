"""Independent web research for ambiguous reference products.

Search snippets are never requirement facts.  A reference is marked verified
only when a deterministic check finds at least one plausible official domain.
Otherwise the unresolved reference is returned to the clarification gate.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from backend.app.agents.reference_resolver import find_product_reference_mentions, resolve_product_references
from backend.app.config.settings import (
    BING_SEARCH_API_KEY,
    BING_SEARCH_ENDPOINT,
    RESEARCH_PROVIDER,
    RESEARCH_TIMEOUT_SECONDS,
    SERPER_API_KEY,
    TAVILY_API_KEY,
)


UNTRUSTED_DOMAINS = {
    "wikipedia.org", "linkedin.com", "facebook.com", "instagram.com", "x.com",
    "twitter.com", "youtube.com", "reddit.com", "medium.com", "crunchbase.com",
    "producthunt.com", "g2.com", "capterra.com", "github.com", "apps.apple.com",
    "play.google.com",
}


def _request_json(url: str, *, headers: dict[str, str], payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
    with urllib.request.urlopen(request, timeout=RESEARCH_TIMEOUT_SECONDS) as response:
        value = json.loads(response.read().decode("utf-8"))
    return value if isinstance(value, dict) else {}


def _tavily_search(query: str) -> list[dict[str, str]]:
    data = _request_json(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {TAVILY_API_KEY}", "Content-Type": "application/json"},
        payload={
            "query": query,
            "search_depth": "basic",
            "max_results": 6,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            "safe_search": True,
        },
    )
    return [
        {"title": str(item.get("title") or ""), "url": str(item.get("url") or ""), "snippet": str(item.get("content") or "")}
        for item in data.get("results") or [] if isinstance(item, dict)
    ]


def _serper_search(query: str) -> list[dict[str, str]]:
    data = _request_json(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        payload={"q": query, "num": 8, "autocorrect": False},
    )
    results = [
        {"title": str(item.get("title") or ""), "url": str(item.get("link") or ""), "snippet": str(item.get("snippet") or "")}
        for item in data.get("organic") or [] if isinstance(item, dict)
    ]
    graph = data.get("knowledgeGraph")
    if isinstance(graph, dict) and graph.get("website"):
        results.insert(0, {
            "title": str(graph.get("title") or ""),
            "url": str(graph.get("website") or ""),
            "snippet": str(graph.get("description") or ""),
        })
    return results


def _bing_search(query: str) -> list[dict[str, str]]:
    separator = "&" if "?" in BING_SEARCH_ENDPOINT else "?"
    url = BING_SEARCH_ENDPOINT + separator + urllib.parse.urlencode({"q": query, "count": 8, "responseFilter": "Webpages"})
    data = _request_json(url, headers={"Ocp-Apim-Subscription-Key": BING_SEARCH_API_KEY})
    webpages = data.get("webPages") if isinstance(data.get("webPages"), dict) else {}
    return [
        {"title": str(item.get("name") or ""), "url": str(item.get("url") or ""), "snippet": str(item.get("snippet") or "")}
        for item in webpages.get("value") or [] if isinstance(item, dict)
    ]


def _configured_provider() -> str:
    configured = {
        "tavily": bool(TAVILY_API_KEY),
        "serper": bool(SERPER_API_KEY),
        "bing": bool(BING_SEARCH_API_KEY),
    }
    if RESEARCH_PROVIDER in configured:
        return RESEARCH_PROVIDER if configured[RESEARCH_PROVIDER] else ""
    return next((name for name in ("tavily", "serper", "bing") if configured[name]), "")


def _provider_search(provider: str, query: str) -> list[dict[str, str]]:
    return {"tavily": _tavily_search, "serper": _serper_search, "bing": _bing_search}[provider](query)


def _normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _host(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower().removeprefix("www.")


def _looks_official(mention: str, result: dict[str, str]) -> bool:
    url = str(result.get("url") or "")
    host = _host(url)
    if not url.startswith("https://") or not host:
        return False
    if any(host == domain or host.endswith("." + domain) for domain in UNTRUSTED_DOMAINS):
        return False
    brand = _normalized(mention)
    host_key = _normalized(host.split(".")[0])
    title = _normalized(str(result.get("title") or ""))
    # Domain ownership is the deterministic trust boundary. Search rank or an
    # “official” word in a snippet is never sufficient on its own.
    return len(brand) >= 3 and (brand in host_key or host_key in brand) and brand in title


LOW_VALUE_OFFICIAL_PATHS = (
    "/releases", "/release", "/changelog", "/blog", "/news", "/docs",
    "/developers", "/developer", "/help", "/support", "/careers", "/login",
)


def _official_page_score(mention: str, result: dict[str, str]) -> int:
    parsed = urllib.parse.urlparse(str(result.get("url") or ""))
    path = (parsed.path or "/").lower().rstrip("/") or "/"
    title = _normalized(str(result.get("title") or ""))
    brand = _normalized(mention)
    score = 0
    if path == "/":
        score += 100
    if path in {"/product", "/products", "/features", "/platform"}:
        score += 80
    if path.startswith(("/product/", "/products/", "/features/", "/platform/")):
        score += 55
    if title == brand:
        score += 35
    elif title.startswith(brand):
        score += 20
    if path.startswith(LOW_VALUE_OFFICIAL_PATHS):
        score -= 100
    return score


def _canonical_official_url(result: dict[str, str]) -> str:
    raw = str(result.get("url") or "")
    parsed = urllib.parse.urlparse(raw)
    path = (parsed.path or "/").lower()
    if path.startswith(LOW_VALUE_OFFICIAL_PATHS):
        return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, "/", "", "", ""))
    return raw


def resolve_references_with_research(source: str) -> dict[str, Any]:
    catalog = resolve_product_references(source)
    resolved_names = {_normalized(str(item.get("mention") or "")) for item in catalog}
    unresolved_mentions = [
        item for item in find_product_reference_mentions(source)
        if _normalized(str(item.get("mention") or "")) not in resolved_names
    ]
    if not unresolved_mentions:
        return {"resolved_references": catalog, "unresolved_references": [], "research_attempts": []}

    provider = _configured_provider()
    attempts: list[dict[str, Any]] = []
    resolved = list(catalog)
    unresolved: list[dict[str, Any]] = []
    for mention in unresolved_mentions:
        name = str(mention.get("mention") or "")
        if not provider:
            unresolved.append({**mention, "reason": "未配置可用的 Research Provider，无法核验该外部产品引用。", "resolution": "search_not_configured"})
            continue
        query = f'"{name}" official product website'
        try:
            results = _provider_search(provider, query)
            official = sorted(
                (item for item in results if _looks_official(name, item)),
                key=lambda item: _official_page_score(name, item),
                reverse=True,
            )
            attempts.append({"mention": name, "provider": provider, "query": query, "result_count": len(results), "official_source_count": len(official), "status": "verified" if official else "unverified"})
        except (OSError, ValueError, KeyError, urllib.error.URLError, urllib.error.HTTPError) as exc:
            attempts.append({"mention": name, "provider": provider, "query": query, "result_count": 0, "official_source_count": 0, "status": "failed", "error_type": type(exc).__name__})
            official = []
        if official:
            best = official[0]
            official_host = _host(str(best.get("url") or ""))
            resolved.append({
                **mention,
                "canonical_name": name,
                "category": "外部产品引用（已通过官方站点核验）",
                "summary": f"已通过 {official_host} 官方域名核验该产品引用。外部资料只用于确认名称指代，不会自动写入用户需求。",
                "source_url": _canonical_official_url(best),
                "evidence_url": best["url"],
                "source_label": f"{name} 官方网站",
                "resolution": f"verified_{provider}",
                "verification_status": "verified_official",
                "official_source_count": len(official),
            })
        else:
            unresolved.append({**mention, "reason": "搜索未找到可确定为官方站点的来源，系统不会猜测该产品含义。", "resolution": "official_source_not_found"})
    return {"resolved_references": resolved, "unresolved_references": unresolved, "research_attempts": attempts}
