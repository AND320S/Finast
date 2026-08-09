# AI Fundamental Stock Analysis Agent — Technical Spec: Core Repository & Streamlit Entry Point

Companion spec to the V8 Master Plan & PRD, covering the Phase 1 scaffolding: repository layout, dependency manifest, the Streamlit entry point, and the session-state architecture that guarantees Gemini calls and financial extractions are never re-triggered by UI interaction. Damodaran valuation rule depth, the Excel writer's full cell mapping, and ChromaDB retrieval quality are intentionally left as light, working stubs — those are Phase 2/3 deliverables per the roadmap in Section 7 of the Master Plan.

## 1. Directory Layout

```
stock-research-agent/
├── app.py                        # Streamlit entry point - multi-tab dashboard
├── config.py                     # Env loading, model names, paths, constants
├── requirements.txt
├── .env.example
├── .gitignore
├── SPEC.md                       # This document
│
├── docs/
│   ├── PRD_ingestion_and_extraction.md   # Deep-dive PRD for Step 1 + Step 2
│   ├── PRD_valuation_workbench_and_excel_engine.md   # Deep-dive PRD for Step 3
│   └── PRD_strategy_module_and_notebook.md   # Deep-dive PRD for Section 3 + Section 4
│
├── core/                         # Cross-cutting infrastructure
│   ├── __init__.py
│   ├── schemas.py                 # Pydantic models (Gemini response_schema targets)
│   ├── gemini_client.py           # Cached client + retry/backoff + structured calls
│   └── session_state.py           # st.session_state contract (see Section 5)
│
├── ingestion/                    # Step 1: Automated Data Ingestion & Overview
│   ├── __init__.py
│   ├── market_data.py             # yfinance ticker snapshot
│   ├── extraction.py              # Gemini call (native PDF) -> CompanyOverview
│   └── qualitative.py             # V9 Step 2b: Gemini call (native PDF) -> QualitativeAnalysis (moats/risks)
│
├── financials/                   # Step 2: Financial Extraction & Validation
│   ├── __init__.py
│   ├── data_engine.py             # V9: pandas -> FinancialStatements from a Screener.in .xlsx export
│   ├── validation.py              # Deterministic balance-sheet guardrail + hard halt
│   └── ratios.py                  # ROIC, D/E, margins
│
├── valuation/                    # Step 3: Valuation Workbench
│   ├── __init__.py
│   ├── assumption_engine.py       # Per-variable smart defaults + Gemini recommendations
│   ├── damodaran_rules.py         # Deterministic forward + reverse DCF math
│   ├── excel_engine.py            # OpenPyXL -> template_dcf.xlsx named ranges, formulas preserved
│   └── excel_writer.py            # Deprecated - re-export shim, see excel_engine.py
│
├── strategy/                     # Section 3: Deep Strategy, Macro & Risk
│   ├── __init__.py
│   ├── macro_search.py            # ddgs / Tavily web search
│   ├── thesis_builder.py          # Gemini call -> StrategyThesis (grounding matrix)
│   ├── grounding_matrix.py        # Deterministic coverage check - flags, doesn't halt
│   └── commodity_tracker.py       # Gemini call -> CommodityTrendSignal (raw material trends)
│
├── notebook/                     # Section 4: Thesis Notebook
│   ├── __init__.py
│   ├── db.py                      # SQLite - normalized 3-table schema, full CRUD
│   ├── vector_store.py            # ChromaDB - notes + Damodaran rules, 2 collections
│   └── damodaran_rules_corpus.py  # Curated valuation heuristics seeded into ChromaDB
│
├── ui/                            # One render() per dashboard tab
│   ├── __init__.py
│   ├── tab_overview.py
│   ├── tab_financials.py
│   ├── tab_valuation.py
│   ├── tab_strategy.py
│   └── tab_notebook.py
│
├── assets/templates/
│   └── README.md                  # Named-range contract for template_dcf.xlsx
│
├── data/                          # Runtime state, gitignored (created on first run)
│   └── chroma/
│
└── tests/
    ├── __init__.py
    ├── test_validation.py
    ├── test_ratios.py
    ├── test_data_engine.py
    ├── test_damodaran_rules.py
    ├── test_excel_engine.py
    ├── test_db.py
    ├── test_vector_store.py
    ├── test_grounding_matrix.py
    └── test_commodity_tracker.py
```

