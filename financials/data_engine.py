"""
Step 2 (V9 pivot) - Deterministic financial-statement ingestion from a
Screener.in "Export to Excel" workbook.

Retires financials/extraction.py + ingestion/parser.py's pdfplumber ->
Gemini table-reconstruction pipeline (V8). Screener.in already publishes
ten years of clean, audited-statement-derived P&L, Balance Sheet, and Cash
Flow data in a structured Excel export - reading that with pandas is
deterministic, free, and 100% accurate to the source, instead of asking an
LLM to retype financial figures out of a PDF table it may misread. See
docs/PRD_ingestion_and_extraction.md for the full pivot rationale.

Two layers:
  * parse_screener_export() - pure pandas, zero coupling to core.schemas.
    Returns ScreenerFinancials: raw, line-item x period DataFrames shaped
    exactly like the source workbook. This is the "clean DataFrame" this
    module is asked to produce.
  * to_financial_statements() - adapts ScreenerFinancials into the existing
    core.schemas.FinancialStatements contract so financials/ratios.py,
    financials/validation.py and ui/tab_financials.py keep working
    completely unchanged. The field mapping is the one part of this module
    that took real care to get right - see the comment above it.

fetch_financial_statements_from_screener() chains both and is the only
function ui/tab_financials.py calls.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import datetime
from typing import BinaryIO, Union

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from core.schemas import BalanceSheet, CashFlowStatement, FinancialStatements, IncomeStatement

logger = logging.getLogger(__name__)

FileSource = Union[str, bytes, BinaryIO]

# --- Section definitions -----------------------------------------------------
# Screener's export stacks every section vertically inside a single sheet
# (conventionally named "Data Sheet"). Each section starts with a row whose
# column-A cell exactly matches one of the labels below (case-insensitive,
# whitespace-normalised). RATIOS / QUARTERS / SHAREHOLDING_PATTERN are not
# extracted here but are still recognised so they correctly terminate the
# section that precedes them (see _extract_block) instead of silently
# folding a growth mini-table or the ratios block into the P&L.

SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "profit_loss": ("PROFIT & LOSS", "PROFIT AND LOSS"),
    "balance_sheet": ("BALANCE SHEET",),
    "cash_flow": ("CASH FLOW", "CASH FLOW SUMMARY", "CASH FLOWS"),
    # Reserved as boundary markers / extension points - not parsed today.
    "ratios": ("RATIOS",),
    "quarters": ("QUARTERS",),
    "shareholding": ("SHAREHOLDING PATTERN",),
}

REQUIRED_SECTIONS = ("profit_loss", "balance_sheet", "cash_flow")

ALL_SECTION_LABELS = {alias.upper() for group in SECTION_ALIASES.values() for alias in group}


class ScreenerFinancials(BaseModel):
    """Raw, validated bundle of statements as Screener itself presents
    them - index=line item, columns=period (e.g. "Mar 2023", ..., "TTM" for
    the P&L only). Values are floats in `unit`, or None where a cell could
    not be parsed. See to_financial_statements() for the core.schemas-shaped
    adaptation everything downstream actually consumes."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    source_filename: str
    company_name: str | None = None
    extracted_at: datetime = Field(default_factory=datetime.utcnow)
    unit: str = "INR Crores"
    profit_loss: pd.DataFrame
    balance_sheet: pd.DataFrame
    cash_flow: pd.DataFrame


class ScreenerParseError(ValueError):
    """Raised when the uploaded workbook does not match the expected
    Screener.in 'Export to Excel' layout, or a required section is missing.
    Bubbles up through fetch_financial_statements_from_screener() and is
    caught generically by core.session_state.get_or_fetch(), which displays
    str(exc) directly via st.error() - keep these messages user-facing."""


# ---------------------------------------------------------------------------
# pandas parsing
# ---------------------------------------------------------------------------


