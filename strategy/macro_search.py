"""Section 3: Commodity & Geopolitics tracking via free web search.

Uses ddgs (free, no API key required). If TAVILY_API_KEY is set, prefers
Tavily for higher-quality results - still effectively free at low volume.
This module never calls Gemini; it is pure retrieval.
"""
from __future__ import annotations

import config


def search_macro_context(query: str, max_results: int = 6) -> str:
    if config.TAVILY_API_KEY:
        return _search_tavily(query, max_results)
    return _search_ddgs(query, max_results)


def _search_ddgs(query: str, max_results: int) -> str:
    from ddgs import DDGS

    with DDGS() as ddgs:
        hits = list(ddgs.text(query, max_results=max_results))
    return "\n\n".join(f"[{h['title']}]({h['href']})\n{h['body']}" for h in hits)


def _search_tavily(query: str, max_results: int) -> str:
    import requests

    resp = requests.post(
        "https://api.tavily.com/search",
        json={"api_key": config.TAVILY_API_KEY, "query": query, "max_results": max_results},
        timeout=15,
    )
    resp.raise_for_status()
    hits = resp.json().get("results", [])
    return "\n\n".join(f"[{h['title']}]({h['url']})\n{h.get('content', '')}" for h in hits)
