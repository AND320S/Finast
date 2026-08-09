"""Section 3: Structured Grounding Matrix guardrail (Master Plan: "Cross-
economy comparative reasoning... requires populating a mandatory metrics
table... Missing data is flagged as Unverified Speculation").

Deterministic, non-LLM assessment of how well-grounded a thesis's
comparative claims actually are. Unlike financials/validation.py's balance
check, this does NOT raise or halt anything - a thesis with some
speculative rows is still useful context, it just needs an honest coverage
label rather than a hard block. The distinction is deliberate: a wrong
balance sheet is corrupted data that should never reach a valuation; a
partially-speculative macro thesis is normal (real-time cross-economy data
is often genuinely incomplete), and the right response is transparency,
not refusal.
"""
from __future__ import annotations

from core.schemas import GroundingCoverageResult, StrategyThesis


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
