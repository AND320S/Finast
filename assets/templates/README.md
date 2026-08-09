# DCF Excel Template

Place your pre-formatted `template_dcf.xlsx` in this directory.

`valuation/excel_engine.py` writes assumption values into **named ranges**
in this workbook rather than raw cell references, so the workbook's own
formulas stay intact and the model remains fully auditable and
recalculable in Excel. It loads the workbook with `data_only=False` and
only ever writes to cells in the table below - any formula elsewhere in
the workbook is guaranteed untouched.

Define these named ranges in the template before using Step 3's Excel
export:

| Named range | Expected content |
|---|---|
| `input_wacc` | WACC assumption input cell |
| `input_terminal_growth` | Terminal growth rate input cell |
| `input_fcf_base` | Base-year free cash flow input cell |
| `input_shares_outstanding` | Shares outstanding input cell (raw count, not millions) |

Each named range must point at exactly one cell. Extend `NAMED_RANGE_MAP`
in `valuation/excel_engine.py` as more assumption variables are added to
the template - a variable with no entry in the map is simply not written
(not an error); a variable in the map whose named range is missing from
the workbook raises `MissingNamedRangeError` rather than failing silently.
