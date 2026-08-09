"""
Curated corpus of Damodaran-style valuation heuristics, seeded into
ChromaDB's "damodaran_rules" collection (see vector_store.py) for semantic
retrieval. These are well-established valuation principles (Aswath
Damodaran's published teaching - "Investment Valuation", NYU Stern course
materials), written here as short, independently retrievable text chunks.

This is deliberately just the citable reasoning *behind* the math - per
the Master Plan ("Aswath Damodaran Python rule modules (executable logic,
not just text chunks)"), the EXECUTABLE math lives in
valuation/damodaran_rules.py. This corpus grounds Gemini's narrative
assumption recommendations in named principles; it is not a substitute
for the deterministic calculations.

Each rule has a stable id - never reuse or renumber an id once shipped, it
is the upsert key that keeps re-seeding idempotent (see
vector_store.py::_seed_damodaran_rules) - and a category loosely matching
the assumption variables in valuation/assumption_engine.py.
"""

DAMODARAN_RULES: list[dict[str, str]] = [
    {
        "id": "rule-001",
        "category": "terminal_value",
        "text": (
            "A stable-growth terminal value assumption should never exceed the "
            "risk-free rate of the currency the cash flows are denominated in - "
            "no company can grow faster than the economy it operates in, forever."
        ),
    },
    {
        "id": "rule-002",
        "category": "cost_of_capital",
        "text": (
            "Cost of equity via CAPM = risk-free rate + beta x equity risk "
            "premium. Use a bottom-up (industry-average) unlevered beta "
            "re-levered to the company's own debt-to-equity ratio, rather than "
            "the company's own regression beta, which is noisy for individual stocks."
        ),
    },
    {
        "id": "rule-003",
        "category": "cost_of_capital",
        "text": (
            "WACC weights should use the market value of equity and debt, not "
            "book value - book equity in particular can diverge wildly from "
            "market capitalization and will distort the weighting."
        ),
    },
    {
        "id": "rule-004",
        "category": "growth",
        "text": (
            "Reinvestment rate and return on capital jointly determine growth: "
            "growth = reinvestment rate x ROIC. A high assumed growth rate paired "
            "with a low reinvestment rate is internally inconsistent."
        ),
    },
    {
        "id": "rule-005",
        "category": "growth",
        "text": (
            "When ROIC exceeds WACC, growth creates value; when ROIC is below "
            "WACC, growth destroys value - check the spread before assuming more "
            "growth is automatically positive for intrinsic value."
        ),
    },
    {
        "id": "rule-006",
        "category": "relative_valuation",
        "text": (
            "Use forward (next-twelve-month) multiples, not trailing multiples, "
            "for peer comparison where earnings are growing or cyclical - "
            "trailing multiples embed stale, already-priced-in information."
        ),
    },
    {
        "id": "rule-007",
        "category": "balance_sheet",
        "text": (
            "Cash, marketable securities, and minority cross-holdings should be "
            "valued separately from core operating assets and added back after "
            "discounting operating cash flows - don't let them distort operating "
            "margin or reinvestment assumptions."
        ),
    },
    {
        "id": "rule-008",
        "category": "risk",
        "text": (
            "For emerging-market or country-specific risk exposure, adjust "
            "either the risk-free rate (add a country default spread) or beta "
            "(scale by relative equity market volatility) - adjusting both "
            "compounds the same risk twice."
        ),
    },
    {
        "id": "rule-009",
        "category": "margins",
        "text": (
            "Normalize operating margins across a full business or commodity "
            "cycle before using them as a terminal-year assumption - a margin "
            "captured at a cyclical peak or trough will overstate or understate "
            "steady-state profitability."
        ),
    },
    {
        "id": "rule-010",
        "category": "market_pricing",
        "text": (
            "Before asserting a stock is mispriced, reverse-engineer what "
            "growth, margin, or return assumptions the current market price "
            "already implies - a forward DCF that disagrees with the market is "
            "only informative once you understand what the market is pricing "
            "in and why."
        ),
    },
]
