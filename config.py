"""
Central configuration for the AI Fundamental Stock Analysis Agent.

Every other module imports constants from here instead of calling
os.getenv() ad hoc - this is the one file that knows about the filesystem
layout and environment variables.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --- Paths -------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
CHROMA_DIR = DATA_DIR / "chroma"
SQLITE_PATH = DATA_DIR / "notebook.db"
TEMPLATE_DCF_PATH = ROOT_DIR / "assets" / "templates" / "template_dcf.xlsx"

# Created eagerly so every module can assume these paths exist - avoids
# scattering mkdir() calls across ingestion/financials/notebook code.
DATA_DIR.mkdir(parents=True, exist_ok=True)
CHROMA_DIR.mkdir(parents=True, exist_ok=True)

# --- Gemini --------------------------------------------------------------------
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")

# Verify against https://ai.google.dev/gemini-api/docs/models before every
# release. Google retires Gemini model IDs on ~6-12 month cycles - the V8
# Master Plan's original targets (Gemini 1.5 Pro / Flash) are already
# retired. As of mid-2026, Flash-tier models remain free-tier eligible;
# Pro-tier models moved to paid-only billing in April 2026, which changes
# the plan's "100% Zero additional cost" assumption for Step 3 deep
# reasoning calls specifically - flag this to the user before they rely on it.
GEMINI_FLASH_MODEL = os.getenv("GEMINI_FLASH_MODEL", "gemini-3.6-flash")  # Steps 1 & 2: bulk/cheap extraction
GEMINI_PRO_MODEL = os.getenv("GEMINI_PRO_MODEL", "gemini-3.1-pro-preview")  # Step 3 + Section 3: deep reasoning (paid tier)

GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "5"))
GEMINI_BACKOFF_BASE_SECONDS = float(os.getenv("GEMINI_BACKOFF_BASE_SECONDS", "2"))

# --- Optional macro/strategy search --------------------------------------------
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")  # unset -> falls back to free ddgs search

# --- Deterministic guardrails ----------------------------------------------------
BALANCE_SHEET_TOLERANCE_PCT = float(os.getenv("BALANCE_SHEET_TOLERANCE_PCT", "0.5"))  # Step 2 hard check
HISTORICAL_FALLBACK_YEARS = int(os.getenv("HISTORICAL_FALLBACK_YEARS", "3"))  # Smart Defaults window

# --- Step 3: Valuation Workbench smart-default fallbacks --------------------------
# These are NOT "3-year averages of everything" - WACC and Terminal Growth are
# not historical-average concepts (see valuation/assumption_engine.py's
# build_smart_defaults docstring for the per-variable rationale).
DEFAULT_WACC_PCT = float(os.getenv("DEFAULT_WACC_PCT", "10.0"))  # flat fallback; CAPM build-up is Phase 2 scope
DEFAULT_TERMINAL_GROWTH_PCT = float(os.getenv("DEFAULT_TERMINAL_GROWTH_PCT", "3.0"))  # conservative long-run macro proxy
REVERSE_DCF_PLAUSIBILITY_CEILING_PCT = float(
    os.getenv("REVERSE_DCF_PLAUSIBILITY_CEILING_PCT", "6.0")
)  # rough long-run global nominal GDP ceiling for reverse-DCF sanity checks

# --- App metadata -----------------------------------------------------------------
APP_TITLE = "AI Fundamental Stock Analysis Agent"
APP_ICON = "📊"
