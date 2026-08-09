"""Unit tests for financials/data_engine.py - the V9 pandas Screener parser
and its adapter into core.schemas.FinancialStatements. Run with: pytest"""
from __future__ import annotations

import io

import openpyxl
import pytest

from financials.data_engine import (
    ScreenerParseError,
    fetch_financial_statements_from_screener,
    parse_screener_export,
    to_financial_statements,
)
from financials.validation import check_balance_sheet

_ROWS = [
    ["TATAMOTORS"],
    [],
    ["PROFIT & LOSS"],
    ["", "Mar 2021", "Mar 2022", "Mar 2023", "TTM"],
    ["Sales", "50,000", "60,000", "75,500", "80,200"],
    ["Expenses", "45,000", "55,000", "68,000", "71,000"],
    ["Operating Profit", "5,000", "5,000", "7,500", "9,200"],
    ["OPM %", "10%", "8%", "9.9%", "11.5%"],
    ["Other Income", "500", "600", "700", "750"],
    ["Interest", "1,000", "1,200", "1,100", "1,050"],
    ["Depreciation", "1,500", "1,600", "1,700", "1,750"],
    ["Profit before tax", "3,000", "2,800", "5,400", "7,150"],
    ["Tax %", "25%", "26%", "24%", "23.5%"],
    ["Net Profit", "2,250", "2,072", "4,104", "5,470"],
    ["EPS in Rs", "7.5", "6.9", "13.6", "18.1"],
    [],
    ["Compounded Sales Growth"],
    ["10 Years:", "12%"],
    ["5 Years:", "10%"],
    [],
    ["BALANCE SHEET"],
    ["", "Mar 2021", "Mar 2022", "Mar 2023"],
    ["Equity Share Capital", "650", "650", "650"],
    ["Reserves", "20,000", "22,000", "26,000"],
    ["Borrowings", "15,000", "14,000", "12,500"],
    ["Other Liabilities", "10,000", "11,000", "12,000"],
    ["Total Liabilities", "45,650", "47,650", "51,150"],
    ["Fixed Assets", "25,000", "26,000", "27,500"],
    ["CWIP", "2,000", "1,800", "1,600"],
    ["Investments", "8,000", "9,000", "10,500"],
    ["Other Assets", "10,650", "10,850", "11,550"],
    ["Total Assets", "45,650", "47,650", "51,150"],
    [],
    ["CASH FLOW"],
    ["", "Mar 2021", "Mar 2022", "Mar 2023"],
    ["Cash from Operating Activity", "6,000", "5,500", "8,200"],
    ["Cash from Investing Activity", "-3,000", "-2,800", "-4,100"],
    ["Cash from Financing Activity", "-2,500", "-2,200", "-3,600"],
    ["Net Cash Flow", "500", "500", "500"],
    [],
    ["Ratios"],
    ["", "Mar 2021", "Mar 2022", "Mar 2023"],
    ["Debtor Days", "20", "22", "19"],
]


def _build_workbook_bytes(rows: list[list], sheet_title: str = "Data Sheet") -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_title
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_parses_profit_loss_balance_sheet_cash_flow():
    sf = parse_screener_export(_build_workbook_bytes(_ROWS), filename="tatamotors.xlsx")

    assert sf.company_name == "TATAMOTORS"
    assert list(sf.profit_loss.columns) == ["Mar 2021", "Mar 2022", "Mar 2023", "TTM"]
    assert sf.profit_loss.loc["Sales", "Mar 2023"] == 75500.0
    assert sf.profit_loss.loc["OPM %", "Mar 2021"] == 10.0  # '%' stripped, not rescaled to a fraction
    assert list(sf.balance_sheet.columns) == ["Mar 2021", "Mar 2022", "Mar 2023"]  # no TTM in the Balance Sheet
    assert sf.cash_flow.loc["Cash from Investing Activity", "Mar 2023"] == -4100.0  # negative preserved

    # The "Compounded Sales Growth" mini-table and the "Ratios" section must
    # not leak into the P&L / Balance Sheet blocks.
    assert "10 Years:" not in sf.profit_loss.index
    assert "Debtor Days" not in sf.balance_sheet.index


def test_missing_section_raises_clear_error():
    rows_without_cash_flow = [
        ["SOMECO"],
        [],
        ["PROFIT & LOSS"],
        ["", "Mar 2022", "Mar 2023", "TTM"],
        ["Sales", "100", "200", "250"],
        ["Net Profit", "10", "20", "25"],
        [],
        ["BALANCE SHEET"],
        ["", "Mar 2022", "Mar 2023"],
        ["Equity Share Capital", "50", "50"],
        ["Reserves", "150", "250"],
        ["Total Assets", "500", "600"],
    ]
    with pytest.raises(ScreenerParseError, match="cash_flow"):
        parse_screener_export(_build_workbook_bytes(rows_without_cash_flow))


def test_garbage_workbook_raises_clear_error():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["not", "a", "screener", "export"])
    buf = io.BytesIO()
    wb.save(buf)

    with pytest.raises(ScreenerParseError, match="doesn't look like a Screener"):
        parse_screener_export(buf.getvalue())


def test_adapted_balance_sheets_satisfy_the_deterministic_guardrail():
    """The one test that matters most: Screener's "Total Liabilities" row is
    a Sources-of-Funds grand total that already includes equity, so the
    adapter must decompose it (Borrowings + Other Liabilities) rather than
    use it as-is - otherwise every single import would fail
    financials/validation.py's balance-sheet guardrail. See the mapping
    comment in financials/data_engine.py."""
    statements = fetch_financial_statements_from_screener(_build_workbook_bytes(_ROWS), filename="tatamotors.xlsx")

    checks = check_balance_sheet(statements.balance_sheets)

    assert len(checks) == 3
    assert all(c.is_balanced for c in checks), checks


def test_ttm_income_statement_has_no_matching_balance_sheet():
    statements = fetch_financial_statements_from_screener(_build_workbook_bytes(_ROWS), filename="tatamotors.xlsx")

    fiscal_years = {i.fiscal_year for i in statements.income_statements}
    balance_sheet_years = {b.fiscal_year for b in statements.balance_sheets}

    assert "TTM" in fiscal_years
    assert "TTM" not in balance_sheet_years
    assert statements.source == "screener_excel_export"


def test_to_financial_statements_on_incomplete_data_raises():
    incomplete_rows = [
        ["ACME"],
        [],
        ["PROFIT & LOSS"],
        ["", "Mar 2023"],
        ["Other Income", "100"],  # no Sales / Net Profit at all
        [],
        ["BALANCE SHEET"],
        ["", "Mar 2023"],
        ["Equity Share Capital", "10"],
        ["Reserves", "20"],
        ["Total Assets", "30"],
        [],
        ["CASH FLOW"],
        ["", "Mar 2023"],
        ["Cash from Operating Activity", "5"],
    ]
    sf = parse_screener_export(_build_workbook_bytes(incomplete_rows))
    with pytest.raises(ScreenerParseError, match="complete enough data"):
        to_financial_statements(sf)
