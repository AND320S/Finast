"""Tab 2 - Financial Extraction, Validation & Ratios (Master Plan Step 2).

V9: financial statements come from a Screener.in Excel export via
financials/data_engine.py (deterministic pandas - no LLM call, no
pdfplumber), not the retired pdfplumber+LLM-tabular pipeline. See
docs/PRD_ingestion_and_extraction.md.
"""
from __future__ import annotations

import streamlit as st

from core import session_state as ss
from financials.data_engine import fetch_financial_statements_from_screener
from financials.ratios import compute_ratios
from financials.validation import BalanceSheetIntegrityError, enforce_balance_sheet_integrity


def render() -> None:
    st.subheader("Financial Statements")

    if not st.session_state["ticker"]:
        st.info("Enter a ticker in the sidebar to begin.")
        return

    screener_bytes = st.session_state.get("uploaded_screener_bytes")
    if not screener_bytes:
        st.info("Upload a Screener.in Excel export (.xlsx) in the sidebar to see financial statements.")
        return

    statements = ss.get_or_fetch(
        "financial_statements",
        lambda: fetch_financial_statements_from_screener(
            screener_bytes, st.session_state.get("uploaded_screener_name")
        ),
    )
    if statements is None:
        return

    st.markdown("**Income Statement**")
    st.dataframe([i.model_dump() for i in statements.income_statements], use_container_width=True, hide_index=True)

    st.markdown("**Balance Sheet**")
    st.dataframe([b.model_dump() for b in statements.balance_sheets], use_container_width=True, hide_index=True)

    st.divider()
    st.markdown("### Deterministic Guardrail: Balance Sheet Check")
    st.caption("Total Assets = Total Liabilities + Total Equity, hard-checked in Python - never trusted to the LLM.")

    # Deterministic + cheap: recomputed on every render rather than routed
    # through get_or_fetch (see core/session_state.py's "not everything
    # needs get_or_fetch" convention) - it must always reflect the current
    # `statements`, never serve a stale pass/fail verdict from before a
    # re-extraction.
    try:
        checks = enforce_balance_sheet_integrity(statements.balance_sheets)
    except BalanceSheetIntegrityError as exc:
        st.error(f"🛑 {exc}")
        for f in exc.failures:
            st.write(
                f"- FY{f.fiscal_year}: Assets {f.total_assets:,.0f} ≠ "
                f"Liabilities + Equity {f.liabilities_plus_equity:,.0f} "
                f"(Δ {f.delta:,.0f}, {f.delta_pct:.2f}%)"
            )
        st.warning(
            "Halted: the ratio engine and valuation workbench will not run "
            "against unvalidated financials for this ticker."
        )
        if st.button("🔄 Re-run financial extraction", key="rerun_financials_after_failure"):
            ss.invalidate("financial_statements")
            st.rerun()
        return  # the actual halt - nothing below this line executes

    for c in checks:
        st.success(f"FY{c.fiscal_year}: balanced (Δ {c.delta_pct:.2f}%)")

    st.divider()
    st.markdown("### Ratio Engine")
    ratios = ss.get_or_fetch("financial_ratios", lambda: compute_ratios(statements))
    if ratios:
        st.dataframe([r.model_dump() for r in ratios], use_container_width=True, hide_index=True)

    if st.button("🔄 Re-run financial extraction", key="rerun_financials"):
        ss.invalidate("financial_statements", "financial_ratios")
        st.rerun()
