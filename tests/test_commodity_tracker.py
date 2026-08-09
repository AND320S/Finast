"""Unit tests for strategy/commodity_tracker.py's grounding-matrix
composition helper. Run with: pytest"""
from core.schemas import CommodityTrendSignal
from strategy.commodity_tracker import commodity_signal_to_grounding_metric


def test_grounded_signal_produces_verified_metric_with_magnitude():
    signal = CommodityTrendSignal(
        commodity="ammonia",
        trend_direction="up",
        magnitude_note="+18% YoY",
        time_period="last 6 months",
        margin_impact_assessment="Fertilizer producers face input cost pressure.",
        is_grounded=True,
    )
    metric = commodity_signal_to_grounding_metric(signal)

    assert metric.is_verified
    assert "ammonia" in metric.metric_name
    assert "last 6 months" in metric.metric_name
    assert metric.value == "+18% YoY"


def test_ungrounded_signal_produces_unverified_metric_falling_back_to_direction():
    signal = CommodityTrendSignal(
        commodity="obscure-mineral-x",
        trend_direction="unclear",
        margin_impact_assessment="No usable search results.",
        is_grounded=False,
    )
    metric = commodity_signal_to_grounding_metric(signal)

    assert not metric.is_verified
    assert metric.value == "unclear"  # falls back to trend_direction when no magnitude_note
    assert "recent" in metric.metric_name  # falls back when time_period is None
