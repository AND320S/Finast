"""
AI Fundamental Stock Analysis Agent - Streamlit entry point.

Run with:  streamlit run app.py
"""
from __future__ import annotations

import streamlit as st

import config
from core.session_state import init_session_state, invalidate, reset_for_new_ticker
from ui import tab_financials, tab_notebook, tab_overview, tab_strategy, tab_valuation

st.set_page_config(page_title=config.APP_TITLE, page_icon=config.APP_ICON, layout="wide")

# Must run before any widget is instantiated - see core/session_state.py.
init_session_state()


def _render_sidebar() -> None:
    with st.sidebar:
        st.title(f"{config.APP_ICON} {config.APP_TITLE}")

        ticker_input = st.text_input(
            "Ticker symbol",
            value=st.session_state["ticker"],
            placeholder="e.g. AAPL, RELIANCE.NS",
        )
        uploaded_report = st.file_uploader("Annual report (PDF, optional)", type=["pdf"])
        uploaded_screener = st.file_uploader(
            "Screener.in financials export (.xlsx, optional)",
            type=["xlsx"],
            help="screener.in -> company page -> Export to Excel. Powers the Financials tab (V9: pandas, not the LLM).",
        )

        if st.button("Run / Refresh Analysis", type="primary", use_container_width=True):
            # A freshly uploaded document invalidates its downstream caches
            # even if the ticker string didn't change - reset_for_new_ticker()
            # below only fires on a ticker change and would otherwise miss
            # "same ticker, new file". The two uploads are independent, so
            # each only invalidates what it actually feeds.
            if uploaded_report is not None:
                st.session_state["uploaded_report_bytes"] = uploaded_report.getvalue()
                st.session_state["uploaded_report_name"] = uploaded_report.name
                invalidate("company_overview", "qualitative_analysis")
            if uploaded_screener is not None:
                st.session_state["uploaded_screener_bytes"] = uploaded_screener.getvalue()
                st.session_state["uploaded_screener_name"] = uploaded_screener.name
                invalidate(
                    "financial_statements",
                    "financial_ratios",
                    "valuation_assumptions",
                    "dcf_output",
                    "reverse_dcf_output",
                    "reverse_dcf_error",
                    "excel_export_path",
                )
            if ticker_input:
                reset_for_new_ticker(ticker_input.strip().upper())
            st.rerun()

        st.divider()
        st.caption("Session diagnostics")
        st.metric("Fetches / API calls this session", st.session_state["fetch_call_count"])
        st.caption("This number should NOT increase when you move sliders in the Valuation tab.")
        if st.session_state["fetch_errors"]:
            with st.expander("⚠️ Fetch errors", expanded=False):
                for key, err in st.session_state["fetch_errors"].items():
                    st.write(f"**{key}**: {err}")

        if not config.GEMINI_API_KEY:
            st.warning("GEMINI_API_KEY is not set - see .env.example.")


def _render_tabs() -> None:
    overview_tab, financials_tab, valuation_tab, strategy_tab, notebook_tab = st.tabs(
        ["📊 Overview", "💰 Financials", "📈 Valuation Workbench", "🌍 Strategy & Macro", "📓 Notebook"]
    )
    with overview_tab:
        tab_overview.render()
    with financials_tab:
        tab_financials.render()
    with valuation_tab:
        tab_valuation.render()
    with strategy_tab:
        tab_strategy.render()
    with notebook_tab:
        tab_notebook.render()


def main() -> None:
    _render_sidebar()
    if st.session_state["ticker"]:
        st.header(f"Research: {st.session_state['ticker']}")
    else:
        st.header("AI Fundamental Stock Analysis Agent")
    _render_tabs()


if __name__ == "__main__":
    main()
