# PRD: Step 3 — Valuation Workbench & Excel Engine

Deep-dive spec for the deterministic math and Excel export layer that sits between validated financials (Step 2) and the analyst's final call. Companion to `../SPEC.md` (repo-wide architecture) and `PRD_ingestion_and_extraction.md` (Steps 1-2) — this document covers `valuation/damodaran_rules.py`, `valuation/assumption_engine.py`, `valuation/excel_engine.py`, and the UI wiring in `ui/tab_valuation.py`.

## 1. Purpose

Step 3 turns validated financials into an intrinsic-value estimate two ways — a forward DCF (assume growth, solve for value) and a reverse DCF (assume the market's price is correct, solve for the growth it implies) — and exports the resulting assumptions into an audit-ready Excel model whose own formulas do the recalculation, not Python. Per the Master Plan: *"Populates variables into a pre-formatted template_dcf.xlsx via OpenPyXL, preserving native Excel formula linkages"* and *"Smart Defaults (Anti-Fatigue): Automatically applies 3-year historical fallback averages for unstated variables to avoid stopping execution unnecessarily."*

## 2. Ratio Engine (reused, not duplicated)

Item 1 of this PRD's scope asks for ROIC, Operating Margin, and Debt-to-Equity calculations. Those already exist in `financials/ratios.py::compute_ratios()` (Step 2) and are reused here rather than re-implemented — Step 3 consumes their output as valuation input (D/E informs a capital-structure-aware WACC once that's built out in Phase 2; ROIC and margins ground the Gemini assumption recommendations below) rather than needing its own parallel ratio math. Duplicating that logic inside `valuation/` would create two sources of truth for the same numbers. The one open item, tracked rather than fixed here: `compute_ratios()`'s ROIC is a simplified operating-income proxy, not a properly tax-adjusted NOPAT figure, because `IncomeStatement` doesn't currently carry a tax-expense field — see §7.

## 3. Forward DCF

`valuation/damodaran_rules.run_dcf()` — unchanged math from the original scaffold, single-stage Gordon Growth:

```python
terminal_value = fcf_estimate * (1 + terminal_growth) / (wacc - terminal_growth)
intrinsic_value_per_share = terminal_value / shares_out
```

with a guardrail that nudges `terminal_growth` to `wacc - 0.5pp` whenever an assumption combination would otherwise divide by zero or go negative. This is pure deterministic math with no LLM call, so — per `core/session_state.py`'s "not everything needs `get_or_fetch`" convention — it's meant to re-run on every assumption-form submission, not be cached.

**Bug fixed in this pass:** the assumption variable was previously named `"Shares Outstanding (mn)"` while `Free Cash Flow Base` is extracted in raw reporting-currency units (Step 2's extraction prompt says "plain numbers," not "in millions"). Dividing a raw-currency terminal value by a millions-scaled share count silently produces a per-share value off by a factor of ~1,000,000 — the kind of bug that looks plausible enough at a glance to ship. Fixed by renaming to plain `"Shares Outstanding"` everywhere (`damodaran_rules.py`, `assumption_engine.py`, `excel_engine.py`'s named-range map, `ui/tab_valuation.py`) and sourcing the fallback from `ingestion/market_data.py`'s yfinance snapshot, which already returns a raw share count.

## 4. Reverse DCF

`valuation/damodaran_rules.run_reverse_dcf()` — new. Holds WACC, FCF Base, and Shares Outstanding fixed at the same values as the forward model, takes the *current market price* as given, and solves the Gordon Growth equation backwards for the perpetual growth rate the market is implicitly pricing in.

**Derivation.** The forward model says `price = [FCF·(1+g) / (WACC−g)] / shares`. Let `M = price · shares` (implied total market value). Then:

$$M(WACC - g) = FCF(1+g) \quad\Rightarrow\quad g = \frac{M \cdot WACC - FCF}{M + FCF}$$

```python
implied_market_value = current_price * shares_out
implied_growth = (implied_market_value * wacc - fcf_estimate) / (implied_market_value + fcf_estimate)
```

