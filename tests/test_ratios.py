"""Unit tests for the Step 2 ratio engine. Run with: pytest"""
from core.schemas import BalanceSheet, CashFlowStatement, FinancialStatements, IncomeStatement
from financials.ratios import compute_ratios


def _sample_statements() -> FinancialStatements:
    return FinancialStatements(
        income_statements=[
            IncomeStatement(fiscal_year="2025", revenue=1000, operating_income=200, net_income=150)
        ],
        balance_sheets=[
            BalanceSheet(
                fiscal_year="2025", total_assets=1000, total_liabilities=600, total_equity=400, total_debt=200
            )
        ],
        cash_flow_statements=[CashFlowStatement(fiscal_year="2025", operating_cash_flow=180)],
        source="unit_test",
    )


def test_operating_and_net_margin():
    ratios = compute_ratios(_sample_statements())[0]
    assert ratios.operating_margin_pct == 20.0
    assert ratios.net_margin_pct == 15.0


def test_debt_to_equity():
    ratios = compute_ratios(_sample_statements())[0]
    assert ratios.debt_to_equity == 0.5