def _load_data_sheet(source: FileSource) -> pd.DataFrame:
    """Load the raw 'Data Sheet' tab with no header inference, so row/column
    positions in the returned frame match the source workbook exactly."""
    if isinstance(source, (bytes, bytearray)):
        source = io.BytesIO(source)
    try:
        sheets = pd.read_excel(source, sheet_name=None, header=None, engine="openpyxl")
    except Exception as exc:  # noqa: BLE001 - re-raised as a clear domain error
        raise ScreenerParseError(f"Could not read the uploaded file as an Excel workbook: {exc}") from exc

    if not sheets:
        raise ScreenerParseError("The uploaded workbook has no sheets.")

    for name, df in sheets.items():
        if "data sheet" in str(name).strip().lower():
            return df

    logger.warning("No sheet named 'Data Sheet' found; falling back to the first sheet.")
    return next(iter(sheets.values()))


def _find_section_start_rows(raw: pd.DataFrame) -> dict[int, str]:
    """Map row index -> canonical section key for every recognised section
    header found in column A."""
    col_a = raw.iloc[:, 0].astype(str).str.strip().str.upper()
    starts: dict[int, str] = {}
    for row_idx, cell in col_a.items():
        for canonical, aliases in SECTION_ALIASES.items():
            if cell in aliases:
                starts[row_idx] = canonical
                break
    return starts


