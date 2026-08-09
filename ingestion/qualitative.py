"""Step 2b (V9): Gemini-backed moat & risk extraction from the annual report.

Companion to financials/data_engine.py: that module gets 100%-accurate
numbers from the Screener export, this pulls the one thing pandas cannot
compute - analyst judgment on competitive moats and risk factors - from the
annual report PDF, via Gemini's native document understanding
(core.gemini_client.generate_structured_from_document). No local PDF text or
table extraction happens anywhere in this call - no pdfplumber.

The prompt explicitly forbids Gemini from stating or estimating any
financial figure: that separation is the entire point of the V9 pivot, so
it's enforced here, not just by convention. See
docs/PRD_ingestion_and_extraction.md.
"""
from __future__ import annotations

import config
from core.gemini_client import generate_structured_from_document
from core.schemas import ExtractedQualitativeAnalysis, QualitativeAnalysis

_PROMPT_TEMPLATE = """\
You are an equity research assistant analyzing the company with ticker '{ticker}'. \
You have been given that company's annual report as a PDF.

Read the Management Discussion & Analysis, Risk Factors, Directors' Report, and \
notes to accounts. Extract ONLY qualitative information:

1. Economic moats / durable competitive advantages the company demonstrates or \
claims (e.g. cost advantage, network effects, intangible assets, switching \
costs, efficient scale, brand, distribution reach).
2. Risk factors disclosed or reasonably inferable from the document (e.g. \
regulatory, competitive, financial, operational, governance, macro, \
customer/supplier concentration).
3. A short (3-5 sentence) neutral summary of management's own commentary on \
strategy and outlook.

Ground every moat and every risk in a direct quote or close paraphrase from the \
document (the "evidence" field) - do not invent claims the document doesn't \
support.

Do NOT state, estimate, restate, or compute any financial figure, ratio, \
growth rate, or number of any kind, even if you see one in the document. \
Financial data is sourced elsewhere in this system with 100% accuracy from \
the Screener.in export; your job is the narrative only.
"""

_SYSTEM_INSTRUCTION = (
    "You are a careful equity analyst. Every claim must be grounded in the "
    "source document. Never report a financial figure."
)


def fetch_qualitative_analysis(ticker: str, report_bytes: bytes) -> QualitativeAnalysis:
    """`report_bytes` is the raw uploaded annual report PDF - required,
    unlike ingestion.extraction.fetch_company_overview's optional one,
    because there is nothing to ground moat/risk "evidence" quotes in
    without a source document. Callers (ui/tab_overview.py) should only
    invoke this when a PDF has actually been uploaded."""
    extracted: ExtractedQualitativeAnalysis = generate_structured_from_document(
        model=config.GEMINI_FLASH_MODEL,
        document_bytes=report_bytes,
        prompt=_PROMPT_TEMPLATE.format(ticker=ticker),
        response_schema=ExtractedQualitativeAnalysis,
        system_instruction=_SYSTEM_INSTRUCTION,
    )
    return QualitativeAnalysis(**extracted.model_dump(), ticker=ticker)
