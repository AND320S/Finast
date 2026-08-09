"""Unit tests for valuation/excel_engine.py's formula-preservation
guarantee. Run with: pytest"""
from pathlib import Path

import openpyxl
import pytest
from openpyxl.workbook.defined_name import DefinedName

from valuation.excel_engine import MissingNamedRangeError, populate_dcf_template


@pytest.fixture
def template_with_formula(tmp_path: Path) -> Path:
    """A minimal stand-in for template_dcf.xlsx: one named input cell
    feeding one formula cell, so the test can assert the formula string
    survives a write to the input cell."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["B2"] = 1000  # input_fcf_base - the cell excel_engine.py will overwrite
    ws["B3"] = "=B2*1.1"  # a formula that depends on the input cell
    wb.defined_names["input_fcf_base"] = DefinedName("input_fcf_base", attr_text=f"'{ws.title}'!$B$2")
    path = tmp_path / "template_dcf.xlsx"
    wb.save(path)
    return path


def test_writes_input_cell_without_touching_formula(template_with_formula, tmp_path):
    output_path = tmp_path / "output.xlsx"
    populate_dcf_template({"Free Cash Flow Base": 2500}, output_path, template_path=template_with_formula)

    result = openpyxl.load_workbook(output_path, data_only=False)
    ws = result.active
    assert ws["B2"].value == 2500  # input cell updated
    assert ws["B3"].value == "=B2*1.1"  # formula string untouched - not overwritten, not evaluated


def test_unmapped_assumption_is_skipped_not_errored(template_with_formula, tmp_path):
    output_path = tmp_path / "output.xlsx"
    # "Some Unrelated Variable" has no entry in NAMED_RANGE_MAP - must be a
    # silent no-op, not a crash, since not every assumption necessarily has
    # a template slot yet.
    populate_dcf_template(
        {"Free Cash Flow Base": 2500, "Some Unrelated Variable": 42},
        output_path,
        template_path=template_with_formula,
    )
    result = openpyxl.load_workbook(output_path, data_only=False)
    assert result.active["B2"].value == 2500


def test_missing_named_range_raises_loudly(tmp_path):
    wb = openpyxl.Workbook()
    path = tmp_path / "template_dcf.xlsx"
    wb.save(path)

    with pytest.raises(MissingNamedRangeError):
        populate_dcf_template({"WACC": 9.5}, tmp_path / "out.xlsx", template_path=path)


def test_missing_template_file_raises_file_not_found(tmp_path):
    with pytest.raises(FileNotFoundError):
        populate_dcf_template({"WACC": 9.5}, tmp_path / "out.xlsx", template_path=tmp_path / "nonexistent.xlsx")
