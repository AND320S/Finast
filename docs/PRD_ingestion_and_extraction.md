# PRD: Step 1 — Automated Data Ingestion & Step 2 — Financial Extraction (V9: Screener-Complemented Pivot)

Deep-dive spec for the two pipeline stages between "user uploads a Screener.in export + optionally an annual report PDF" and "validated financials are safe to use for ratios and valuation." Companion to `../SPEC.md` (repo-wide architecture) — this document covers `financials/data_engine.py`, `ingestion/extraction.py`, `ingestion/qualitative.py`, `financials/validation.py`, and the UI wiring in `ui/tab_financials.py` / `ui/tab_overview.py`.

**Supersedes the V8 version of this document.** V8 asked pdfplumber to detect tables in an annual report PDF and asked Gemini to reconstruct financial statements from them. That pipeline (`ingestion/parser.py`, `financials/extraction.py`, `ingestion/pdf_extractor.py`, `tests/test_parser.py`) has been deleted, not deprecated-in-place — there is no pdfplumber import left anywhere in this repository.

## 1. Why We Pivoted

PDF table extraction with pdfplumber is brittle against merged cells and multi-column annual report layouts, and asking an LLM to retype financial figures out of whatever pdfplumber managed to extract introduces a non-zero hallucination rate on exactly the numbers a valuation model can least afford to get wrong. Meanwhile, Screener.in already publishes ten years of clean, audited-statement-derived P&L, Balance Sheet, and Cash Flow data in a structured Excel export. Reading that with pandas is deterministic, free, and 100% accurate to the source — Gemini's role narrows to what LLMs are actually good at: reading prose (MD&A, risk factors, notes to accounts) and surfacing qualitative judgment that pandas cannot compute. Gemini is never asked to transcribe or estimate a number anywhere in this document.

The Master Plan's own framing is still the acceptance bar for the validation half of this PRD: *"If validation fails, halt financial model generation and alert the user rather than processing corrupted data."*

**Note on model version.** Both remaining Gemini call sites in this PRD (`ingestion/extraction.py`, `ingestion/qualitative.py`) resolve their model via `config.GEMINI_FLASH_MODEL`, which defaults to a current Flash-tier model rather than the Master Plan's original "Gemini 1.5 Flash" (retired — see `SPEC.md` §2). Nothing in this document is model-version-specific beyond that config lookup.

## 2. Two Independent Ingestion Lanes

```
Screener .xlsx     --> financials/data_engine.py (pandas)        --> FinancialStatements --> st.session_state["financial_statements"]
Annual Report .pdf --> ingestion/extraction.py   (Gemini, native) --> CompanyOverview     --> st.session_state["company_overview"]
Annual Report .pdf --> ingestion/qualitative.py  (Gemini, native) --> QualitativeAnalysis  --> st.session_state["qualitative_analysis"]
```

