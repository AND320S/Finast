# PRD: Deep Strategy Module & Built-in Thesis Notebook

Deep-dive spec for Master Plan Section 3 (Deep Strategy, Macro & Risk Module) and Section 4 (Built-in Thesis Notebook & Local Storage). Companion to `../SPEC.md`, `PRD_ingestion_and_extraction.md` (Steps 1-2), and `PRD_valuation_workbench_and_excel_engine.md` (Step 3) — this document covers `notebook/db.py`, `notebook/vector_store.py`, `notebook/damodaran_rules_corpus.py`, `strategy/grounding_matrix.py`, `strategy/commodity_tracker.py`, and the UI wiring in `ui/tab_notebook.py` / `ui/tab_strategy.py`.

## 1. Purpose

Section 4 gives the analyst a place to persist observations that survive across sessions and recall them both exactly (by tag) and semantically (by meaning) across every stock they've ever researched. Section 3 gives the agent a way to ground cross-economy and commodity claims in live search results rather than the model's training priors, and to be explicit — not just careful — about which claims are actually substantiated. The two sections share infrastructure: both are backed by the same ChromaDB instance, and this pass adds a second use for it beyond notes - a retrievable corpus of valuation methodology that Step 3 can cite.

## 2. `notebook/db.py` — SQLite schema

### 2.1 Why three tables, not one

The Master Plan says notes need tags; the previous pass stored tags as a JSON-encoded string in a single `notebook_entries` column. That works for display but can't be queried - "every note tagged `risk` across every stock" required deserializing JSON in Python for every row in the table. This pass normalizes it:

```sql
CREATE TABLE notebook_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL,
    note_text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE notebook_entry_tags (
    entry_id INTEGER NOT NULL REFERENCES notebook_entries(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (entry_id, tag_id)
);

CREATE INDEX idx_notebook_entries_ticker ON notebook_entries(ticker);
CREATE INDEX idx_notebook_entry_tags_tag_id ON notebook_entry_tags(tag_id);
```

`tags` is genuinely many-to-many: the same tag name is shared across every entry that uses it (deduplicated via `UNIQUE`), and `notebook_entry_tags` is the join table. This is what makes `fetch_entries_by_tag()` a plain SQL join instead of a full-table Python scan, and it's what "manage tables" (plural, per this PRD's scope) is actually asking for over the earlier single-table version.

### 2.2 The one gotcha: `PRAGMA foreign_keys`

SQLite ships with foreign key enforcement **off** by default, and it's a per-connection setting, not a database-level one - `ON DELETE CASCADE` on `notebook_entry_tags` silently does nothing unless every single connection explicitly runs `PRAGMA foreign_keys = ON;` first. `db.py`'s `_connect()` does this on every call, and `tests/test_db.py::test_delete_entry_removes_junction_rows` verifies it by directly counting rows in the junction table after a delete - not by trusting that a JOIN-based query happens to return nothing either way (which it would, cascade or no cascade, since an INNER JOIN against a deleted parent row returns nothing regardless of whether the orphaned child row still physically exists).

### 2.3 Connection strategy

Every function in `db.py` opens a fresh `sqlite3.Connection`, wraps it in a `contextmanager` that commits on success and rolls back on any exception, and closes it before returning. Deliberately not a single shared connection cached via `st.cache_resource` (the pattern used for the Gemini client and ChromaDB collections elsewhere in this codebase): SQLite connections aren't safe to share across threads without `check_same_thread=False` and manual locking discipline, and Streamlit can service concurrent sessions on separate threads within one process. For a local single-file database, the overhead of opening a connection per call is negligible; the thread-safety bug class it avoids is not.

### 2.4 CRUD surface

