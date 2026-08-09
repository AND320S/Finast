"""
Section 4: Thesis Notebook persistence - local SQLite (no server, zero cost).

Schema (normalized, not one denormalized table - tags are a genuine
many-to-many relationship, not a comma-joined string column):
  notebook_entries       - one row per saved note
  tags                    - one row per distinct tag name, deduplicated
  notebook_entry_tags     - junction table (entry_id, tag_id)

Connection strategy: every function opens a fresh sqlite3.Connection and
closes it via a context manager rather than sharing one long-lived
connection (e.g. via st.cache_resource). SQLite connections are not safe
to share across threads by default, and Streamlit can service concurrent
sessions on different threads within one process - a shared connection
would need check_same_thread=False plus its own locking discipline to be
safe. Opening a fresh connection per call sidesteps that whole class of
bug; the overhead is negligible for a local single-file database.

PRAGMA foreign_keys is OFF by default in SQLite and is a per-connection
setting, not a database-level one - every connection re-enables it below,
or ON DELETE CASCADE on notebook_entry_tags silently does nothing and
deleting an entry leaves orphaned junction rows behind.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

import config
from core.schemas import NotebookEntry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS notebook_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    note_text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS notebook_entry_tags (
    entry_id INTEGER NOT NULL REFERENCES notebook_entries(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (entry_id, tag_id)
);

CREATE INDEX IF NOT EXISTS idx_notebook_entries_ticker ON notebook_entries(ticker);
CREATE INDEX IF NOT EXISTS idx_notebook_entry_tags_tag_id ON notebook_entry_tags(tag_id);
"""


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(config.SQLITE_PATH)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.executescript(_SCHEMA)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _get_or_create_tag_id(conn: sqlite3.Connection, tag_name: str) -> int:
    conn.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (tag_name,))
    row = conn.execute("SELECT id FROM tags WHERE name = ?", (tag_name,)).fetchone()
    return row[0]


def _row_to_entry(conn: sqlite3.Connection, row: tuple) -> NotebookEntry:
    entry_id, ticker, note_text, created_at, updated_at = row
    tag_rows = conn.execute(
        "SELECT t.name FROM tags t "
        "JOIN notebook_entry_tags et ON et.tag_id = t.id "
        "WHERE et.entry_id = ? ORDER BY t.name",
        (entry_id,),
    ).fetchall()
    return NotebookEntry(
        id=entry_id,
        ticker=ticker,
        note_text=note_text,
        tags=[r[0] for r in tag_rows],
        created_at=datetime.fromisoformat(created_at),
        updated_at=datetime.fromisoformat(updated_at),
    )


def save_entry(ticker: str, note_text: str, tags: list[str]) -> NotebookEntry:
    now = datetime.now(timezone.utc)
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO notebook_entries (ticker, note_text, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (ticker, note_text, now.isoformat(), now.isoformat()),
        )
        entry_id = cur.lastrowid
        for tag_name in tags:
            tag_id = _get_or_create_tag_id(conn, tag_name)
            conn.execute(
                "INSERT OR IGNORE INTO notebook_entry_tags (entry_id, tag_id) VALUES (?, ?)",
                (entry_id, tag_id),
            )
    return NotebookEntry(id=entry_id, ticker=ticker, note_text=note_text, tags=tags, created_at=now, updated_at=now)


def fetch_entries(ticker: str) -> list[NotebookEntry]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, ticker, note_text, created_at, updated_at FROM notebook_entries "
            "WHERE ticker = ? ORDER BY created_at DESC",
            (ticker,),
        ).fetchall()
        return [_row_to_entry(conn, r) for r in rows]


def fetch_entries_by_tag(tag_name: str) -> list[NotebookEntry]:
    """Cross-stock recall via an exact tag match - the deterministic
    complement to vector_store.py's semantic recall."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT e.id, e.ticker, e.note_text, e.created_at, e.updated_at "
            "FROM notebook_entries e "
            "JOIN notebook_entry_tags et ON et.entry_id = e.id "
            "JOIN tags t ON t.id = et.tag_id "
            "WHERE t.name = ? ORDER BY e.created_at DESC",
            (tag_name,),
        ).fetchall()
        return [_row_to_entry(conn, r) for r in rows]


def list_all_tags() -> list[str]:
    with _connect() as conn:
        rows = conn.execute("SELECT name FROM tags ORDER BY name").fetchall()
        return [r[0] for r in rows]


def update_entry(entry_id: int, *, note_text: str | None = None, tags: list[str] | None = None) -> None:
    with _connect() as conn:
        if note_text is not None:
            conn.execute(
                "UPDATE notebook_entries SET note_text = ?, updated_at = ? WHERE id = ?",
                (note_text, datetime.now(timezone.utc).isoformat(), entry_id),
            )
        if tags is not None:
            conn.execute("DELETE FROM notebook_entry_tags WHERE entry_id = ?", (entry_id,))
            for tag_name in tags:
                tag_id = _get_or_create_tag_id(conn, tag_name)
                conn.execute(
                    "INSERT OR IGNORE INTO notebook_entry_tags (entry_id, tag_id) VALUES (?, ?)",
                    (entry_id, tag_id),
                )


def delete_entry(entry_id: int) -> None:
    """ON DELETE CASCADE (with PRAGMA foreign_keys=ON - see module
    docstring) removes the matching notebook_entry_tags rows automatically.
    Tag *definitions* in the `tags` table deliberately survive - a tag
    that's momentarily unused by any entry is still valid vocabulary for
    the next note. Callers should also call
    notebook.vector_store.delete_indexed_entry(entry_id) to keep the
    ChromaDB index in sync - this function only touches SQLite."""
    with _connect() as conn:
        conn.execute("DELETE FROM notebook_entries WHERE id = ?", (entry_id,))
