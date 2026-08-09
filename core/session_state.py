"""
Single source of truth for st.session_state.

Design contract (V8 Master Plan, Section 5 - "Session State Caching /
Quota Protection"):

  1. init_session_state() runs once at the top of app.py, before any widget
     is instantiated. It is idempotent: every key is only set if missing,
     so Streamlit reruns - which fire on *every* widget interaction,
     including slider drags - never reset data that was already fetched.

  2. Nothing under ui/ or the domain packages is allowed to call Gemini (or
     re-parse a financial document) directly from a render function. Every
     such call goes through get_or_fetch(), which physically cannot re-run
     a fetch once its key already holds a value, short of an explicit
     invalidate() from a user-initiated button.

  3. The Assumption Engine's sliders (ui/tab_valuation.py) live inside an
     st.form. Streamlit only reruns the script on form submission, not on
     every drag, so moving a slider doesn't even trigger a rerun - let
     alone an API call. get_or_fetch is the second, independent layer of
     protection on top of that.

  4. Not everything needs get_or_fetch. Cheap, deterministic, non-API work
     (e.g. valuation/damodaran_rules.run_dcf) is fine to recompute on every
     explicit user action (a form submit) - get_or_fetch exists specifically
     to protect expensive/quota-limited calls (Gemini, document parsing),
     not all computation.

Convention: every key below whose default is `None` is a "fetched payload"
key and must only ever be written to via get_or_fetch() or invalidate() -
never assigned to directly from UI code.
"""
from __future__ import annotations

from typing import Callable, TypeVar

import streamlit as st

T = TypeVar("T")

_DEFAULTS: dict[str, object] = {
    # --- ingestion (Step 1) ---
    "ticker": "",
    "uploaded_report_bytes": None,
    "uploaded_report_name": None,
    # V9: Screener.in Excel export - the deterministic financials path.
    "uploaded_screener_bytes": None,
    "uploaded_screener_name": None,
    # --- fetched/cached payloads (default MUST stay None - see docstring) ---
    "company_overview": None,
    "qualitative_analysis": None,  # V9 Step 2b - ingestion.qualitative's moat/risk output
    "financial_statements": None,
    "financial_ratios": None,
    "valuation_assumptions": None,
    "dcf_output": None,
    "reverse_dcf_output": None,
    "reverse_dcf_error": None,
    "excel_export_path": None,
    "strategy_thesis": None,
    "strategy_topic": None,
    # Commodity tracking is deliberately NOT ticker-scoped - a raw-material
    # price trend doesn't change just because the user switched which
    # company they're researching, so these two keys are intentionally
    # absent from reset_for_new_ticker()'s and app.py's invalidation lists.
    "commodity_topic": None,
    "commodity_trend": None,
    # --- notebook (Section 4) ---
    "notebook_entries": [],
    # --- control flow / diagnostics ---
    "active_ticker_at_last_fetch": None,
    "fetch_errors": {},
    "fetch_call_count": 0,
}


def init_session_state() -> None:
    """Idempotent. Call once at the top of app.py, before any st.tabs/
    st.slider/etc. call."""
    for key, default in _DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = default


def get_or_fetch(cache_key: str, fetch_fn: Callable[[], T], *, force: bool = False) -> T | None:
    """Return st.session_state[cache_key], computing it via fetch_fn() only
    if it is currently None (or force=True from an explicit user action).

    This is the ONLY sanctioned way to call anything that hits the Gemini
    API or re-parses a financial document. Streamlit reruns the whole
    script top-to-bottom on every widget interaction - calling fetch_fn()
    directly inside a render function would re-trigger it on every slider
    nudge. Gating it behind a session_state check that only fires once is
    what prevents that.
    """
    if cache_key not in st.session_state:
        raise KeyError(
            f"'{cache_key}' has no registered default - add it to "
            f"core.session_state._DEFAULTS before calling get_or_fetch()."
        )

    if force or st.session_state[cache_key] is None:
        with st.spinner(f"Fetching {cache_key.replace('_', ' ')}..."):
            try:
                st.session_state[cache_key] = fetch_fn()
                st.session_state["fetch_call_count"] += 1
                st.session_state["fetch_errors"].pop(cache_key, None)
            except Exception as exc:  # noqa: BLE001 - surface to the UI, don't crash the app
                st.session_state["fetch_errors"][cache_key] = str(exc)
                st.error(f"Failed to fetch {cache_key.replace('_', ' ')}: {exc}")
                return None
    return st.session_state[cache_key]


def invalidate(*cache_keys: str) -> None:
    """Explicit, user-initiated cache bust (e.g. a 'Re-run' button). This -
    together with reset_for_new_ticker() - is the only other sanctioned way
    a fetch is allowed to happen again."""
    for key in cache_keys:
        if key in _DEFAULTS:
            st.session_state[key] = _DEFAULTS[key]
        else:
            st.session_state.pop(key, None)


def reset_for_new_ticker(new_ticker: str) -> None:
    """Switching tickers must invalidate every downstream cached payload -
    otherwise the Financials/Valuation tabs would silently keep showing the
    previous company's data."""
    if st.session_state.get("active_ticker_at_last_fetch") == new_ticker:
        return
    invalidate(
        "company_overview",
        "qualitative_analysis",
        "financial_statements",
        "financial_ratios",
        "valuation_assumptions",
        "dcf_output",
        "reverse_dcf_output",
        "reverse_dcf_error",
        "excel_export_path",
        "strategy_thesis",
    )
    st.session_state["ticker"] = new_ticker
    st.session_state["active_ticker_at_last_fetch"] = new_ticker