`save_entry()`, `fetch_entries(ticker)`, `fetch_entries_by_tag(tag_name)` (the cross-stock, exact-match complement to ChromaDB's semantic recall), `list_all_tags()`, `update_entry(id, note_text=None, tags=None)`, and `delete_entry(id)`. Deleting an entry cascades to its tag associations but never deletes the tag *definition* itself - a tag temporarily unused by any entry is still valid vocabulary for the next note, not garbage to collect. `delete_entry()` only touches SQLite; callers are responsible for also calling `vector_store.delete_indexed_entry()` (see §3) to keep the ChromaDB index in sync, which `ui/tab_notebook.py` does in the same click handler.

## 3. `notebook/vector_store.py` — two ChromaDB collections, not one

The Master Plan's ask for ChromaDB is notes "vector-index[ed]... for future cross-stock recall." This pass adds a second, separate collection: a curated corpus of Damodaran valuation heuristics (`notebook/damodaran_rules_corpus.py`, 10 rules covering terminal value, cost of capital, growth, relative valuation, balance-sheet treatment, country risk, margin normalization, and reverse-DCF interpretation), retrievable by `query_damodaran_rules()` and used to ground `valuation/assumption_engine.py`'s Gemini prompt (§4) and browsable directly from the Notebook tab.

Two collections rather than one is a deliberate choice, not an oversight: mixing free-form user notes with a curated reference corpus in a single collection would pollute semantic search in both directions - a note mentioning "margin pressure" could rank against a rule about margin normalization in confusing ways, and a search for "terminal growth" over notes could surface an unrelated rule instead of the user's own observations.

**Seeding is lazy and idempotent.** `_get_damodaran_rules_collection()` checks `collection.count() == 0` and seeds from the corpus only if empty - no separate setup script to remember to run. Every rule has a stable, hand-assigned id (`rule-001`, `rule-002`, ...) used as the ChromaDB document id, and seeding uses `upsert()` rather than `add()`, so a future edit to a rule's wording (same id) updates in place instead of erroring on a duplicate id, and repeated app restarts never duplicate entries.

**First-run caveat, stated plainly.** ChromaDB's default embedding function downloads a small sentence-transformer model from Hugging Face the first time it's used, then caches it locally. This is the one point in the whole "100% local" stack that needs a one-time internet connection. Worth knowing before a fully air-gapped deployment, and easy to work around by supplying a different `EmbeddingFunction` if needed - not addressed further here since it's a deployment-environment decision, not a code change.

## 4. Grounding the Damodaran corpus into Step 3

`valuation/assumption_engine.py::fetch_assumption_recommendations()` now queries `query_damodaran_rules("WACC terminal growth rate free cash flow DCF assumptions", n_results=3)` and includes the retrieved rule text in the Gemini prompt, alongside the deterministic smart defaults from the previous pass. `ui/tab_valuation.py` shows the same retrieval in a "📚 Valuation principles referenced" expander for transparency - an analyst can see exactly which principles the recommendation was (asked to be) grounded in, not just take the justification text on faith.

This is a deliberate, documented exception to the otherwise linear `ingestion → financials → valuation → strategy → notebook` dependency order described in `SPEC.md`: `valuation/` now imports from `notebook/`. `notebook/` does not import anything from `valuation/`, so the import graph is still acyclic - see `SPEC.md`'s updated dependency note.

## 5. Structured Grounding Matrix — flag, don't halt

`strategy/grounding_matrix.py::assess_grounding_coverage()` is the deterministic counterpart to `financials/validation.py`'s balance-sheet guardrail, but with an intentionally different failure mode. The Master Plan's language for Step 2 is "halt... rather than processing corrupted data"; for Section 3 it's "flagged as *Unverified Speculation*" - a softer, transparency-oriented bar, not a hard block. A corrupted balance sheet should never reach a valuation; a partially-speculative cross-economy thesis is often just what real-time macro data looks like, and refusing to show it at all would be worse than showing it clearly labeled.

```python
def assess_grounding_coverage(thesis: StrategyThesis) -> GroundingCoverageResult:
    total = len(thesis.grounding_matrix)
    verified = sum(1 for m in thesis.grounding_matrix if m.is_verified)
    coverage_pct = round((verified / total * 100), 1) if total else 0.0
    return GroundingCoverageResult(
        total_metrics=total,
        verified_metrics=verified,
        coverage_pct=coverage_pct,
        is_fully_speculative=(total == 0 or verified == 0),
    )
```

`ui/tab_strategy.py` renders this as a coverage caption in the normal case and a prominent `st.error` banner ("this thesis is currently Unverified Speculation") when `is_fully_speculative` - visible without having to read every row of the matrix to notice nothing in it was actually verified.

## 6. Commodity & Raw Material Tracker

`strategy/commodity_tracker.py::fetch_commodity_trend()` covers the Master Plan's other Section 3 bullet: "DuckDuckGo / Tavily API search for raw material price trends (e.g., ammonia) and margin impact assessments." It reuses `strategy/macro_search.py`'s existing search plumbing (unchanged) and adds a Gemini call with `response_schema=CommodityTrendSignal` to turn raw search snippets into a structured trend direction, magnitude (only if a source explicitly states one), time period, and margin impact assessment - deliberately a Gemini call rather than a regex/keyword parse, since extracting "is this trending up or down, and by how much, per these specific sources" from free text is a reading-comprehension task, not a pattern match. The `is_grounded` field mirrors the grounding-matrix philosophy at the single-signal level: if the search results don't actually support a trend claim, the schema forces an honest `is_grounded=false` rather than letting Gemini fill the gap from its own priors.

`commodity_signal_to_grounding_metric()` converts a `CommodityTrendSignal` into a `GroundingMetric`, so a commodity finding can be cited as one row in a broader cross-economy `StrategyThesis`'s grounding matrix instead of the two features being fully siloed from each other - composable, not required to be used together.

**Deliberately not ticker-scoped.** `commodity_topic` / `commodity_trend` are registered in `core/session_state.py::_DEFAULTS` but intentionally absent from `reset_for_new_ticker()`'s and `app.py`'s invalidation lists - an ammonia price trend doesn't change just because the analyst switched from researching one fertilizer company to another. This is the same "don't apply the same cache-invalidation rule everywhere without checking what it actually depends on" judgment call as `valuation/assumption_engine.py`'s per-variable smart defaults in the previous pass.

## 7. Data Flow

```mermaid
flowchart TD
    subgraph Notebook
        A["ui/tab_notebook.py: save note"] --> B["notebook/db.py: save_entry()<br/>3-table normalized schema"]
        A --> C["notebook/vector_store.py: index_entry()<br/>ChromaDB 'notebook_entries' collection"]
        D["ui/tab_notebook.py: delete note"] --> E["db.delete_entry() + vector_store.delete_indexed_entry()<br/>kept in sync in one click handler"]
    end
    subgraph "Damodaran corpus (Section 4 -> Step 3)"
        F["notebook/damodaran_rules_corpus.py<br/>10 curated rules"] --> G["vector_store._seed_damodaran_rules()<br/>lazy, idempotent"]
        G --> H["ChromaDB 'damodaran_rules' collection"]
        H --> I["valuation/assumption_engine.py<br/>query_damodaran_rules()"]
        I --> J["Gemini prompt grounding"]
    end
    subgraph "Strategy (Section 3)"
        K["ui/tab_strategy.py: research question"] --> L["strategy/thesis_builder.py<br/>fetch_strategy_thesis()"]
        L --> M["strategy/grounding_matrix.py<br/>assess_grounding_coverage() - flag, don't halt"]
        N["ui/tab_strategy.py: commodity input"] --> O["strategy/commodity_tracker.py<br/>fetch_commodity_trend()"]
        O -.optional composition.-> M
    end
```

## 8. Testing & Acceptance Criteria

`tests/test_db.py`: tag round-trip, tag deduplication across entries, cross-ticker tag recall, cascade-delete verified by directly counting junction-table rows (not inferred from a JOIN), tag definitions surviving their last entry's deletion, and both partial and full `update_entry()` paths. `tests/test_vector_store.py`: corpus id uniqueness and required-field integrity, seeding upserts every rule with deterministic ids (mocked collection, no real embedding calls), and query result shaping including the empty-collection case - all mocked so these run without network access or a real embedding pipeline. `tests/test_grounding_matrix.py`: fully verified, fully speculative, empty-matrix, and partial-coverage cases. `tests/test_commodity_tracker.py`: the grounding-metric composition helper's two branches (magnitude present vs. falling back to trend direction; time period present vs. falling back to "recent"). Run with `pytest` from the repo root - 20 new tests across the four files.

## 9. Known Limitations / Follow-ups

`fetch_entries()`/`fetch_entries_by_tag()` do one query for the entry list plus one per-row query for that entry's tags (N+1), rather than a single `GROUP_CONCAT`-based join - a deliberate simplicity-over-premature-optimization choice at the scale of a personal notebook; worth revisiting only if note counts grow large enough to matter. `update_entry()` and `delete_entry()` exist at the `db.py` layer and are wired into the UI for delete only - an in-place edit UI (vs. delete-and-recreate) is a reasonable follow-up, not built here to avoid the added form-state complexity of an edit-mode toggle. The Damodaran rules corpus is static and hand-curated (10 entries); growing it into something more comprehensive, or letting Gemini propose candidate rules for human review before they're added, is future scope. `assess_grounding_coverage()` treats every metric as equally weighted - a thesis with one critical unverified metric and four trivial verified ones currently reads as "80% covered," which may overstate how grounded the actual claim is.
