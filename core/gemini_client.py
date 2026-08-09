"""
Thin, resilient wrapper around the google-genai SDK.

- get_client() is st.cache_resource'd: exactly one Client per Streamlit
  session process, never rebuilt on rerun.
- generate_structured() enforces response_schema/response_mime_type (Master
  Plan Section 5: "Native JSON Schema Enforcement") and wraps every call in
  tenacity exponential backoff (Section 5: "Exponential Backoff & Retries").
- generate_structured_from_document() (V9) is the same contract, grounded in
  an uploaded file via Gemini's native document understanding instead of a
  pre-extracted text string - this is what let ingestion/qualitative.py and
  ingestion/extraction.py stop depending on pdfplumber.
- This module NEVER touches st.session_state directly - caching WHETHER to
  call Gemini at all is core.session_state's job. This module only makes
  the call reliable once it has actually been invoked.
"""
from __future__ import annotations

import io
import logging
import time
from typing import TypeVar

import streamlit as st
from google import genai
from google.genai import types
from pydantic import BaseModel
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

import config

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)

# How long to poll a just-uploaded file for Gemini's Files API to report
# ACTIVE before giving up. Small annual reports process almost instantly;
# this is sized for a large (200+ page) scanned report, not the common case.
_FILE_ACTIVE_POLL_ATTEMPTS = 30
_FILE_ACTIVE_POLL_INTERVAL_SECONDS = 2


@st.cache_resource(show_spinner=False)
def get_client() -> genai.Client:
    """One genai.Client per Streamlit session process. Cached as a resource
    (not session_state) because a client is a connection object, not data."""
    if not config.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set. Add it to your .env file (see .env.example).")
    return genai.Client(api_key=config.GEMINI_API_KEY)


def _is_retryable(exc: BaseException) -> bool:
    """Retry on rate limits / transient server errors only - retrying a
    malformed request just burns quota for no benefit."""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code is not None:
        return code in (429, 500, 502, 503, 504)
    # Unknown exception shape (network hiccup, DNS blip, etc.) - retry cautiously.
    return isinstance(exc, (TimeoutError, ConnectionError))


@retry(
    reraise=True,
    stop=stop_after_attempt(config.GEMINI_MAX_RETRIES),
    wait=wait_exponential(multiplier=config.GEMINI_BACKOFF_BASE_SECONDS, min=1, max=60),
    retry=retry_if_exception(_is_retryable),
)
def _call_gemini(model: str, contents, cfg: "types.GenerateContentConfig"):
    """`contents` is whatever google-genai's generate_content accepts: a bare
    prompt string (generate_structured) or a list mixing an uploaded file
    object with a text prompt (generate_structured_from_document)."""
    client = get_client()
    return client.models.generate_content(model=model, contents=contents, config=cfg)


def _parse_response(response, response_schema: type[SchemaT]) -> SchemaT:
    # google-genai parses straight into .parsed when response_schema is a
    # Pydantic model; fall back to manual validation defensively in case of
    # an SDK/API version mismatch.
    if getattr(response, "parsed", None) is not None:
        return response.parsed
    return response_schema.model_validate_json(response.text)


def generate_structured(
    *,
    model: str,
    prompt: str,
    response_schema: type[SchemaT],
    system_instruction: str | None = None,
    temperature: float = 0.2,
) -> SchemaT:
    """Call Gemini once and return a validated `response_schema` instance.

    Retries with exponential backoff on rate limits / transient 5xxs
    (Master Plan Section 5). Exhausted retries or a bad request raise -
    core.session_state.get_or_fetch decides how the UI surfaces that, this
    function never swallows an error silently.
    """
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=response_schema,
        system_instruction=system_instruction,
        temperature=temperature,
    )
    response = _call_gemini(model=model, contents=prompt, cfg=cfg)
    return _parse_response(response, response_schema)


def upload_document(file_bytes: bytes, mime_type: str = "application/pdf"):
    """Upload a document to Gemini's Files API and block until it's ACTIVE.

    Shared by every call site that grounds a prompt in a native document
    (PDF text, tables, charts, layout) instead of pre-extracted text -
    ingestion/extraction.py's Company Overview call and
    ingestion/qualitative.py's moat/risk extraction both go through this
    rather than each re-implementing the upload+poll dance. Not wrapped in
    the same tenacity retry as _call_gemini (uploads fail differently than
    generation calls); a transient upload failure currently just raises.
    """
    client = get_client()
    uploaded = client.files.upload(file=io.BytesIO(file_bytes), config=dict(mime_type=mime_type))

    for _ in range(_FILE_ACTIVE_POLL_ATTEMPTS):
        info = client.files.get(name=uploaded.name)
        if info.state.name == "ACTIVE":
            return info
        if info.state.name == "FAILED":
            raise RuntimeError("Gemini failed to process the uploaded document.")
        time.sleep(_FILE_ACTIVE_POLL_INTERVAL_SECONDS)

    raise RuntimeError("Timed out waiting for Gemini to finish processing the uploaded document.")


def generate_structured_from_document(
    *,
    model: str,
    document_bytes: bytes,
    prompt: str,
    response_schema: type[SchemaT],
    document_mime_type: str = "application/pdf",
    system_instruction: str | None = None,
    temperature: float = 0.2,
) -> SchemaT:
    """Same contract as generate_structured(), but the prompt is grounded in
    an uploaded document via Gemini's native file understanding instead of a
    pre-extracted text string - see the V9 section of
    docs/PRD_ingestion_and_extraction.md. The generate_content call itself
    shares _call_gemini's retry/backoff policy; only the upload step does not
    (see upload_document's docstring).
    """
    uploaded = upload_document(document_bytes, mime_type=document_mime_type)
    cfg = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=response_schema,
        system_instruction=system_instruction,
        temperature=temperature,
    )
    response = _call_gemini(model=model, contents=[uploaded, prompt], cfg=cfg)
    return _parse_response(response, response_schema)
