"""Unit tests for notebook/damodaran_rules_corpus.py's data integrity and
notebook/vector_store.py's Damodaran-rules seeding/query logic. The
ChromaDB collection itself is mocked throughout - these tests don't need a
real embedding pipeline or network access, and don't touch the actual
data/chroma/ directory. Run with: pytest"""
from unittest.mock import MagicMock

from notebook.damodaran_rules_corpus import DAMODARAN_RULES
from notebook.vector_store import _seed_damodaran_rules, query_damodaran_rules


def test_corpus_ids_are_unique():
    ids = [rule["id"] for rule in DAMODARAN_RULES]
    assert len(ids) == len(set(ids))


def test_corpus_entries_have_required_fields():
    for rule in DAMODARAN_RULES:
        assert rule.get("id") and rule.get("category") and rule.get("text")


def test_seed_upserts_every_rule_with_deterministic_ids():
    mock_collection = MagicMock()

    _seed_damodaran_rules(mock_collection)

    mock_collection.upsert.assert_called_once()
    call_kwargs = mock_collection.upsert.call_args.kwargs
    assert call_kwargs["ids"] == [r["id"] for r in DAMODARAN_RULES]
    assert len(call_kwargs["documents"]) == len(DAMODARAN_RULES)
    assert len(call_kwargs["metadatas"]) == len(DAMODARAN_RULES)


def test_query_damodaran_rules_shapes_results(monkeypatch):
    mock_collection = MagicMock()
    mock_collection.count.return_value = 2
    mock_collection.query.return_value = {
        "documents": [["Rule A text", "Rule B text"]],
        "metadatas": [[{"category": "growth"}, {"category": "risk"}]],
    }
    monkeypatch.setattr("notebook.vector_store._get_damodaran_rules_collection", lambda: mock_collection)

    results = query_damodaran_rules("test query", n_results=2)

    assert results == [
        {"text": "Rule A text", "category": "growth"},
        {"text": "Rule B text", "category": "risk"},
    ]


def test_query_damodaran_rules_returns_empty_list_when_collection_empty(monkeypatch):
    mock_collection = MagicMock()
    mock_collection.count.return_value = 0
    monkeypatch.setattr("notebook.vector_store._get_damodaran_rules_collection", lambda: mock_collection)

    assert query_damodaran_rules("anything") == []
