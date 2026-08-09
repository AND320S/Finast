"""Tab 4 - Deep Strategy, Macro & Risk Module (Master Plan Section 3).

Two independent sections: a cross-economy comparative thesis (grounded via
a Structured Grounding Matrix) and a commodity/raw-material trend tracker.
Both follow the same slider/keystroke-safety pattern used elsewhere: topic
inputs live inside an st.form so typing never triggers a Gemini call
mid-keystroke, only an explicit submit does.
"""
from __future__ import annotations

import streamlit as st

from core import session_state as ss
from strategy.commodity_tracker import fetch_commodity_trend
from strategy.grounding_matrix import assess_grounding_coverage
from strategy.thesis_builder import fetch_strategy_thesis


def render() -> None:
    st.subheader("Strategy, Macro & Risk")

    _render_comparative_thesis_section()
    st.divider()
    _render_commodity_tracker_section()


def _render_comparative_thesis_section() -> None:
    st.markdown("### Cross-Economy Comparative Thesis")

    with st.form("strategy_topic_form"):
        topic_input = st.text_input("Research question (e.g. 'China vs India EV adoption')")
        run_clicked = st.form_submit_button("Run strategy analysis")

    if run_clicked and topic_input.strip():
        if topic_input.strip() != st.session_state.get("strategy_topic"):
            ss.invalidate("strategy_thesis")  # topic actually changed -> explicit re-fetch
        st.session_state["strategy_topic"] = topic_input.strip()

    topic = st.session_state.get("strategy_topic")
    if not topic:
        st.info("Enter a research question above, then run the analysis.")
        return

    ticker = st.session_state["ticker"]
    thesis = ss.get_or_fetch("strategy_thesis", lambda: fetch_strategy_thesis(ticker, topic))
    if thesis is None:
        return

    coverage = assess_grounding_coverage(thesis)
    if coverage.is_fully_speculative:
        st.error(
            f"⚠️ 0 of {coverage.total_metrics} grounding metrics verified - "
            f"this thesis is currently Unverified Speculation. Treat the "
            f"claims below as a starting hypothesis, not a finding."
        )
    else:
        st.caption(
            f"Grounding coverage: {coverage.verified_metrics}/{coverage.total_metrics} "
            f"metrics verified ({coverage.coverage_pct}%)"
        )

    st.markdown("**Grounding Matrix**")
    st.dataframe(
        [
            {
                "Metric": m.metric_name,
                "Value": m.value or "—",
                "Verified": "✅" if m.is_verified else "⚠️ Unverified Speculation",
            }
            for m in thesis.grounding_matrix
        ],
        use_container_width=True,
        hide_index=True,
    )
    st.markdown("**Thesis**")
    st.write(thesis.thesis)


def _render_commodity_tracker_section() -> None:
    st.markdown("### Commodity & Raw Material Tracker")
    st.caption(
        "Search-grounded price trend + margin impact assessment for a "
        "specific commodity (e.g. ammonia, crude oil, lithium). Not "
        "ticker-scoped - a commodity trend doesn't change just because "
        "you switch which company you're researching."
    )

    with st.form("commodity_form"):
        commodity_input = st.text_input("Commodity", placeholder="e.g. ammonia")
        track_clicked = st.form_submit_button("Track commodity trend")

    if track_clicked and commodity_input.strip():
        if commodity_input.strip() != st.session_state.get("commodity_topic"):
            ss.invalidate("commodity_trend")
        st.session_state["commodity_topic"] = commodity_input.strip()

    commodity = st.session_state.get("commodity_topic")
    if not commodity:
        return

    signal = ss.get_or_fetch("commodity_trend", lambda: fetch_commodity_trend(commodity))
    if signal is None:
        return

    if not signal.is_grounded:
        st.warning(f"No search-grounded price trend found for '{commodity}' - treat this as unverified.")

    c1, c2 = st.columns(2)
    c1.metric("Trend Direction", signal.trend_direction.title())
    c2.metric("Period", signal.time_period or "—")
    if signal.magnitude_note:
        st.caption(f"Magnitude: {signal.magnitude_note}")
    st.write(signal.margin_impact_assessment)

    if st.button("🔄 Re-track commodity", key="rerun_commodity"):
        ss.invalidate("commodity_trend")
        st.rerun()
