"""
Pydantic schemas shared by every Gemini structured-output call and by
st.session_state. Passing a Pydantic model as `response_schema` to the
google-genai SDK guarantees Gemini returns matching, parseable JSON
(V8 Master Plan Section 5: "Native JSON Schema Enforcement").

Convention: where a model mixes LLM-authored fields with pipeline metadata
we already know (ticker, timestamps, source), the metadata lives on a
*wrapper* model so Gemini is never asked to invent data we should stamp
ourselves. See ingestion/extraction.py, ingestion/qualitative.py,
valuation/assumption_engine.py and strategy/thesis_builder.py.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --- Step 1: Automated Data Ingestion & Overview ----------------------------

class RevenueSegment(BaseModel):
    segment_name: str
    revenue_share_pct: float = Field(ge=0, le=100)
    notes: Optional[str] = None


class CompanyOverview(BaseModel):
    company_name: str
    ticker: Optional[str] = None  # stamped by ingestion/extraction.py, not the LLM
    major_product_lines: list[str]
    revenue_segmentation: list[RevenueSegment]
    direct_competitors: list[str]
    estimated_market_share_pct: Optional[float] = Field(default=None, ge=0, le=100)
    summary: str


# --- Step 2: Financial Extraction -------------------------------------------

class IncomeStatement(BaseModel):
    fiscal_year: str
    revenue: float
    cost_of_goods_sold: Optional[float] = None
    gross_profit: Optional[float] = None
    operating_expenses: Optional[float] = None
    operating_income: Optional[float] = None
    net_income: float
    ebitda: Optional[float] = None


class BalanceSheet(BaseModel):
    fiscal_year: str
    total_assets: float
    total_liabilities: float
    total_equity: float
    total_debt: Optional[float] = None
    cash_and_equivalents: Optional[float] = None


class CashFlowStatement(BaseModel):
    fiscal_year: str
    operating_cash_flow: float
    capital_expenditures: Optional[float] = None
    free_cash_flow: Optional[float] = None
    financing_cash_flow: Optional[float] = None
    investing_cash_flow: Optional[float] = None


class ExtractedFinancials(BaseModel):
    """Exact shape Gemini is asked to produce for Step 2."""
    income_statements: list[IncomeStatement]
    balance_sheets: list[BalanceSheet]
    cash_flow_statements: list[CashFlowStatement]


class FinancialStatements(ExtractedFinancials):
    """What actually gets cached in session_state - adds pipeline metadata
    that financials/data_engine.py stamps on after parsing returns."""
    source: str = Field(
        description=(
            "'screener_excel_export' (V9 - deterministic pandas parse, the "
            "default path) or 'llm_general_knowledge' (legacy fallback with "
            "no source document at all). 'annual_report_pdf' was the V8 "
            "pdfplumber+LLM-tabular value; retired, kept only so any "
            "previously-cached session data still validates."
        )
    )
    extracted_at: datetime = Field(default_factory=_utcnow)


class BalanceCheckResult(BaseModel):
    """Output of the deterministic Python guardrail - never produced by the LLM."""
    fiscal_year: str
    total_assets: float
    liabilities_plus_equity: float
    delta: float
    delta_pct: float
    is_balanced: bool


class FinancialRatios(BaseModel):
    fiscal_year: str
    roic_pct: Optional[float] = None
    debt_to_equity: Optional[float] = None
    operating_margin_pct: Optional[float] = None
    net_margin_pct: Optional[float] = None


# --- Step 2b (V9): Qualitative Moat & Risk Analysis --------------------------
# Companion to Step 2's now-deterministic financial extraction
# (financials/data_engine.py): where that module gets 100%-accurate numbers
# straight from the Screener export, this pulls the one thing pandas cannot
# compute - analyst judgment on competitive moats and risk factors - from
# the same annual report PDF, via Gemini's native document understanding
# (see ingestion/qualitative.py; no local PDF text/table extraction is
# involved). The extraction prompt explicitly forbids Gemini from stating or
# estimating any financial figure here - numbers belong exclusively to
# financials/data_engine.py.

class MoatFactor(BaseModel):
    category: Literal[
        "cost_advantage", "network_effect", "intangible_assets", "switching_costs",
        "efficient_scale", "brand", "distribution", "other",
    ]
    description: str
    evidence: str = Field(description="Direct quote or close paraphrase from the document grounding this claim.")
    strength: Literal["weak", "moderate", "strong"]


class RiskFactor(BaseModel):
    category: Literal[
        "regulatory", "competitive", "financial", "operational",
        "governance", "macro", "concentration", "other",
    ]
    description: str
    evidence: str = Field(description="Direct quote or close paraphrase from the document grounding this claim.")
    severity: Literal["low", "medium", "high"]


class ExtractedQualitativeAnalysis(BaseModel):
    """Exact shape Gemini is asked to produce for Step 2b."""
    company_name: Optional[str] = None
    fiscal_year: Optional[str] = None
    moats: list[MoatFactor] = Field(default_factory=list)
    risks: list[RiskFactor] = Field(default_factory=list)
    management_commentary_summary: str = ""


class QualitativeAnalysis(ExtractedQualitativeAnalysis):
    """What actually gets cached in session_state - adds pipeline metadata
    that ingestion/qualitative.py stamps on after the Gemini call returns."""
    ticker: str  # stamped from our own input, not the LLM - same convention as CompanyOverview.ticker
    extracted_at: datetime = Field(default_factory=_utcnow)


# --- Step 3: Valuation Workbench --------------------------------------------

class AssumptionRecommendation(BaseModel):
    """One row of the Assumption Engine: Gemini's suggested value, its
    justification, and the slider bounds the UI should render."""
    variable_name: str
    unit: str
    gemini_recommended_value: float
    justification: str
    min_bound: float
    max_bound: float
    default_value: float


class RecommendedAssumptions(BaseModel):
    """Exact shape Gemini is asked to produce for Step 3."""
    assumptions: list[AssumptionRecommendation]


class ValuationAssumptionSet(BaseModel):
    """What actually gets cached in session_state."""
    ticker: str
    assumptions: list[AssumptionRecommendation]
    generated_at: datetime = Field(default_factory=_utcnow)


class DCFOutput(BaseModel):
    """Pure deterministic math output (valuation/damodaran_rules.py) - never
    an LLM response_schema target."""
    ticker: str
    intrinsic_value_per_share: float
    current_price: Optional[float] = None
    upside_downside_pct: Optional[float] = None
    wacc_pct: float
    terminal_growth_pct: float


class ReverseDCFOutput(BaseModel):
    """Pure deterministic math output (valuation/damodaran_rules.py): the
    single-stage Gordon Growth equation solved backwards for the perpetual
    growth rate implied by the CURRENT market price, holding WACC and FCF
    Base fixed. Never an LLM response_schema target."""
    ticker: str
    current_price: float
    implied_growth_pct: float
    wacc_pct: float
    is_mathematically_valid: bool  # implied growth < WACC - required for a finite Gordon Growth value
    plausibility_note: Optional[str] = None


# --- Section 3: Deep Strategy, Macro & Risk Module --------------------------

class GroundingMetric(BaseModel):
    metric_name: str
    value: Optional[str] = None
    is_verified: bool = False  # False -> UI renders "Unverified Speculation"


class StrategyThesis(BaseModel):
    topic: str  # stamped by strategy/thesis_builder.py, not the LLM
    grounding_matrix: list[GroundingMetric]
    thesis: str


# --- Section 4: Notebook -----------------------------------------------------

class NotebookEntry(BaseModel):
    id: Optional[int] = None
    ticker: str
    note_text: str
    tags: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class CommodityTrendSignal(BaseModel):
    """Section 3: Commodity & Geopolitics Tracking (strategy/commodity_tracker.py)."""
    commodity: str  # stamped by strategy/commodity_tracker.py, not the LLM
    trend_direction: str  # "up" | "down" | "flat" | "mixed" | "unclear"
    magnitude_note: Optional[str] = None  # e.g. "+18% YoY" only if a source states a figure
    time_period: Optional[str] = None
    margin_impact_assessment: str
    is_grounded: bool  # False if search results didn't actually support a stated trend
    source_snippets: list[str] = Field(default_factory=list)


class GroundingCoverageResult(BaseModel):
    """Deterministic, non-LLM assessment of a StrategyThesis's grounding
    matrix (strategy/grounding_matrix.py) - never an LLM response_schema target."""
    total_metrics: int
    verified_metrics: int
    coverage_pct: float
    is_fully_speculative: bool
