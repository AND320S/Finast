"""Tab 1 - Company Overview + Moats & Risks (Master Plan Step 1 + V9 Step 2b).

V9: both sections read the annual report PDF natively through Gemini
(core.gemini_client.generate_structured_from_document) instead of
pdfplumber-flattened text - see docs/PRD_ingestion_and_extraction.md.
"""
from __future__ import annotations

import streamlit as st

from core import session_state as ss
from ingestion.extraction import fetch_company_overview
from ingestion.qualitative import fetch_qualitative_analysis


def render() -> None:
    st.subheader("Company Overview")

    if not st.session_state["ticker"]:
        st.info("Enter a ticker (or upload an annual report) in the sidebar to begin.")
        return

    ticker = st.session_state["ticker"]
    report_bytes = st.session_state.get("uploaded_report_bytes")

    overview = ss.get_or_fetch("company_overview", lambda: fetch_company_overview(ticker, report_bytes))
    if overview is None:
        return

    st.markdown(f"### {overview.company_name}")
    st.write(overview.summary)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Major Product Lines**")
        for line in overview.major_product_lines:
            st.markdown(f"- {line}")
    with col2:
        st.markdown("**Direct Competitors**")
        for comp in overview.direct_competitors:
            st.markdown(f"- {comp}")

    st.markdown("**Revenue Segmentation**")
    st.dataframe(
        [{"Segment": s.segment_name, "Revenue Share %": s.revenue_share_pct} for s in overview.revenue_segmentation],
        use_container_width=True,
        hide_index=True,
    )

    if overview.estimated_market_share_pct is not None:
        st.metric("Estimated Market Share", f"{overview.estimated_market_share_pct:.1f}%")

    if st.button("🔄 Re-run overview extraction", key="rerun_overview"):
        ss.invalidate("company_overview")
        st.rerun()

    st.divider()
    st.markdown("### Moats & Risks")
    st.caption("Qualitative-only - grounded in the annual report PDF, never a source of financial figures.")

    if not report_bytes:
        st.info("Upload an annual report PDF in the sidebar to extract moats and risks.")
        return

    qualitative = ss.get_or_fetch(
        "qualitative_analysis", lambda: fetch_qualitative_analysis(ticker, report_bytes)
    )
    if qualitative is None:
        return

    st.markdown("**Moats**")
    if not qualitative.moats:
        st.caption("No moats extracted.")
    for moat in qualitative.moats:
        st.markdown(f"- **{moat.category.replace('_', ' ').title()}** ({moat.strength}): {moat.description}")
        st.caption(f"Evidence: {moat.evidence}")

    st.markdown("**Risks**")
    if not qualitative.risks:
        st.caption("No risks extracted.")
    for risk in qualitative.risks:
        st.markdown(f"- **{risk.category.replace('_', ' ').title()}** ({risk.severity}): {risk.description}")
        st.caption(f"Evidence: {risk.evidence}")

    if qualitative.management_commentary_summary:
        st.markdown("**Management Commentary**")
        st.write(qualitative.management_commentary_summary)

    if st.button("🔄 Re-run moat/risk extraction", key="rerun_qualitative"):
        ss.invalidate("qualitative_analysis")
        st.rerun()
