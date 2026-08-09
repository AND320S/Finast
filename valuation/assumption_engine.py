"""Step 3: Smart Defaults (deterministic) + Gemini assumption recommendations.

Cross-package note: this module imports notebook/vector_store.py to ground
Gemini's recommendations in the curated Damodaran rules corpus (Section 4)
- a deliberate, documented exception to the otherwise linear
ingestion -> financials -> valuation -> strategy -> notebook dependency
order described in SPEC.md. notebook/ does not import anything from
valuation/, so the overall import graph is still acyclic.
"""
from __future__ import annotations

import config
from core.gemini_client import generate_structured
from core.schemas import CashFlowStatement, FinancialStatements, RecommendedAssumptions, ValuationAssumptionSet
from ingestion.market_data import fetch_ticker_snapshot
from notebook.vector_store import query_damodaran_rules


def _average_free_cash_flow(cash_flows: list[CashFlowStatement], years: int) -> float | None:
    """A genuine 3-year historical-average fallback: a single year's FCF is
    noisy (working-capital swings, one-off capex), so averaging smooths
    that out. Falls back to operating_cash_flow - |capex| for any year
    where free_cash_flow itself wasn't explicitly extracted."""
    window = cash_flows[-years:]
    values: list[float] = []
    for cf in window:
        if cf.free_cash_flow is not None:
            values.append(cf.free_cash_flow)
        elif cf.operating_cash_flow is not None and cf.capital_expenditures is not None:
            values.append(cf.operating_cash_flow - abs(cf.capital_expenditures))
    return round(sum(values) / len(values), 2) if values else None


def build_smart_defaults(ticker: str, statements: FinancialStatements) -> dict[str, float]:
    """Anti-Fatigue smart defaults (Master Plan Step 3): every DCF
    assumption must have a sensible fallback so extraction never blocks on
    an unstated variable. Deliberately NOT "3-year average of everything" -
    the right fallback source differs per variable:

      - Free Cash Flow Base: a genuine 3-year historical average (see
        _average_free_cash_flow above).
      - Terminal Growth Rate: NOT a historical average of the company's own
        growth - extrapolating a company's own growth rate to infinity is a
        classic DCF mistake. Falls back to a conservative long-run macro
        constant instead (Damodaran's convention: terminal growth should
        not exceed the risk-free / long-run economy growth rate).
      - WACC: not a historical-average concept at all - it's a
        forward-looking cost-of-capital estimate. Falls back to a flat
        conservative default; a proper CAPM build-up is Phase 2 scope
        (see SPEC.md known gaps).
      - Shares Outstanding: falls back to the CURRENT count from
        ingestion/market_data.py (yfinance), not a historical average - the
        share count from 3 years ago is actively the wrong number for a
        per-share valuation computed today.
    """
    fcf_default = _average_free_cash_flow(statements.cash_flow_statements, config.HISTORICAL_FALLBACK_YEARS)
    snapshot = fetch_ticker_snapshot(ticker)
    shares_default = snapshot.get("shares_outstanding")

    return {
        "WACC": config.DEFAULT_WACC_PCT,
        "Terminal Growth Rate": config.DEFAULT_TERMINAL_GROWTH_PCT,
        "Free Cash Flow Base": fcf_default if fcf_default is not None else 100.0,
        "Shares Outstanding": float(shares_default) if shares_default else 1.0,
    }


def fetch_assumption_recommendations(ticker: str, statements: FinancialStatements) -> ValuationAssumptionSet:
    defaults = build_smart_defaults(ticker, statements)
    grounding_rules = query_damodaran_rules(
        "WACC terminal growth rate free cash flow DCF assumptions", n_results=3
    )
    rules_text = "\n".join(f"- {r['text']}" for r in grounding_rules) or "(none retrieved)"
    prompt = (
        f"For '{ticker}', recommend DCF assumption values (WACC, Terminal "
        f"Growth Rate, Free Cash Flow Base, Shares Outstanding) with a "
        f"1-2 sentence justification each, plus a sensible min/max slider "
        f"range and default value for each. These deterministic fallback "
        f"defaults were computed from the company's own historicals (FCF) "
        f"or current market data (Shares Outstanding) - use them as your "
        f"starting point and only deviate with a clear justification. WACC "
        f"and Terminal Growth Rate are flat conservative placeholders, not "
        f"company-specific - feel free to recommend something better "
        f"grounded if you have a basis to: {defaults}\n\n"
        f"Ground your justifications in these valuation principles where "
        f"relevant:\n{rules_text}"
    )
    recommended = generate_structured(
        model=config.GEMINI_PRO_MODEL,
        prompt=prompt,
        response_schema=RecommendedAssumptions,
        system_instruction="Ground every recommendation in the provided defaults/historicals, the cited valuation principles, or well-known sector benchmarks.",
    )
    return ValuationAssumptionSet(ticker=ticker, assumptions=recommended.assumptions)