`docs/PRD_ingestion_and_extraction.md` is the detailed functional spec for Step 1 and Step 2 — module-level design, the exact Pydantic schema and Gemini `response_schema` wiring, the balance-sheet equation, and the halt-on-failure error path. `docs/PRD_valuation_workbench_and_excel_engine.md` covers Step 3 — forward/reverse DCF derivations, the per-variable smart-defaults rationale, and the Excel formula-preservation guarantee. `docs/PRD_strategy_module_and_notebook.md` covers Section 3 + Section 4 — the normalized SQLite schema, the dual-collection ChromaDB design, and the grounding-matrix "flag, don't halt" philosophy. This document stays at the repo-architecture level; go to those for step-level detail.

The dependency direction is *almost* a straight line that never cycles back: `config` → `core.schemas` → `core.gemini_client` / `core.session_state` → the domain packages (`ingestion`, `financials`, `valuation`, `strategy`, `notebook`) → `ui` → `app.py`. Each domain package maps 1:1 to a section of the Master Plan (ingestion = Step 1, financials = Step 2, valuation = Step 3, strategy = Section 3, notebook = Section 4), and within each package, any function that calls Gemini lives in its own `extraction.py`/`thesis_builder.py`/etc. module — never inline inside a `ui/tab_*.py` file. That separation is what makes it possible to say with confidence that "nothing in the UI layer can call Gemini directly." One documented exception to the linear ordering: `valuation/assumption_engine.py` also imports `notebook/vector_store.py` to ground Gemini's DCF assumption recommendations in the curated Damodaran rules corpus (see `PRD_strategy_module_and_notebook.md` §4). `notebook/` imports nothing from `valuation/`, so the graph is still acyclic — just not a strict total order anymore.

`data/` and `assets/templates/` are runtime/asset directories, not source: `config.py` creates `data/` and `data/chroma/` automatically on first run, and `assets/templates/template_dcf.xlsx` is a binary asset you supply (see `assets/templates/README.md`) rather than something this scaffold can generate.

## 2. Dependency Manifest (`requirements.txt`)

Two choices in the manifest are currency-sensitive and worth calling out. First, `google-genai` is the current unified Google SDK; the older `google-generativeai` package it replaces is deprecated. Second, the free web-search library used for Section 3's macro/commodity tracking is `ddgs`, not `duckduckgo-search` — that package was renamed in 2025, and the old name now just prints a deprecation warning pointing at `ddgs`.

More importantly, the Master Plan's "100% Zero additional cost" framing needs a caveat: as of April 2026 Google restructured the Gemini API free tier so that only Flash-tier models remain free (rate-limited); Pro-tier models are paid-only. `config.py` still points Step 3's deep-reasoning calls at a Pro model by default since that's what the plan specifies for valuation reasoning, but this now carries real per-token cost — both model names are environment-variable overrides (`GEMINI_FLASH_MODEL` / `GEMINI_PRO_MODEL`) precisely so you can repoint everything at Flash-only if you want to preserve the zero-cost constraint, without touching code. Model IDs move fast; verify current ones at ai.google.dev/gemini-api/docs/models before each release rather than trusting the defaults long-term.

## 3. Streamlit Entry Point (`app.py`)

`app.py` calls `init_session_state()` immediately after `st.set_page_config()` and before any widget exists, then renders a sidebar (ticker input, an optional annual-report PDF uploader, an optional Screener.in Excel uploader, a single "Run / Refresh Analysis" button) and five tabs — Overview, Financials, Valuation Workbench, Strategy & Macro, Notebook — each delegating to a `render()` function in `ui/`. The two uploads are independent (V9): a new PDF only invalidates `company_overview`/`qualitative_analysis`, a new Excel export only invalidates `financial_statements`/`financial_ratios` and everything downstream of them. Submitting a new ticker calls `reset_for_new_ticker()`, which invalidates every downstream cached payload so tab 2 can never silently show the previous company's financials after you switch tickers.

