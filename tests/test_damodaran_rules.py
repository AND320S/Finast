"""Unit tests for valuation/damodaran_rules.py's DCF and Reverse DCF math.
Run with: pytest"""
from unittest.mock import patch

import pytest

from valuation.damodaran_rules import run_dcf, run_reverse_dcf


def _fake_snapshot(current_price):
    return {
        "current_price": current_price,
        "market_cap": None,
        "sector": None,
        "industry": None,
        "trailing_pe": None,
        "shares_outstanding": None,
    }


ASSUMPTIONS = {
    "WACC": 10.0,
    "Terminal Growth Rate": 4.0,
    "Free Cash Flow Base": 1000.0,
    "Shares Outstanding": 100.0,
}


@patch("valuation.damodaran_rules.fetch_ticker_snapshot")
def test_forward_dcf_matches_hand_calculation(mock_snapshot):
    mock_snapshot.return_value = _fake_snapshot(current_price=None)
    result = run_dcf("TEST", ASSUMPTIONS)
    # terminal_value = 1000 * 1.04 / (0.10 - 0.04) = 17333.33; /100 shares = 173.33
    assert result.intrinsic_value_per_share == pytest.approx(173.33, abs=0.01)
    assert result.current_price is None
    assert result.upside_downside_pct is None


@patch("valuation.damodaran_rules.fetch_ticker_snapshot")
def test_forward_and_reverse_dcf_are_self_consistent(mock_snapshot):
    """If the market price exactly equals the forward DCF's intrinsic
    value, the reverse DCF should recover (approximately) the same growth
    rate that produced it - the two functions solve the same equation in
    opposite directions."""
    mock_snapshot.return_value = _fake_snapshot(current_price=None)
    forward = run_dcf("TEST", ASSUMPTIONS)

    mock_snapshot.return_value = _fake_snapshot(current_price=forward.intrinsic_value_per_share)
    reverse = run_reverse_dcf("TEST", ASSUMPTIONS)

    assert reverse.implied_growth_pct == pytest.approx(4.0, abs=0.05)
    assert reverse.is_mathematically_valid


@patch("valuation.damodaran_rules.fetch_ticker_snapshot")
def test_reverse_dcf_flags_implausible_growth(mock_snapshot):
    # A price far above what modest growth would justify implies a very
    # high perpetual growth rate - past the plausibility ceiling.
    mock_snapshot.return_value = _fake_snapshot(current_price=100_000.0)
    result = run_reverse_dcf("TEST", ASSUMPTIONS)
    assert result.is_mathematically_valid  # still < WACC, just implausible
    assert result.plausibility_note is not None


@patch("valuation.damodaran_rules.fetch_ticker_snapshot")
def test_reverse_dcf_raises_without_market_price(mock_snapshot):
    mock_snapshot.return_value = _fake_snapshot(current_price=None)
    with pytest.raises(ValueError):
        run_reverse_dcf("TEST", ASSUMPTIONS)


@patch("valuation.damodaran_rules.fetch_ticker_snapshot")
def test_dcf_guards_against_growth_at_or_above_wacc(mock_snapshot):
    mock_snapshot.return_value = _fake_snapshot(current_price=None)
    bad_assumptions = {**ASSUMPTIONS, "Terminal Growth Rate": 10.0}  # equals WACC
    result = run_dcf("TEST", bad_assumptions)
    # guardrail should have nudged terminal growth below WACC rather than
    # dividing by zero / going negative-infinite
    assert result.terminal_growth_pct < result.wacc_pct
