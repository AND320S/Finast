"""Step 1: Gemini-backed company overview extraction.

V9: takes the annual report PDF's raw bytes directly and lets Gemini read it
natively (text, tables, charts, layout) via
core.gemini_client.generate_structured_from_document - no local PDF text
extraction. ingestion/pdf_extractor.py (pdfplumber) is retired; this is now
the only place in the ingestion pipeline that touches an uploaded PDF at
all, alongside ingestion/qualitative.py's moat/risk extraction.
"""
from __future__ import annotations

import config
from core.gemini_client import generate_structured, generate_structured_from_document
from core.schemas import CompanyOverview

_TASK_INSTRUCTION = (
    "extract: major product lines, revenue segmentation by %, direct "
    "competitors, and an estimated market share."
)
_SYSTEM_INSTRUCTION = "Be precise. If a figure is not stated in the source text, omit it rather than guessing."


def fetch_company_overview(ticker: str, report_bytes: bytes | None) -> CompanyOverview:
    """`report_bytes` is the raw uploaded PDF, or None if the user only
    entered a ticker. With a PDF, Gemini reads it directly; without one, it
    falls back to general knowledge of the company (same behavior V8 had
    for a ticker-only run - only the input path changed)."""
    if report_bytes:
        overview = generate_structured_from_document(
            model=config.GEMINI_FLASH_MODEL,
            document_bytes=report_bytes,
            prompt=f"You are analyzing the company with ticker '{ticker}'. From the attached annual report, {_TASK_INSTRUCTION}",
            response_schema=CompanyOverview,
            system_instruction=_SYSTEM_INSTRUCTION,
        )
    else:
        overview = generate_structured(
            model=config.GEMINI_FLASH_MODEL,
            prompt=(
                f"You are analyzing the company with ticker '{ticker}'. No annual "
                f"report was uploaded - rely on general knowledge of the company "
                f"and flag anything uncertain, then {_TASK_INSTRUCTION}"
            ),
            response_schema=CompanyOverview,
            system_instruction=_SYSTEM_INSTRUCTION,
        )
    overview.ticker = ticker  # stamp our own input rather than trust the LLM's echo
    return overview
