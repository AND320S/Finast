"""Tab 3 - AI-Backed Valuation Workbench (Master Plan Step 3).

Sliders live inside an st.form: Streamlit does not rerun the script (and
therefore cannot call Gemini) until "Apply Assumptions" is pressed. This is
the primary UI-level defense described in Section 5 of the Master Plan;
core.session_state.get_or_fetch is the second, independent defense. The
Excel export button is a third, separate action - clicking it never
recomputes assumptions or DCF math, it only serializes whatever is already
in session_state.
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from core import session_state as ss
from notebook.vector_store import query_damodaran_rules
from valuation.assumption_engine import fetch_assumption_recommendations
from valuation.damodaran_rules import run_dcf, run_reverse_dcf
from valuation.excel_engine import MissingNamedRangeError, export_for_download


def render() -> None:
    st.subheader("Valuation Workbench")

    if not st.session_state["ticker"]:
        st.info("Enter a ticker in the sidebar to begin.")
        return
    if not st.session_state.get("financial_ratios"):
        st.info("Run the Financials tab first so recommendations have historical grounding.")
        return

    ticker = st.session_state["ticker"]
    statements = st.session_state["financial_statements"]
    assumption_set = ss.get_or_fetch(
        "valuation_assumptions",
        lambda: fetch_assumption_recommendations(ticker, statements),
    )
    if assumption_set is None:
        return

    st.caption(
        "Gemini's recommended values are fetched once and cached above. "
        "Dragging the sliders and clicking Apply re-runs the deterministic "
        "DCF math only - it never calls Gemini again."
    )

    with st.expander("📚 Valuation principles referenced"):
        # Re-querying here is a cheap local ChromaDB lookup, not a Gemini
        # call - safe to re-run on every render rather than caching.
        for rule in query_damodaran_rules("WACC terminal growth rate free cash flow DCF assumptions", n_results=3):
            st.caption(f"*({rule['category']})* {rule['text']}")

    with st.form("assumption_form"):
        slider_values = {}
        for rec in assumption_set.assumptions:
            st.markdown(f"**{rec.variable_name}** ({rec.unit})")
            st.caption(f"Gemini recommends {rec.gemini_recommended_value} — {rec.justification}")
            slider_values[rec.variable_name] = st.slider(
                rec.variable_name,
                min_value=rec.min_bound,
                max_value=rec.max_bound,
                value=st.session_state.get(f"slider_{rec.variable_name}", rec.default_value),
                key=f"slider_{rec.variable_name}",
                label_visibility="collapsed",
            )
        submitted = st.form_submit_button("Apply Assumptions & Recalculate")

    if submitted:
        st.session_state["dcf_output"] = run_dcf(ticker, slider_values)
        try:
            st.session_state["reverse_dcf_output"] = run_reverse_dcf(ticker, slider_values)
            st.session_state["reverse_dcf_error"] = None
        except ValueError as exc:
            st.session_state["reverse_dcf_output"] = None
            st.session_state["reverse_dcf_error"] = str(exc)

    dcf = st.session_state.get("dcf_output")
    if dcf:
        st.markdown("#### Forward DCF")
        c1, c2, c3 = st.columns(3)
        c1.metric("Intrinsic Value / Share", f"{dcf.intrinsic_value_per_share:,.2f}")
        if dcf.current_price:
            c2.metric("Current Price", f"{dcf.current_price:,.2f}")
        if dcf.upside_downside_pct is not None:
            c3.metric("Upside / Downside", f"{dcf.upside_downside_pct:+.1f}%")

    reverse_dcf = st.session_state.get("reverse_dcf_output")
    if reverse_dcf:
        st.markdown("#### Reverse DCF — what growth is the market pricing in?")
        c1, c2 = st.columns(2)
        c1.metric("Implied Perpetual Growth", f"{reverse_dcf.implied_growth_pct:.2f}%")
        c2.metric("At Current Price", f"{reverse_dcf.current_price:,.2f}")
        if reverse_dcf.plausibility_note:
            st.warning(reverse_dcf.plausibility_note)
    elif st.session_state.get("reverse_dcf_error"):
        st.info(f"Reverse DCF unavailable: {st.session_state['reverse_dcf_error']}")

    if dcf:
        st.divider()
        st.markdown("#### Export")
        if st.button("📥 Generate Excel Model"):
            try:
                path = export_for_download(ticker, slider_values)
                st.session_state["excel_export_path"] = str(path)
            except (FileNotFoundError, MissingNamedRangeError) as exc:
                st.session_state["excel_export_path"] = None
                st.error(str(exc))

        export_path = st.session_state.get("excel_export_path")
        if export_path:
            with open(export_path, "rb") as f:
                st.download_button(
                    "Download template_dcf.xlsx",
                    f.read(),
                    file_name=Path(export_path).name,
                    key="download_excel_model",
                )

    if st.button("🔄 Re-run assumption recommendations", key="rerun_assumptions"):
        ss.invalidate("valuation_assumptions", "dcf_output", "reverse_dcf_output", "reverse_dcf_error", "excel_export_path")
        st.rerun()
