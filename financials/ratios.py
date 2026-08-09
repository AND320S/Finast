"""Step 2: Ratio Engine - ROIC, Debt-to-Equity, Operating Margin, etc.

Deterministic Python math over Gemini-extracted figures - never delegated
to the LLM, so results are reproducible and auditable.
"""
from __future__ import annotations

from core.schemas import FinancialRatios, FinancialStatements


def compute_ratios(statements: FinancialStatements) -> list[FinancialRatios]:
    by_year_bs = {b.fiscal_year: b for b in statements.balance_sheets}
    results = []
    for inc in statements.income_statements:
        bs = by_year_bs.get(inc.fiscal_year)
        roic = debt_to_equity = op_margin = net_margin = None

        if bs and bs.total_equity:
            invested_capital = bs.total_equity + (bs.total_debt or 0)
            if invested_capital and inc.operating_income is not None:
                # Simplified NOPAT proxy (no explicit tax-rate input at this
                # layer yet) - true ROIC needs EBIT*(1-tax rate); refine in
                # the Phase 2 Damodaran rule modules.
                roic = (inc.operating_income / invested_capital) * 100
            if bs.total_equity:
                debt_to_equity = (bs.total_debt or 0) / bs.total_equity

        if inc.revenue:
            if inc.operating_income is not None:
                op_margin = (inc.operating_income / inc.revenue) * 100
            net_margin = (inc.net_income / inc.revenue) * 100

        results.append(
            FinancialRatios(
                fiscal_year=inc.fiscal_year,
                roic_pct=round(roic, 2) if roic is not None else None,
                debt_to_equity=round(debt_to_equity, 2) if debt_to_equity is not None else None,
                operating_margin_pct=round(op_margin, 2) if op_margin is not None else None,
                net_margin_pct=round(net_margin, 2) if net_margin is not None else None,
            )
        )
    return results
