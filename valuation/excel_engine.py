"""
Step 3: Audit-Ready Excel Model - the openpyxl bridge between Streamlit's
assumption sliders and template_dcf.xlsx.

Core guarantee: this module writes ONLY to cells registered as named input
ranges. It never writes to, computes, or overwrites a formula cell - every
number an analyst sees beyond the raw inputs is produced by the template's
own Excel formulas, so the workbook stays auditable and recalculates
correctly when reopened in Excel (Master Plan Step 3: "Audit-Ready Excel
Model... preserving native Excel formula linkages").

The formula-preservation guarantee depends on one non-obvious openpyxl
detail: the workbook must be loaded with data_only=False (the default).
data_only=True replaces every formula cell's `.value` with its last
*cached* result and DISCARDS the formula string entirely - saving a
workbook loaded that way silently converts every formula to a static
number. This module passes data_only=False explicitly rather than relying
on the default silently staying correct across openpyxl versions.
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

import openpyxl
from openpyxl.worksheet.worksheet import Worksheet

import config

# Maps assumption variable names (as produced by valuation/assumption_engine.py
# and entered via ui/tab_valuation.py's sliders) -> named ranges expected to
# already exist in assets/templates/template_dcf.xlsx, pointing at input
# cells only. Extend as the template grows - see assets/templates/README.md
# for the full named-range contract. Note "Shares Outstanding" has no "(mn)"
# suffix - see valuation/damodaran_rules.py's module docstring on units.
NAMED_RANGE_MAP: dict[str, str] = {
    "WACC": "input_wacc",
    "Terminal Growth Rate": "input_terminal_growth",
    "Free Cash Flow Base": "input_fcf_base",
    "Shares Outstanding": "input_shares_outstanding",
}


class MissingNamedRangeError(Exception):
    """Raised when the template doesn't define a named range this module
    needs to write to. Distinct from a silent no-op so template/code drift
    (e.g. someone renamed a range in Excel) fails loudly instead of quietly
    writing nothing and shipping a stale model."""

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__(
            f"template_dcf.xlsx is missing named range(s): {', '.join(missing)}. "
            f"See assets/templates/README.md for the required named-range contract."
        )


def _resolve_input_cell(workbook: openpyxl.Workbook, named_range: str) -> tuple[Worksheet, str]:
    defined_name = workbook.defined_names[named_range]
    destinations = list(defined_name.destinations)
    if len(destinations) != 1:
        raise ValueError(
            f"Named range '{named_range}' must point at exactly one cell "
            f"(found {len(destinations)}) - multi-cell input ranges aren't supported."
        )
    sheet_name, cell_ref = destinations[0]
    return workbook[sheet_name], cell_ref.replace("$", "")


def populate_dcf_template(
    assumptions: dict[str, float],
    output_path: Path,
    *,
    template_path: Path | None = None,
) -> Path:
    """Write `assumptions` into template_dcf.xlsx's designated input cells
    and save to `output_path`. Never touches any cell that isn't in
    NAMED_RANGE_MAP's target list, so every formula in the template - DCF
    math, ratio calcs, charts - survives untouched. `template_path` is
    overridable so tests can point this at a throwaway fixture instead of
    the real template (see tests/test_excel_engine.py).
    """
    template_path = template_path or config.TEMPLATE_DCF_PATH
    if not template_path.exists():
        raise FileNotFoundError(
            f"Template not found at {template_path}. Add your pre-formatted "
            f"template_dcf.xlsx there first - see assets/templates/README.md."
        )

    # data_only=False is the non-negotiable part - see module docstring.
    workbook = openpyxl.load_workbook(template_path, data_only=False)

    missing = [
        NAMED_RANGE_MAP[var]
        for var in assumptions
        if var in NAMED_RANGE_MAP and NAMED_RANGE_MAP[var] not in workbook.defined_names
    ]
    if missing:
        raise MissingNamedRangeError(missing)

    for var_name, value in assumptions.items():
        named_range = NAMED_RANGE_MAP.get(var_name)
        if named_range is None:
            continue  # not every assumption necessarily has a template slot yet
        sheet, cell_ref = _resolve_input_cell(workbook, named_range)
        sheet[cell_ref] = value

    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output_path)
    return output_path


def export_for_download(ticker: str, assumptions: dict[str, float]) -> Path:
    """Convenience wrapper for ui/tab_valuation.py's download button: builds
    a ticker + timestamp-scoped output filename under data/ so repeated
    exports (different tickers, or re-exports of the same ticker) never
    collide or silently overwrite each other. Known limitation: exported
    files accumulate under data/ with no cleanup - acceptable for now since
    data/ is gitignored runtime state, tracked in
    docs/PRD_valuation_workbench_and_excel_engine.md as a follow-up."""
    timestamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = config.DATA_DIR / f"dcf_model_{ticker}_{timestamp}.xlsx"
    return populate_dcf_template(assumptions, output_path)
