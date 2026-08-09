"""Section 3: Commodity & Geopolitics Tracking (Master Plan: "DuckDuckGo /
Tavily API search for raw material price trends (e.g., ammonia) and margin
impact assessments").

Gemini-backed structured parsing of strategy/macro_search.py's raw search
results - deliberately not a regex/keyword parse, since "is the price
trending up or down, by roughly how much, over what period, per these
sources" is a genuine reading-comprehension task that free-text search
snippets don't hand over as clean structured data on their own.
"""
from __future__ import annotations

import config
from core.gemini_client import generate_structured
from core.schemas import CommodityTrendSignal, GroundingMetric
from strategy.macro_search import search_macro_context


def fetch_commodity_trend(commodity: str) -> CommodityTrendSignal:
    search_hits = search_macro_context(f"{commodity} price trend forecast")
    prompt = (
        f"Commodity: {commodity}\n\nUsing ONLY the search results below, "
        f"summarize the current price trend direction, the magnitude if a "
        f"figure is explicitly stated in the sources, the time period the "
        f"trend covers, and which industries or margin lines are exposed "
        f"to it. If the search results don't actually discuss a price "
        f"trend for this commodity, say so explicitly rather than filling "
        f"in from general knowledge.\n\nSearch results:\n{search_hits}"
    )
    signal = generate_structured(
        model=config.GEMINI_FLASH_MODEL,
        prompt=prompt,
        response_schema=CommodityTrendSignal,
        system_instruction=(
            "Never assert a trend direction or magnitude that isn't stated "
            "in the provided search results. If there are no search "
            "results, or none are relevant, set is_grounded=false and "
            "trend_direction='unclear' rather than guessing."
        ),
    )
    signal.commodity = commodity  # stamp our own input rather than trust the LLM's echo
    return signal


def commodity_signal_to_grounding_metric(signal: CommodityTrendSignal) -> GroundingMetric:
    """Lets a commodity trend result compose into a broader StrategyThesis's
    grounding matrix as one citable row, instead of the commodity tracker
    and the cross-economy thesis flow being fully siloed from each other."""
    value = signal.magnitude_note or signal.trend_direction
    return GroundingMetric(
        metric_name=f"{signal.commodity} price trend ({signal.time_period or 'recent'})",
        value=value,
        is_verified=signal.is_grounded,
    )
