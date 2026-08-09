"""Unit tests for notebook/db.py's normalized SQLite schema. Run with:
pytest. Every test monkeypatches config.SQLITE_PATH to an isolated tmp_path
database - none of these touch the real data/notebook.db."""
import sqlite3

import config
from notebook import db


def test_save_and_fetch_entry_round_trips_tags(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    saved = db.save_entry(ticker="AAPL", note_text="Watch margin trend", tags=["risk", "margins"])
    fetched = db.fetch_entries(ticker="AAPL")

    assert len(fetched) == 1
    assert fetched[0].id == saved.id
    assert fetched[0].note_text == "Watch margin trend"
    assert sorted(fetched[0].tags) == ["margins", "risk"]


def test_tags_are_deduplicated_across_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    db.save_entry(ticker="AAPL", note_text="Note 1", tags=["risk"])
    db.save_entry(ticker="MSFT", note_text="Note 2", tags=["risk"])

    assert db.list_all_tags() == ["risk"]  # one row in `tags`, not two


def test_fetch_entries_by_tag_spans_tickers(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    db.save_entry(ticker="AAPL", note_text="Apple risk note", tags=["risk"])
    db.save_entry(ticker="MSFT", note_text="Microsoft risk note", tags=["risk"])
    db.save_entry(ticker="AAPL", note_text="Unrelated note", tags=["thesis"])

    results = db.fetch_entries_by_tag("risk")

    assert {r.ticker for r in results} == {"AAPL", "MSFT"}
    assert len(results) == 2


def test_delete_entry_removes_junction_rows(tmp_path, monkeypatch):
    """Directly inspects the junction table rather than relying on
    fetch_entries_by_tag's JOIN to hide an orphaned row - this is the test
    that actually discriminates whether ON DELETE CASCADE fired (which
    depends on PRAGMA foreign_keys being ON for the connection - see
    db.py's module docstring)."""
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    entry = db.save_entry(ticker="AAPL", note_text="Temp note", tags=["temp-tag"])
    db.delete_entry(entry.id)

    conn = sqlite3.connect(config.SQLITE_PATH)
    remaining = conn.execute(
        "SELECT COUNT(*) FROM notebook_entry_tags WHERE entry_id = ?", (entry.id,)
    ).fetchone()[0]
    conn.close()

    assert remaining == 0


def test_delete_entry_leaves_tag_definition_intact(tmp_path, monkeypatch):
    """A tag momentarily unused by any entry is still valid vocabulary for
    the next note - deleting the only entry using it should not delete the
    tag itself from the `tags` table."""
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    entry = db.save_entry(ticker="AAPL", note_text="Temp note", tags=["temp-tag"])
    db.delete_entry(entry.id)

    assert "temp-tag" in db.list_all_tags()
    assert db.fetch_entries_by_tag("temp-tag") == []


def test_update_entry_changes_text_and_tags(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    entry = db.save_entry(ticker="AAPL", note_text="Original", tags=["draft"])
    db.update_entry(entry.id, note_text="Revised", tags=["final"])

    fetched = db.fetch_entries(ticker="AAPL")[0]
    assert fetched.note_text == "Revised"
    assert fetched.tags == ["final"]


def test_update_entry_can_change_only_tags(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SQLITE_PATH", tmp_path / "test_notebook.db")

    entry = db.save_entry(ticker="AAPL", note_text="Keep this text", tags=["draft"])
    db.update_entry(entry.id, tags=["final", "reviewed"])

    fetched = db.fetch_entries(ticker="AAPL")[0]
    assert fetched.note_text == "Keep this text"
    assert sorted(fetched.tags) == ["final", "reviewed"]