Two checks on the result, not one: `is_mathematically_valid` (`implied_growth < WACC`, required for the Gordon Growth model to be finite at all) is a hard math constraint; `plausibility_note` (implied growth above `config.REVERSE_DCF_PLAUSIBILITY_CEILING_PCT`, default 6% as a rough long-run global nominal GDP proxy) is a softer economic sanity flag. A result can be mathematically valid and still implausible — that's the useful case, not an edge case: it means the market is pricing in growth that would be unusual to sustain forever, which is exactly the kind of thing a reverse DCF is for surfacing. Raises `ValueError` (not silently returning a zero/null result) if no current market price is available at all, since the whole calculation is undefined without one.

`tests/test_damodaran_rules.py::test_forward_and_reverse_dcf_are_self_consistent` is the load-bearing test here: it runs the forward DCF, feeds its output price back into the reverse DCF, and asserts the recovered implied growth rate matches the original terminal growth assumption to within 0.05pp — proof the two functions solve the same equation in opposite directions rather than drifting apart under refactoring.

## 5. Smart Defaults — per-variable, not one-size-fits-all

`valuation/assumption_engine.build_smart_defaults()` was previously computing 3-year averages of *ratios* (margins, ROIC, D/E) that don't directly map onto what `run_dcf` needs (WACC, Terminal Growth, FCF Base, Shares Outstanding) — a real gap, now closed. The redesigned version picks a different fallback strategy per variable because "3-year historical average" is not a coherent concept for all four:

Free Cash Flow Base gets a genuine 3-year historical average (`_average_free_cash_flow`), falling back to `operating_cash_flow − |capex|` for any year where `free_cash_flow` itself wasn't explicitly extracted — FCF is noisy year to year, so averaging is the right tool. Terminal Growth Rate deliberately does *not* average the company's own historical growth — extrapolating a company's own growth to infinity is a standard DCF mistake — and instead falls back to a flat, conservative macro constant (`config.DEFAULT_TERMINAL_GROWTH_PCT`, default 3%), per Damodaran's convention that terminal growth shouldn't exceed the long-run economy growth rate. WACC is not a historical-average concept at all — it's a forward-looking cost-of-capital estimate — so it falls back to a flat conservative default (`config.DEFAULT_WACC_PCT`, default 10%); a proper CAPM build-up remains Phase 2 scope. Shares Outstanding falls back to the *current* count from `ingestion/market_data.py` (yfinance), not a historical average, since the share count from three years ago is actively the wrong number for a valuation computed today (buybacks, splits, dilution).

These defaults are then handed to Gemini as grounding context in `fetch_assumption_recommendations()`'s prompt — "use them as your starting point and only deviate with a clear justification" — rather than replacing the LLM call. The deterministic defaults are what prevents execution from ever halting on an unstated variable; the Gemini call is what (when available) improves on the flat defaults with company- and sector-specific judgment.

## 6. Excel Engine

`valuation/excel_engine.py` (new — supersedes `valuation/excel_writer.py`, kept only as a two-line re-export shim since nothing in the repo imported it yet). Two things make the "don't overwrite formulas" guarantee actually hold rather than just being a comment:

**`data_only=False` at load time.** This is the one openpyxl detail that will silently break the guarantee if missed: `load_workbook(path, data_only=True)` replaces every formula cell's `.value` with its last *cached* result and discards the formula string outright — saving a workbook loaded that way converts every formula in it to a static number, permanently. `excel_engine.py` passes `data_only=False` explicitly (not relying on it staying the default) and the module docstring calls this out directly so a future edit doesn't casually "simplify" it away.

**Named ranges, never raw cell references, and only from a fixed map.** `NAMED_RANGE_MAP` is the only path from an assumption variable to a writable cell; `populate_dcf_template()` iterates the *assumptions* dict and looks up each one in the map, so a variable with no mapping is silently skipped (not every assumption needs a template slot yet) rather than written somewhere unintended. If a variable *is* mapped but the workbook doesn't actually define that named range — template/code drift, e.g. someone renamed a range in Excel — `MissingNamedRangeError` is raised with the exact missing range names, rather than the write silently doing nothing. `assets/templates/README.md` is the source of truth for which named ranges the template must define (`input_wacc`, `input_terminal_growth`, `input_fcf_base`, `input_shares_outstanding`).

