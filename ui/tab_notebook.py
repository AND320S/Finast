"""Tab 5 - Thesis Notebook (Master Plan Section 4: SQLite + ChromaDB RAG).

Every write to notebook/db.py that changes what a note's index entry
should look like (save, delete) is paired with the matching
notebook/vector_store.py call in the same action, so SQLite and ChromaDB
never drift out of sync with each other.
"""
from __future__ import annotations

import streamlit as st

from notebook.db import delete_entry, fetch_entries, fetch_entries_by_tag, list_all_tags, save_entry
from notebook.vector_store import delete_indexed_entry, index_entry, query_damodaran_rules, query_similar


def render() -> None:
    st.subheader("Thesis Notebook")

    ticker = st.session_state["ticker"] or "GENERAL"

    with st.form("new_note_form", clear_on_submit=True):
        note_text = st.text_area("New observation / risk note")
        tags = st.text_input("Tags (comma-separated)")
        submitted = st.form_submit_button("Save note")

    if submitted and note_text.strip():
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        entry = save_entry(ticker=ticker, note_text=note_text.strip(), tags=tag_list)
        index_entry(entry)
        st.session_state["notebook_entries"] = fetch_entries(ticker=ticker)
        st.success("Saved.")

    if not st.session_state["notebook_entries"]:
        st.session_state["notebook_entries"] = fetch_entries(ticker=ticker)

    st.markdown("### Notes for this ticker")
    for entry in st.session_state["notebook_entries"]:
        with st.container(border=True):
            st.caption(f"{entry.created_at:%Y-%m-%d %H:%M} · {', '.join(entry.tags) or 'no tags'}")
            st.write(entry.note_text)
            if st.button("🗑️ Delete", key=f"delete_note_{entry.id}"):
                delete_entry(entry.id)
                delete_indexed_entry(entry.id)
                st.session_state["notebook_entries"] = fetch_entries(ticker=ticker)
                st.rerun()

    st.divider()
    st.markdown("### Cross-Stock Recall")

    recall_tab_semantic, recall_tab_tag = st.tabs(["🔍 Semantic search", "🏷️ By tag"])
    with recall_tab_semantic:
        recall_query = st.text_input("Search notes across every stock you've researched", key="recall_query")
        if recall_query:
            hits = query_similar(recall_query, n_results=5)
            if hits:
                for hit in hits:
                    st.write(f"- {hit}")
            else:
                st.caption("No notes indexed yet.")

    with recall_tab_tag:
        all_tags = list_all_tags()
        if not all_tags:
            st.caption("No tags saved yet.")
        else:
            selected_tag = st.selectbox("Tag", options=all_tags, key="recall_tag")
            if selected_tag:
                for entry in fetch_entries_by_tag(selected_tag):
                    st.write(f"- ({entry.ticker}) {entry.note_text}")

    st.divider()
    st.markdown("### Reference: Damodaran Valuation Principles")
    st.caption(
        "The same curated corpus valuation/assumption_engine.py uses to "
        "ground Gemini's DCF assumption recommendations."
    )
    principle_query = st.text_input("Search valuation principles", key="principle_query", placeholder="e.g. terminal growth rate")
    if principle_query:
        for rule in query_damodaran_rules(principle_query, n_results=5):
            st.write(f"- *({rule['category']})* {rule['text']}")
