"""
Section 4: ChromaDB vector index - notebook cross-stock recall AND a
retrievable corpus of Damodaran valuation rules. The Master Plan describes
ChromaDB as notes "vector-index[ed]... for future cross-stock recall";
this module extends that to a second, separately-queried collection so
valuation/assumption_engine.py can ground Gemini's assumption
recommendations in citable methodology instead of only its training priors.

Two collections, deliberately not one: mixing free-form user notes with a
curated reference corpus in a single collection would pollute semantic
search results in both directions - a note mentioning "margin pressure"
could rank against a rule about margin normalization in confusing ways,
and vice versa.

First-run note: ChromaDB's default embedding function downloads a small
sentence-transformer model (tens of MB) from Hugging Face on first use,
then caches it locally - this is the one point where "100% local" needs a
one-time internet connection. Swap in a different embedding function via
chromadb's EmbeddingFunction API if that first-run download is unwanted in
a given deployment environment.
"""
from __future__ import annotations

import chromadb
import streamlit as st

import config
from core.schemas import NotebookEntry
from notebook.damodaran_rules_corpus import DAMODARAN_RULES


@st.cache_resource(show_spinner=False)
def _get_client() -> "chromadb.ClientAPI":
    return chromadb.PersistentClient(path=str(config.CHROMA_DIR))


@st.cache_resource(show_spinner=False)
def _get_notebook_collection():
    return _get_client().get_or_create_collection("notebook_entries")


@st.cache_resource(show_spinner=False)
def _get_damodaran_rules_collection():
    collection = _get_client().get_or_create_collection("damodaran_rules")
    if collection.count() == 0:
        _seed_damodaran_rules(collection)
    return collection


def _seed_damodaran_rules(collection) -> None:
    """Idempotent by construction: every rule has a stable, deterministic
    id (rule-001, rule-002, ...) and this only ever runs when the
    collection is empty (see _get_damodaran_rules_collection), so repeated
    app restarts never duplicate entries. upsert() rather than add() so a
    future edit to a rule's text with the same id updates in place instead
    of erroring on a duplicate id."""
    collection.upsert(
        ids=[r["id"] for r in DAMODARAN_RULES],
        documents=[r["text"] for r in DAMODARAN_RULES],
        metadatas=[{"category": r["category"]} for r in DAMODARAN_RULES],
    )


# --- Notebook entries --------------------------------------------------------

def index_entry(entry: NotebookEntry) -> None:
    _get_notebook_collection().upsert(
        ids=[str(entry.id)],
        documents=[entry.note_text],
        metadatas=[{"ticker": entry.ticker, "tags": ",".join(entry.tags)}],
    )


def delete_indexed_entry(entry_id: int) -> None:
    """Keep the vector index in sync when notebook/db.py deletes an entry -
    otherwise a stale embedding keeps surfacing in semantic search results
    for a note that no longer exists in SQLite."""
    _get_notebook_collection().delete(ids=[str(entry_id)])


def query_similar(query_text: str, n_results: int = 5) -> list[str]:
    collection = _get_notebook_collection()
    count = collection.count()
    if count == 0:
        return []
    results = collection.query(query_texts=[query_text], n_results=min(n_results, count))
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    return [f"({m.get('ticker', '?')}) {d}" for d, m in zip(docs, metas)]


# --- Damodaran valuation rules -----------------------------------------------

def query_damodaran_rules(query_text: str, n_results: int = 3) -> list[dict[str, str]]:
    """Semantic retrieval over the curated rule corpus - e.g. called from
    valuation/assumption_engine.py with a query like "WACC terminal growth
    free cash flow" to ground a specific assumption recommendation, or from
    ui/tab_notebook.py's reference browser."""
    collection = _get_damodaran_rules_collection()
    count = collection.count()
    if count == 0:
        return []
    results = collection.query(query_texts=[query_text], n_results=min(n_results, count))
    docs = results.get("documents", [[]])[0]
    metas = results.get("metadatas", [[]])[0]
    return [{"text": d, "category": m.get("category", "general")} for d, m in zip(docs, metas)]
