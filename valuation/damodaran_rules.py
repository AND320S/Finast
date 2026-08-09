"""Executable Damodaran-style valuation logic (Master Plan Section 2 Step 3
+ Roadmap Phase 2): forward DCF and reverse DCF, both pure deterministic
math over already-cached inputs - neither function calls Gemini, so both
are safe to re-run on every assumption-form submission (see
core/session_state.py's "not everything needs get_or_fetch" convention).

Only a minimal single-stage Gordon-growth model is implemented - the full
rule library (multi-stage FCF projection, WACC build-up from CAPM, country
risk premia, industry beta unlevering, etc.) is Phase 2 scope per the
Master Plan roadmap. See docs/PRD_valuation_workbench_and_excel_engine.md.

Unit convention: Free Cash Flow Base and Shares Outstanding must be in the
SAME absolute unit (both raw reporting-currency numbers, or both scaled by
the same factor) - dividing a raw-currency terminal value by a
millions-scaled share count silently produces a value off by ~1e6. Shares
Outstanding is intentionally NOT suffixed "(mn)" anywhere in this codebase
to avoid inviting that mismatch; ingestion/market_data.py's yfinance
snapshot already returns a raw share count for the same reason.
"""
from __future__ import annotations

import config
from core.schemas import DCFOutput, ReverseDCFOutput
from ingestion.market_data import fetch_ticker_snapshot


def run_dcf(ticker: str, assumptions: dict[str, float]) -> DCFOutput:
    """Single-stage Gordon Growth DCF: solves for intrinsic value per share
    given WACC, terminal growth, and a base free cash flow figure."""
    wacc = assumptions.get("WACC", config.DEFAULT_WACC_PCT) / 100
    terminal_growth = assumptions.get("Terminal Growth Rate", config.DEFAULT_TERMINAL_GROWTH_PCT) / 100
    fcf_estimate = assumptions.get("Free Cash Flow Base", 100.0)
    shares_out = assumptions.get("Shares Outstanding", 1.0) or 1.0

    if wacc <= terminal_growth:
        terminal_growth = wacc - 0.005  # guardrail: keep the Gordon growth model finite

    terminal_value = fcf_estimate * (1 + terminal_growth) / (wacc - terminal_growth)
    intrinsic_value_per_share = terminal_value / shares_out

    snapshot = fetch_ticker_snapshot(ticker)
    current_price = snapshot.get("current_price")
    upside = (
        ((intrinsic_value_per_share - current_price) / current_price * 100)
        if current_price
        else None
    )

    return DCFOutput(
        ticker=ticker,
        intrinsic_value_per_share=round(intrinsic_value_per_share, 2),
        current_price=current_price,
        upside_downside_pct=round(upside, 1) if upside is not None else None,
        wacc_pct=round(wacc * 100, 2),
        terminal_growth_pct=round(terminal_growth * 100, 2),
    )


def run_reverse_dcf(ticker: str, assumptions: dict[str, float]) -> ReverseDCFOutput:
    """Reverse DCF (Damodaran's "what does the market believe" framing):
    hold WACC, FCF Base, and Shares Outstanding fixed at the same values
    used in the forward DCF, take the CURRENT MARKET PRICE as given instead
    of solving for it, and solve the single-stage Gordon Growth equation
    backwards for the perpetual growth rate the market is implicitly
    pricing in.

    Derivation: forward model solves
        price_per_share = [FCF*(1+g) / (WACC-g)] / shares_out
    Let M = price_per_share * shares_out (implied total market value).
    Solving M*(WACC-g) = FCF*(1+g) for g gives:
        g = (M*WACC - FCF) / (M + FCF)

    Useful as a sanity check, not an oracle: if the implied growth rate is
    implausibly high, that's a prompt to scrutinize the market's price (or
    your WACC/FCF inputs), not proof of mispricing either way.
    """
    wacc = assumptions.get("WACC", config.DEFAULT_WACC_PCT) / 100
    fcf_estimate = assumptions.get("Free Cash Flow Base", 100.0)
    shares_out = assumptions.get("Shares Outstanding", 1.0) or 1.0

    snapshot = fetch_ticker_snapshot(ticker)
    current_price = snapshot.get("current_price")
    if not current_price:
        raise ValueError(f"No current market price available for '{ticker}' - reverse DCF needs one to solve against.")

    implied_market_value = current_price * shares_out
    denominator = implied_market_value + fcf_estimate
    if denominator == 0:
        raise ValueError("Reverse DCF is undefined for this input combination (zero denominator).")

    implied_growth = (implied_market_value * wacc - fcf_estimate) / denominator
    is_valid = implied_growth < wacc

    note = None
    if not is_valid:
        note = (
            "Implied growth exceeds WACC - the market's price isn't "
            "explainable by a finite single-stage Gordon Growth model at "
            "this WACC/FCF combination."
        )
    elif implied_growth * 100 > config.REVERSE_DCF_PLAUSIBILITY_CEILING_PCT:
        note = (
            f"Implied growth ({implied_growth * 100:.1f}%) is above the "
            f"{config.REVERSE_DCF_PLAUSIBILITY_CEILING_PCT}% plausibility "
            f"ceiling - the market is pricing in sustained above-GDP growth "
            f"in perpetuity, worth scrutinizing rather than accepting at face value."
        )

    return ReverseDCFOutput(
        ticker=ticker,
        current_price=current_price,
        implied_growth_pct=round(implied_growth * 100, 2),
        wacc_pct=round(wacc * 100, 2),
        is_mathematically_valid=is_valid,
        plausibility_note=note,
    )
