"""Deprecated - superseded by valuation/excel_engine.py.

Kept as a re-export shim only. excel_engine.py adds MissingNamedRangeError
(fails loudly instead of silently skipping a missing range), an explicit
data_only=False guarantee, a testable `template_path` override, and the
"Shares Outstanding" naming fix (was "Shares Outstanding (mn)" here - see
valuation/damodaran_rules.py's module docstring on units). Nothing in this
repo imports this module; it exists only so an external reference written
against the old path doesn't hard-fail.
"""
from __future__ import annotations

from valuation.excel_engine import NAMED_RANGE_MAP, populate_dcf_template  # noqa: F401