The sidebar also surfaces a `fetch_call_count` diagnostic metric with a caption telling you it should not increase when you move sliders in the Valuation tab — this turns requirement #4 into something you can empirically verify at runtime rather than just trust.

## 4. Session-State Architecture

This is the mechanism that satisfies "button clicks and UI slider adjustments will never trigger duplicate API calls to Gemini" (Master Plan Section 5), implemented as three independent layers in `core/session_state.py`:

**Idempotent initialization.** `init_session_state()` seeds every state key only if it's missing. Streamlit reruns the entire script top-to-bottom on every widget interaction, including a slider drag — idempotent init means a rerun never wipes out data already fetched earlier in the session.

**The `get_or_fetch` gate.** Every Gemini call and every document re-parse is required to go through `get_or_fetch(cache_key, fetch_fn)`, which only invokes `fetch_fn()` if `st.session_state[cache_key]` is still `None`. This is a stronger guarantee than `st.cache_data`: it's not keyed on function arguments at all, so there's no way for an unrelated slider rerun to accidentally produce a new cache key and a new API call. The only ways to force a re-fetch are explicit: `invalidate()` (wired to "Re-run" buttons) or `reset_for_new_ticker()`.

**`st.form` isolation for the Assumption Engine.** Sliders in `ui/tab_valuation.py` sit inside `st.form("assumption_form")`. Streamlit forms don't rerun the script on every widget change — only on submit — so dragging a slider doesn't even trigger a script rerun, let alone reach the `get_or_fetch` gate. Recomputing the DCF itself (`valuation/damodaran_rules.run_dcf`) is deliberately *not* wrapped in `get_or_fetch`: it's pure deterministic math with no external call, so it's meant to recompute on every form submission. The distinction that matters is expensive/quota-limited (Gemini calls, including native PDF reads) vs. cheap/deterministic (Screener Excel parsing, ratio math, DCF math) — only the former strictly needs the None-check caching pattern, though `financial_statements` uses it too since re-parsing on every rerun is wasteful even when it's free.

One convention makes this auditable: every session-state key with a default of `None` is a "fetched payload" key and must only ever be written by `get_or_fetch()` or `invalidate()`, never assigned to directly from UI code. `core/session_state.py`'s docstring states this explicitly, and `get_or_fetch` raises `KeyError` if you pass a `cache_key` that wasn't pre-registered in `_DEFAULTS` — you can't accidentally bypass the contract by inventing a new key inline.

## 5. Known Gaps / Next Steps

Real, working code exists for deterministic Screener Excel ingestion, native-PDF qualitative extraction (Company Overview + Moats & Risks), yfinance snapshots, the balance-sheet guardrail, the ratio engine, forward + reverse DCF, per-variable smart defaults, the Excel export engine, normalized SQLite notebook persistence, and dual-collection ChromaDB indexing/recall — these aren't placeholders. Remaining scaffolding, pending Phase 2/3 work: `valuation/damodaran_rules.py` implements only single-stage Gordon-growth models (forward and reverse) rather than the full Damodaran rule library (multi-stage FCF projection, WACC build-up from CAPM, country risk premia, industry beta unlevering); `valuation/excel_engine.py` writes to named ranges but the actual `template_dcf.xlsx` asset doesn't exist yet and needs to be authored and dropped into `assets/templates/`; ROIC in `financials/ratios.py` uses a simplified operating-income proxy rather than a proper NOPAT calculation with an explicit tax rate; `notebook/db.py`'s tag lookups are N+1 queries rather than a single joined query (fine at personal-notebook scale); the Damodaran rules corpus is a static, hand-curated list of 10 entries; and `strategy/grounding_matrix.py`'s coverage percentage weights every metric equally regardless of how central it is to the thesis.

## 6. Setup

```bash
cd stock-research-agent
python -m venv .venv && source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env   # then fill in GEMINI_API_KEY
streamlit run app.py
pytest                  # run the guardrail/ratio unit tests
```
