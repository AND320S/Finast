"""Unit tests for the Step 2 balance-sheet guardrail. Run with: pytest"""
import pytest

from core.schemas import BalanceSheet
from financials.validation import BalanceSheetIntegrityError, check_balance_sheet, enforce_balance_sheet_integrity


def test_balanced_sheet_passes():
    bs = BalanceSheet(fiscal_year="2025", total_assets=1000, total_liabilities=600, total_equity=400)
    result = check_balance_sheet([bs])[0]
    assert result.is_balanced
    assert result.delta == 0


def test_unbalanced_sheet_flagged():
    bs = BalanceSheet(fiscal_year="2025", total_assets=1000, total_liabilities=600, total_equity=300)
    result = check_balance_sheet([bs])[0]
    assert not result.is_balanced
    assert result.delta == 100


def test_enforce_passes_through_balanced_sheets():
    bs = BalanceSheet(fiscal_year="2025", total_assets=1000, total_liabilities=600, total_equity=400)
    results = enforce_balance_sheet_integrity([bs])
    assert results[0].is_balanced


def test_enforce_halts_on_unbalanced_sheet():
    bs = BalanceSheet(fiscal_year="2025", total_assets=1000, total_liabilities=600, total_equity=300)
    with pytest.raises(BalanceSheetIntegrityError) as exc_info:
        enforce_balance_sheet_integrity([bs])
    assert exc_info.value.failures[0].fiscal_year == "2025"


def test_enforce_reports_every_failing_year_not_just_the_first():
    good = BalanceSheet(fiscal_year="2024", total_assets=1000, total_liabilities=600, total_equity=400)
    bad = BalanceSheet(fiscal_year="2025", total_assets=1000, total_liabilities=600, total_equity=300)
    with pytest.raises(BalanceSheetIntegrityError) as exc_info:
        enforce_balance_sheet_integrity([good, bad])
    failing_years = [f.fiscal_year for f in exc_info.value.failures]
    assert failing_years == ["2025"]
