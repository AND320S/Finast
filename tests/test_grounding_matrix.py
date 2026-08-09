"""Unit tests for strategy/grounding_matrix.py. Run with: pytest"""
import pytest

from core.schemas import GroundingMetric, StrategyThesis
from strategy.grounding_matrix import assess_grounding_coverage


def test_fully_verified_thesis():
    thesis = StrategyThesis(
        topic="test",
        grounding_matrix=[
            GroundingMetric(metric_name="GDP per capita", value="$2,600", is_verified=True),
            GroundingMetric(metric_name="EV subsidy level", value="15%", is_verified=True),
        ],
        thesis="...",
    )
    result = assess_grounding_coverage(thesis)
    assert result.coverage_pct == 100.0
    assert not result.is_fully_speculative


def test_fully_speculative_thesis():
    thesis = StrategyThesis(
        topic="test",
        grounding_matrix=[GroundingMetric(metric_name="GDP per capita", value=None, is_verified=False)],
        thesis="...",
    )
    result = assess_grounding_coverage(thesis)
    assert result.coverage_pct == 0.0
    assert result.is_fully_speculative


def test_empty_matrix_counts_as_fully_speculative():
    thesis = StrategyThesis(topic="test", grounding_matrix=[], thesis="...")
    result = assess_grounding_coverage(thesis)
    assert result.total_metrics == 0
    assert result.is_fully_speculative


def test_partial_coverage():
    thesis = StrategyThesis(
        topic="test",
        grounding_matrix=[
            GroundingMetric(metric_name="A", value="1", is_verified=True),
            GroundingMetric(metric_name="B", value=None, is_verified=False),
            GroundingMetric(metric_name="C", value=None, is_verified=False),
        ],
        thesis="...",
    )
    result = assess_grounding_coverage(thesis)
    assert result.coverage_pct == pytest.approx(33.3, abs=0.1)
    assert not result.is_fully_speculative
