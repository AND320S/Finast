"""Step 2 hard guardrail: Total Assets - (Total Liabilities + Total Equity) = 0.

Deterministic Python, never delegated to the LLM (Master Plan Section 2,
Step 2: "If validation fails, halt financial model generation and alert
the user rather than processing corrupted data").

Two entry points, deliberately kept separate:
  - check_balance_sheet(): pure per-year check, always returns a result for
    every year (balanced or not) - useful for an audit trail / full display.
  - enforce_balance_sheet_integrity(): the actual guardrail. Runs the same
    check and RAISES BalanceSheetIntegrityError if any year fails, instead
    of leaving the halt-or-continue decision to the caller. Everything
    downstream of extraction (ratio engine, valuation workbench) must be
    gated behind this function, not check_balance_sheet() directly, or the
    "halt on failure" guarantee becomes optional by accident.
"""
from __future__ import annotations

import config
from core.schemas import BalanceCheckResult, BalanceSheet


class BalanceSheetIntegrityError(Exception):
    """Raised by enforce_balance_sheet_integrity() when one or more fiscal
    years fail the deterministic balance check. Carries the full list of
    BalanceCheckResult failures so the caller can report exactly which
    year(s) and by how much, not just that "something" failed."""

    def __init__(self, failures: list[BalanceCheckResult]):
        self.failures = failures
        years = ", ".join(f.fiscal_year for f in failures)
        super().__init__(
            f"Balance sheet validation failed for fiscal year(s) {years} - "
            f"halting financial model generation. Total Assets must equal "
            f"Total Liabilities + Total Equity within "
            f"{config.BALANCE_SHEET_TOLERANCE_PCT}% tolerance."
        )


def check_balance_sheet(balance_sheets: list[BalanceSheet]) -> list[BalanceCheckResult]:
    """Total Assets - (Total Liabilities + Total Equity) = 0, per fiscal
    year. Real-world extracted figures are rarely EXACTLY zero because the
    source annual report itself rounds to the nearest thousand/lakh/crore,
    so "= 0" is enforced within config.BALANCE_SHEET_TOLERANCE_PCT rather
    than as bit-for-bit equality. Never raises - always returns one result
    per input year, balanced or not."""
    results = []
    for bs in balance_sheets:
        liabilities_plus_equity = bs.total_liabilities + bs.total_equity
        delta = bs.total_assets - liabilities_plus_equity
        delta_pct = (abs(delta) / bs.total_assets * 100) if bs.total_assets else 100.0
        results.append(
            BalanceCheckResult(
                fiscal_year=bs.fiscal_year,
                total_assets=bs.total_assets,
                liabilities_plus_equity=liabilities_plus_equity,
                delta=delta,
                delta_pct=delta_pct,
                is_balanced=delta_pct <= config.BALANCE_SHEET_TOLERANCE_PCT,
            )
        )
    return results


def enforce_balance_sheet_integrity(balance_sheets: list[BalanceSheet]) -> list[BalanceCheckResult]:
    """The actual guardrail entry point. Returns the same list as
    check_balance_sheet() ONLY if every year passes; raises
    BalanceSheetIntegrityError otherwise. Call this - not
    check_balance_sheet() directly - anywhere that's about to use extracted
    financials for ratios or valuation (see ui/tab_financials.py)."""
    results = check_balance_sheet(balance_sheets)
    failures = [r for r in results if not r.is_balanced]
    if failures:
        raise BalanceSheetIntegrityError(failures)
    return results