```python
workbook = openpyxl.load_workbook(template_path, data_only=False)
for var_name, value in assumptions.items():
    named_range = NAMED_RANGE_MAP.get(var_name)
    if named_range is None:
        continue
    sheet, cell_ref = _resolve_input_cell(workbook, named_range)
    sheet[cell_ref] = value
workbook.save(output_path)
```

`export_for_download()` wraps this for the Streamlit "Generate Excel Model" button: writes a ticker- and timestamp-scoped file under `data/` (already gitignored runtime state) so repeated exports never collide, then `ui/tab_valuation.py` reads it back as bytes for `st.download_button`.

`tests/test_excel_engine.py` builds a throwaway workbook with one named input cell feeding one formula cell, writes to it, reloads, and asserts the input cell's value changed *and* the formula cell's formula string is byte-for-byte unchanged — the actual guarantee, not just an absence-of-crash check. It also covers the missing-named-range and missing-template-file error paths, and confirms an assumption with no map entry is skipped rather than erroring.

## 7. UI wiring and session-state extensions

Three new derived outputs — `reverse_dcf_output`, `reverse_dcf_error`, `excel_export_path` — were added to `core/session_state.py::_DEFAULTS` and, critically, to *both* places that invalidate ticker-scoped caches: `reset_for_new_ticker()` and `app.py`'s new-upload invalidation block (added in the previous PRD pass). Missing either one would mean switching tickers leaves a stale reverse-DCF verdict or a download button pointing at the previous company's Excel file — the same bug class caught and fixed for `parsed_report` last time, applied proactively here instead of being found in a later verification pass.

The Excel export button lives outside the assumption `st.form`: clicking it triggers its own rerun but never recomputes assumptions or DCF math, since `slider_values` is rebuilt from currently-persisted widget state (not reset) on every render regardless of which button was clicked. It only serializes whatever is already sitting in session state.

## 8. Data Flow

```mermaid
flowchart TD
    A["Validated FinancialStatements + FinancialRatios<br/>(Step 2 output)"] --> B["build_smart_defaults()<br/>per-variable fallback logic"]
    B --> C["fetch_assumption_recommendations()<br/>Gemini Pro, grounded in the defaults"]
    C --> D["ValuationAssumptionSet cached in st.session_state"]
    D --> E["st.form sliders (ui/tab_valuation.py)"]
    E -- "Apply Assumptions" submit --> F["run_dcf()"]
    E -- "Apply Assumptions" submit --> G["run_reverse_dcf()"]
    F --> H["DCFOutput: intrinsic value/share, upside %"]
    G --> I["ReverseDCFOutput: implied growth %, plausibility note"]
    E -- "Generate Excel Model" click --> J["excel_engine.export_for_download()"]
    J --> K["template_dcf.xlsx copy with input cells written,<br/>all formulas untouched"]
```

## 9. Testing & Acceptance Criteria

`tests/test_damodaran_rules.py`: forward DCF against a hand-verified value; forward→reverse self-consistency (§4); the plausibility-ceiling flag triggers on an inflated price while `is_mathematically_valid` still correctly reports `True`; `ValueError` when no market price is available; the near-WACC terminal-growth guardrail keeps the model finite. `tests/test_excel_engine.py`: input-cell write with formula preservation (the acceptance criterion for item 2 of this PRD); an unmapped assumption is a no-op, not an error; a mapped-but-undefined named range raises `MissingNamedRangeError`; a missing template file raises `FileNotFoundError`. Run with `pytest` from the repo root.

## 10. Known Limitations / Follow-ups

`run_dcf`/`run_reverse_dcf` remain single-stage Gordon Growth models — no explicit multi-year FCF ramp, no CAPM-derived WACC, no country risk premium; all Phase 2 per the roadmap. `compute_ratios()`'s ROIC is still a simplified proxy pending a tax-expense field on `IncomeStatement` (§2). `export_for_download()` accumulates timestamped files under `data/` with no cleanup routine. `REVERSE_DCF_PLAUSIBILITY_CEILING_PCT` is a single global constant; a more rigorous version would scale it to the company's sector or country risk-free rate rather than one flat percentage for every ticker.