def _clean_label(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip().rstrip("+").strip()


def _clean_numeric(value: object, label: str) -> float | None:
    """Coerce a Screener cell into a float. Handles thousands separators,
    '%', and the rupee symbol. Returns None (rather than raising) for
    genuinely missing or unparsable values, so one bad cell doesn't fail
    the whole import."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    text = text.replace(",", "").replace("%", "").replace("₹", "").strip()
    try:
        return float(text)
    except ValueError:
        logger.debug("Could not parse numeric value %r for line item %r", value, label)
        return None


def _extract_block(raw: pd.DataFrame, start_row: int, next_start_row: int | None) -> pd.DataFrame:
    """Slice the rows belonging to one section into a tidy DataFrame.

    `start_row` is the row index of the section header itself (e.g. the row
    containing "BALANCE SHEET"). The row immediately below it holds period
    labels; data rows follow until the first blank column-A cell or
    `next_start_row`, whichever comes first.
    """
    scan_end = next_start_row if next_start_row is not None else len(raw)
    block = raw.iloc[start_row + 1 : scan_end].reset_index(drop=True)

    if block.empty:
        raise ScreenerParseError(f"Section header at row {start_row + 1} had no data rows after it.")

    header_row = block.iloc[0]
    periods = [
        str(v).strip()
        for v in header_row.iloc[1:].tolist()
        if str(v).strip() and str(v).strip().lower() != "nan"
    ]
    if not periods:
        raise ScreenerParseError(
            f"Could not find period column headers (e.g. 'Mar 2023') below row {start_row + 1}."
        )

    labels: list[str] = []
    records: dict[str, list[float | None]] = {period: [] for period in periods}

    for _, row in block.iloc[1:].iterrows():
        raw_label = str(row.iloc[0]).strip()
        if not raw_label or raw_label.lower() == "nan":
            break  # blank spacer row marks the end of this section's data
        labels.append(_clean_label(raw_label))
        values = row.iloc[1 : 1 + len(periods)].tolist()
        for period, value in zip(periods, values):
            records[period].append(_clean_numeric(value, raw_label))

    if not labels:
        raise ScreenerParseError(f"Section header at row {start_row + 1} had a period row but no line items.")

    df = pd.DataFrame(records, index=labels)[periods]
    df.index.name = "line_item"
    return df


def _get_company_name(raw: pd.DataFrame) -> str | None:
    """Best-effort read of the company name, which Screener places in one of
    the first few rows above the first section header. Returns None rather
    than raising if it can't be located - this field is informational only."""
    for row_idx in range(min(5, len(raw))):
        cell = str(raw.iat[row_idx, 0]).strip()
        if cell and cell.upper() not in ALL_SECTION_LABELS and "http" not in cell.lower() and cell.lower() != "nan":
            return cell
    return None


def parse_screener_export(source: FileSource, filename: str | None = None) -> ScreenerFinancials:
    """Parse a Screener.in "Export to Excel" workbook into validated,
    line-item x period DataFrames.

    `source` accepts a path, raw bytes, or an open binary file/buffer -
    anything `pandas.read_excel` accepts once bytes are wrapped in a
    BytesIO. Raises ScreenerParseError if the workbook doesn't look like a
    Screener export or a required section is missing.
    """
    resolved_name = filename or getattr(source, "name", None)
    if resolved_name is None:
        resolved_name = "uploaded_workbook.xlsx" if isinstance(source, (bytes, bytearray)) else str(source)

    raw = _load_data_sheet(source)
    section_starts = _find_section_start_rows(raw)

    if not section_starts:
        raise ScreenerParseError(
            "No recognised sections (PROFIT & LOSS / BALANCE SHEET / CASH FLOW) were "
            f"found in '{resolved_name}'. This doesn't look like a Screener.in "
            "'Export to Excel' file."
        )

    ordered_rows = sorted(section_starts)
    blocks: dict[str, pd.DataFrame] = {}
    for i, row_idx in enumerate(ordered_rows):
        canonical = section_starts[row_idx]
        if canonical not in REQUIRED_SECTIONS:
            continue
        next_row = ordered_rows[i + 1] if i + 1 < len(ordered_rows) else None
        blocks[canonical] = _extract_block(raw, row_idx, next_row)

    missing = set(REQUIRED_SECTIONS) - blocks.keys()
    if missing:
        raise ScreenerParseError(f"'{resolved_name}' is missing required section(s): {', '.join(sorted(missing))}.")

    return ScreenerFinancials(
        source_filename=resolved_name,
        company_name=_get_company_name(raw),
        profit_loss=blocks["profit_loss"],
        balance_sheet=blocks["balance_sheet"],
        cash_flow=blocks["cash_flow"],
    )


# ---------------------------------------------------------------------------
# Adapter: ScreenerFinancials -> core.schemas.FinancialStatements
# ---------------------------------------------------------------------------
#
# core.schemas.BalanceSheet models the guardrail equation
# financials/validation.py enforces: total_assets == total_liabilities +
# total_equity. Screener's own "Total Liabilities" row is NOT
# total_liabilities in that sense - it's the Sources-of-Funds grand total
# (Equity Share Capital + Reserves + Borrowings + Other Liabilities), i.e.
# it already includes equity and is Screener's own mirror of "Total Assets".
# Mapping it straight into `total_liabilities` would double-count equity and
# fail the balance guardrail on every single import. total_liabilities here
# is therefore computed as Borrowings + Other Liabilities - the grand total
# minus its own equity components - which is what makes the guardrail hold
# by construction on a well-formed export.


def _row(df: pd.DataFrame, label: str, period: str) -> float | None:
    if label not in df.index:
        return None
    value = df.loc[label, period]
    return None if pd.isna(value) else float(value)


def _income_statement_for_period(pl: pd.DataFrame, period: str) -> IncomeStatement | None:
    revenue = _row(pl, "Sales", period)
    net_income = _row(pl, "Net Profit", period)
    if revenue is None or net_income is None:
        logger.warning("Skipping P&L period %r - missing Sales or Net Profit.", period)
        return None

    operating_income = _row(pl, "Operating Profit", period)
    depreciation = _row(pl, "Depreciation", period)
    ebitda = operating_income + depreciation if operating_income is not None and depreciation is not None else None

    return IncomeStatement(
        fiscal_year=period,
        revenue=revenue,
        operating_expenses=_row(pl, "Expenses", period),
        operating_income=operating_income,
        net_income=net_income,
        ebitda=ebitda,
        # Screener doesn't break "Expenses" into COGS vs opex separately.
        cost_of_goods_sold=None,
        gross_profit=None,
    )


def _balance_sheet_for_period(bs: pd.DataFrame, period: str) -> BalanceSheet | None:
    equity_share_capital = _row(bs, "Equity Share Capital", period)
    reserves = _row(bs, "Reserves", period)
    borrowings = _row(bs, "Borrowings", period)
    other_liabilities = _row(bs, "Other Liabilities", period)
    total_assets = _row(bs, "Total Assets", period)

    if equity_share_capital is None or reserves is None or total_assets is None:
        logger.warning("Skipping Balance Sheet period %r - missing Equity/Reserves/Total Assets.", period)
        return None

    total_equity = equity_share_capital + reserves
    total_liabilities = (borrowings or 0.0) + (other_liabilities or 0.0)

    return BalanceSheet(
        fiscal_year=period,
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        total_equity=total_equity,
        total_debt=borrowings,
        # Screener bundles cash into "Other Assets" rather than breaking it
        # out on its own row - not available at this granularity.
        cash_and_equivalents=None,
    )


def _cash_flow_for_period(cf: pd.DataFrame, period: str) -> CashFlowStatement | None:
    operating_cash_flow = _row(cf, "Cash from Operating Activity", period)
    if operating_cash_flow is None:
        logger.warning("Skipping Cash Flow period %r - missing Cash from Operating Activity.", period)
        return None

    return CashFlowStatement(
        fiscal_year=period,
        operating_cash_flow=operating_cash_flow,
        investing_cash_flow=_row(cf, "Cash from Investing Activity", period),
        financing_cash_flow=_row(cf, "Cash from Financing Activity", period),
        # Screener's standard Cash Flow section doesn't break capex out from
        # investing activity, so a reliable FCF figure isn't derivable here.
        capital_expenditures=None,
        free_cash_flow=None,
    )


def to_financial_statements(sf: ScreenerFinancials) -> FinancialStatements:
    """Adapt raw Screener DataFrames into the existing FinancialStatements
    contract - the shape financials/ratios.py, financials/validation.py and
    ui/tab_financials.py already know how to consume.

    The P&L's "TTM" column (Balance Sheet and Cash Flow never have one)
    becomes a fiscal_year="TTM" income statement entry with no matching
    balance sheet. financials/ratios.py already handles a period with no
    matching BalanceSheet gracefully (ROIC/D-to-E come back None, margins
    still compute) - this is expected, not a bug.
    """
    income_statements = [
        stmt
        for period in sf.profit_loss.columns
        if (stmt := _income_statement_for_period(sf.profit_loss, period)) is not None
    ]
    balance_sheets = [
        stmt
        for period in sf.balance_sheet.columns
        if (stmt := _balance_sheet_for_period(sf.balance_sheet, period)) is not None
    ]
    cash_flow_statements = [
        stmt
        for period in sf.cash_flow.columns
        if (stmt := _cash_flow_for_period(sf.cash_flow, period)) is not None
    ]

    if not (income_statements and balance_sheets and cash_flow_statements):
        raise ScreenerParseError(
            f"'{sf.source_filename}' parsed, but no period had complete enough data to "
            "build a full Income Statement + Balance Sheet + Cash Flow set."
        )

    return FinancialStatements(
        income_statements=income_statements,
        balance_sheets=balance_sheets,
        cash_flow_statements=cash_flow_statements,
        source="screener_excel_export",
    )


def fetch_financial_statements_from_screener(source: FileSource, filename: str | None = None) -> FinancialStatements:
    """The only function ui/tab_financials.py should call: parse + adapt in
    one step. Deliberately mirrors the old
    financials.extraction.fetch_financial_statements call shape closely
    enough that the swap in ui/tab_financials.py is a one-line change - see
    docs/PRD_ingestion_and_extraction.md."""
    screener_financials = parse_screener_export(source, filename=filename)
    return to_financial_statements(screener_financials)


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)

    if len(sys.argv) != 2:
        print("Usage: python -m financials.data_engine <path-to-screener-export.xlsx>")
        raise SystemExit(1)

    statements = fetch_financial_statements_from_screener(sys.argv[1])
    print(
        f"\n{len(statements.income_statements)} income statement period(s), "
        f"{len(statements.balance_sheets)} balance sheet period(s), "
        f"{len(statements.cash_flow_statements)} cash flow period(s)\n"
    )
    for inc in statements.income_statements:
        print(inc)
