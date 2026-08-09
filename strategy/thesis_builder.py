"""Section 3: Gemini-backed grounded strategy thesis over live search results.

Enforces the Master Plan's "Structured Grounding Matrix" rule: comparative
claims must be backed by a populated metrics table, or explicitly flagged
as Unverified Speculation.
"""
from __future__ import annotations

import config
from core.gemini_client import generate_structured
from core.schemas import StrategyThesis
from strategy.macro_search import search_macro_context


def fetch_strategy_thesis(ticker: str, topic: str) -> StrategyThesis:
    search_hits = search_macro_context(f"{ticker} {topic}")
    prompt = (
        f"Topic: {topic}\nTicker: {ticker}\n\nUsing only the search results "
        f"below, populate a grounding matrix of the relevant metrics (e.g. "
        f"GDP per capita, subsidy levels, adoption rates) before asserting "
        f"any thesis. Mark any metric you cannot source from the results as "
        f"unverified.\n\nSearch results:\n{search_hits}"
    )
    thesis = generate_structured(
        model=config.GEMINI_PRO_MODEL,
        prompt=prompt,
        response_schema=StrategyThesis,
        system_instruction="Never assert a comparative claim without a populated, sourced grounding matrix row.",
    )
    thesis.topic = topic  # stamp our own input rather than trust the LLM's echo
    return thesis
