"""Step 1 (ticker path) + Step 3: market price/financials via yfinance."""
from __future__ import annotations

from typing import Any

import yfinance as yf


def fetch_ticker_snapshot(ticker: str) -> dict[str, Any]:
    """Cheap, deterministic fallback/cross-check for whatever Gemini
    extracts from the annual report - no LLM call involved, safe to call
    as often as needed."""
    t = yf.Ticker(ticker)
    info = t.info or {}
    return {
        "current_price": info.get("currentPrice") or info.get("regularMarketPrice"),
        "market_cap": info.get("marketCap"),
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "trailing_pe": info.get("trailingPE"),
        "shares_outstanding": info.get("sharesOutstanding"),
    }