The Excel lane and the two PDF lanes are uncoupled — uploading only one of the two files still produces a usable tab. `app.py`'s sidebar has two independent `st.file_uploader` widgets; each one's bytes only invalidate the session-state keys it actually feeds (see `SPEC.md` §4 and `app.py`'s `_render_sidebar()`). The Excel lane makes zero network calls and is fully unit-testable offline; the two PDF lanes both go through Gemini's native PDF understanding (`core/gemini_client.py`'s `generate_structured_from_document()`) — no local PDF text or table extraction happens anywhere in this codebase.

## 3. Step 1 — Ingestion (PDF → Gemini, qualitative only)

### 3.1 Why two separate PDF call sites instead of one

`ingestion/extraction.py`'s `fetch_company_overview()` (product lines, revenue segmentation, competitors, market share) and `ingestion/qualitative.py`'s `fetch_qualitative_analysis()` (moats, risks, management commentary) are deliberately separate modules with separate `response_schema` targets, even though both read the same uploaded PDF. They answer different research questions, are cached under different session-state keys (`company_overview` vs. `qualitative_analysis`) so re-running one doesn't burn a Gemini call re-running the other, and — per `core/schemas.py`'s wrapper-model convention — each stamps its own pipeline metadata (`ticker`, `extracted_at`) after the call returns rather than trusting the LLM's echo.

### 3.2 Native document understanding, not extracted text

Both call sites pass the raw uploaded PDF bytes straight through to `core/gemini_client.generate_structured_from_document()`, which uploads the file via Gemini's Files API and polls until it reports `ACTIVE` before generating:

```python
def generate_structured_from_document(
    *, model: str, document_bytes: bytes, prompt: str, response_schema: type[SchemaT],
    document_mime_type: str = "application/pdf", system_instruction: str | None = None,
    temperature: float = 0.2,
) -> SchemaT:
    uploaded = upload_document(document_bytes, mime_type=document_mime_type)
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json", response_schema=response_schema,
        system_instruction=system_instruction, temperature=temperature,
    )
    response = _call_gemini(model=model, contents=[uploaded, prompt], cfg=cfg)
    return _parse_response(response, response_schema)
```

This is why `ingestion/pdf_extractor.py` no longer exists: Gemini's vision-based document understanding reads text, tables, charts, and layout directly from the PDF (up to 1000 pages / 50MB), which is strictly more capable than pdfplumber's text-flattening ever was, and removes an entire dependency and failure mode. `upload_document()` polls `client.files.get(name=...)` for up to 60 seconds (30 attempts × 2s) before raising — sized for a large scanned annual report, not the common case. The upload step is *not* wrapped in `core/gemini_client`'s tenacity retry policy (only the `generate_content` call is); a transient upload failure currently just raises. That is a known, accepted gap, not an oversight.

### 3.3 Qualitative-only guardrail for moats & risks

`ingestion/qualitative.py`'s prompt explicitly forbids Gemini from stating, estimating, or restating any financial figure, ratio, or number, even one visibly present in the document — financial data belongs exclusively to Step 2 below. `RiskFactor` and `MoatFactor` (`core/schemas.py`) both require an `evidence` field: a direct quote or close paraphrase from the source document, so every claim is traceable back to something the model actually read rather than invented.

```python
class MoatFactor(BaseModel):
    category: Literal["cost_advantage", "network_effect", "intangible_assets", "switching_costs",
                       "efficient_scale", "brand", "distribution", "other"]
    description: str
    evidence: str
    strength: Literal["weak", "moderate", "strong"]

class RiskFactor(BaseModel):
    category: Literal["regulatory", "competitive", "financial", "operational",
                       "governance", "macro", "concentration", "other"]
    description: str
    evidence: str
    severity: Literal["low", "medium", "high"]
```

`fetch_qualitative_analysis(ticker, report_bytes)` requires `report_bytes` (not `Optional`, unlike `fetch_company_overview`) — there is nothing to ground an "evidence" quote in without a source document, so `ui/tab_overview.py` only calls it once a PDF has actually been uploaded, and shows an `st.info()` prompt otherwise rather than calling it with nothing to read.

## 4. Step 2 — Financial Extraction (Screener .xlsx → pandas, deterministic)

### 4.1 Input contract

A single `.xlsx` file — the file produced by clicking **Export to Excel** on any company page on screener.in. That workbook contains one primary sheet (conventionally named `Data Sheet`) with every section — Profit & Loss, a few compounded-growth mini-tables, Balance Sheet, Cash Flow, Ratios, Quarters, and Shareholding Pattern — stacked vertically. Column A holds row labels; the row directly under each section header holds period labels (`Mar 2016 … Mar 2025`, plus `TTM` for the P&L only); sections are separated by a blank row.

### 4.2 Parsing strategy (`financials/data_engine.py`)

The parser does not hardcode row positions (those shift as more years accumulate). It scans column A for known section-header text (`PROFIT & LOSS`, `BALANCE SHEET`, `CASH FLOW`, plus `RATIOS` / `QUARTERS` / `SHAREHOLDING PATTERN` reserved purely as boundary markers), reads the row immediately below each header as period labels, and collects data rows until the next blank column-A cell or the next recognised header — whichever comes first. This is what keeps a "Compounded Sales Growth" mini-table from silently leaking into the P&L block, without needing to enumerate every non-statement section Screener might emit.

```python
def parse_screener_export(source: FileSource, filename: str | None = None) -> ScreenerFinancials:
    """Returns ScreenerFinancials: profit_loss / balance_sheet / cash_flow,
    each a DataFrame indexed by line item with one column per period."""
```

Numeric cells are cleaned by stripping thousands separators, `%`, and the ₹ symbol, then cast to `float`; a cell that still can't be parsed becomes `None` rather than raising, so one malformed cell doesn't abort the whole import. Percentage rows (e.g. `OPM %`) are stored as the plain number Screener displays (`23.4`, meaning 23.4%), not rescaled to a 0–1 fraction. `ScreenerParseError` (a `ValueError` subclass) carries a user-facing message naming the missing section or malformed structure — it's caught generically by `core.session_state.get_or_fetch()`'s existing `except Exception` and shown via `st.error()`, so no UI-side error handling changed at all.

### 4.3 The adapter: raw DataFrames → `core.schemas.FinancialStatements`

`parse_screener_export()`'s output (`ScreenerFinancials`) is Screener's own shape: line-item × period DataFrames. `financials/ratios.py`, `financials/validation.py`, and `ui/tab_financials.py` all already speak a different, fixed-field shape — `core.schemas.FinancialStatements` (`list[IncomeStatement]` / `list[BalanceSheet]` / `list[CashFlowStatement]`, one instance per fiscal year). `to_financial_statements()` adapts one into the other so none of those three files needed to change beyond swapping which function populates `financial_statements` in session state.

**The one mapping decision that actually matters:** `core.schemas.BalanceSheet` models the guardrail equation `total_assets == total_liabilities + total_equity`. Screener's own **"Total Liabilities"** row is *not* `total_liabilities` in that sense — it's the Sources-of-Funds grand total (`Equity Share Capital + Reserves + Borrowings + Other Liabilities`), i.e. it already includes equity, and is Screener's own mirror of its "Total Assets" row. Mapping it straight into `total_liabilities` would double-count equity and fail the balance guardrail on *every single import*, not just edge cases. The adapter therefore computes:

```python
total_equity = equity_share_capital + reserves
total_liabilities = (borrowings or 0.0) + (other_liabilities or 0.0)  # NOT Screener's own "Total Liabilities" row
total_assets = <Screener's "Total Assets" row, used as-is>
```

`tests/test_data_engine.py::test_adapted_balance_sheets_satisfy_the_deterministic_guardrail` is the regression test for exactly this — it runs the real `financials.validation.check_balance_sheet()` against adapted output and asserts every period balances.

Fields Screener doesn't break out at this granularity are left `None` rather than guessed: `cost_of_goods_sold` / `gross_profit` (Screener's P&L only has a single netted "Expenses" line), `cash_and_equivalents` (bundled into "Other Assets"), `capital_expenditures` / `free_cash_flow` (capex isn't separated from investing activity in Screener's standard Cash Flow section). `ebitda` *is* derivable (`Operating Profit + Depreciation`) and is computed. The P&L's `TTM` column becomes a `fiscal_year="TTM"` income statement entry with no matching balance sheet — `financials/ratios.py` already handles a period with no matching `BalanceSheet` gracefully (ROIC/D-to-E come back `None`, margins still compute), so this is expected behavior, not a bug, and is covered by `test_ttm_income_statement_has_no_matching_balance_sheet`.

`FinancialStatements.source` is stamped `"screener_excel_export"` — see `core/schemas.py` for the full set of legal values, including the two legacy ones kept only so previously-cached session data still validates.

### 4.4 Public API

```python
def fetch_financial_statements_from_screener(source: FileSource, filename: str | None = None) -> FinancialStatements:
    """parse_screener_export() + to_financial_statements() in one call -
    the only function ui/tab_financials.py should call."""
```

`source` accepts a path, raw `bytes`, or an open binary file/buffer — `ui/tab_financials.py` passes `st.session_state["uploaded_screener_bytes"]` (raw bytes from `st.file_uploader(...).getvalue()`) directly.

## 5. Deterministic Validation (unchanged mechanism, now pandas-sourced)

$$\text{Total Assets} - (\text{Total Liabilities} + \text{Total Equity}) = 0$$

`financials/validation.py` did not change in this pivot — `check_balance_sheet()` and the halt-on-failure `enforce_balance_sheet_integrity()` / `BalanceSheetIntegrityError` all work exactly as before, in plain Python over `BalanceSheet` objects, never delegated to the LLM. What changed is *how trustworthy a failure signal is*: a V8 balance mismatch could mean either a genuinely inconsistent filing or a pdfplumber/Gemini misread; a V9 mismatch, since the figures are read directly from Screener's cells, much more reliably means the adapter's field mapping (§4.3) needs a second look or the export itself is non-standard (e.g. a bank/NBFC layout — see §7). "= 0" is still enforced within `config.BALANCE_SHEET_TOLERANCE_PCT` (default 0.5%) rather than bit-for-bit, because the source annual report itself is usually rounded to the nearest lakh/crore.

`ui/tab_financials.py`'s halt path — `st.error` + failing-year detail + a disabled ratio engine + a `return` before `compute_ratios()` is ever called — is unchanged from V8; see `financials/validation.py` and `ui/tab_financials.py` directly for the exact code, it is not reproduced a second time here.

## 6. End-to-End Data Flow

```mermaid
flowchart TD
    A1[User uploads Screener .xlsx] --> B1["financials/data_engine.py<br/>parse_screener_export()"]
    B1 --> C1["ScreenerFinancials: raw line-item x period DataFrames"]
    C1 --> D1["to_financial_statements()<br/>Sources-of-Funds decomposition"]
    D1 --> E1["FinancialStatements cached in st.session_state"]
    E1 --> F{"enforce_balance_sheet_integrity()"}
    F -- balanced --> G["financials/ratios.py<br/>ROIC, D/E, margins"]
    F -- unbalanced --> H["BalanceSheetIntegrityError raised"]
    H --> I["UI halts: st.error + return<br/>ratio engine never runs"]

    A2[User uploads Annual Report PDF] --> J["core/gemini_client.py<br/>upload_document() -> ACTIVE"]
    J --> K1["ingestion/extraction.py<br/>fetch_company_overview()"]
    J --> K2["ingestion/qualitative.py<br/>fetch_qualitative_analysis()"]
    K1 --> L1["CompanyOverview cached"]
    K2 --> L2["QualitativeAnalysis cached"]
```

The two halves of this diagram share no nodes — a Screener-only session still gets validated financials and ratios with no PDF at all; a PDF-only session still gets Company Overview and Moats & Risks with no financials tab content beyond the "upload a Screener export" prompt.

## 7. Testing & Acceptance Criteria

`tests/test_data_engine.py` covers: parsing all three statements out of a synthetic workbook with correct period columns and cleaned numeric values (commas, `%`, negatives); the "Compounded Sales Growth" mini-table and "Ratios" section not leaking into adjacent blocks; a missing-section workbook raising `ScreenerParseError` naming the missing section; a non-Screener workbook raising a distinct, clear error; the `TTM`-column-has-no-balance-sheet behavior; and — the acceptance criterion that matters most for this PRD — adapted balance sheets passing the real `financials.validation.check_balance_sheet()` guardrail. `tests/test_validation.py` (unchanged) still covers both validation entry points independently of where the `BalanceSheet` objects came from. Run with `pytest` from the repo root.

There is deliberately no test file for `ingestion/extraction.py` or `ingestion/qualitative.py` yet — both are thin prompt-construction wrappers around `core.gemini_client`, which itself has no test coverage (calling the real Gemini API in a unit test is out of scope here); this mirrors the pre-existing gap around `financials/extraction.py`'s test coverage before it was deleted; see `SPEC.md` §5.

## 8. Known Limitations / Follow-ups

Screener's Balance Sheet template used here (`Equity Share Capital` / `Reserves` / `Borrowings` / `Other Liabilities` / `Total Assets`) is the standard non-financial-company layout; banks and NBFCs get a different Screener template (e.g. deposits in place of some of these rows), which `financials/data_engine.py` does not special-case yet — importing a bank's export will likely raise `ScreenerParseError` for a missing/renamed row rather than silently producing wrong numbers, which is the safe failure mode but not a graceful one. `cost_of_goods_sold`, `gross_profit`, `cash_and_equivalents`, `capital_expenditures`, and `free_cash_flow` are always `None` from this path — Screener's standard export doesn't break them out at the granularity `core.schemas` defines, and no attempt is made to approximate them. There is no cross-check that the uploaded Screener file's company matches the ticker typed into the sidebar — Screener exports don't carry the NSE/BSE symbol in an easily-matchable field, and a fuzzy name/ticker match seemed more likely to produce false-positive warnings than catch real mistakes; this is a candidate for a future pass. `upload_document()`'s upload step is not retried on transient failure (§3.2). Ratios, Quarters, Shareholding Pattern, and the compounded-growth mini-tables are recognised as section *boundaries* by `financials/data_engine.py` but not themselves extracted — `SECTION_ALIASES` is written so adding e.g. `extract_ratios()` later is a small addition, not a rewrite.
