"""Fundamental and risk calculations that had wrong-number bugs."""
import numpy as np
import pandas as pd

from fundamental_analysis import FundamentalAnalyzer
from risk_assessment import RiskAssessor


def test_dividend_yield_is_percent_from_rate_and_price():
    # yfinance now reports dividendYield=2.86 (already %); the old code
    # multiplied by 100 and printed 286.
    info = {"dividendRate": 6.84, "currentPrice": 233.94, "dividendYield": 2.86}
    assert FundamentalAnalyzer._dividend_yield_pct(info) == 2.92


def test_dividend_yield_falls_back_to_trailing_fraction():
    assert FundamentalAnalyzer._dividend_yield_pct({"trailingAnnualDividendYield": 0.0276}) == 2.76


def test_epoch_dates_become_iso():
    assert FundamentalAnalyzer._epoch_to_date(1791849600) == "2026-10-13"


def test_earnings_timing_labels():
    ts = pd.Timestamp("2026-12-17 08:00", tz="America/New_York")
    assert FundamentalAnalyzer._earnings_timing(ts) == "before US market open"
    assert FundamentalAnalyzer._earnings_timing(ts.replace(hour=16, minute=5)) == "after US market close"


def test_weekly_returns_fix_cross_exchange_correlation():
    # Two assets driven by the same weekly shock, but the "ASX" series
    # reacts one trading day earlier than the "US" one (time-zone offset).
    rng = np.random.default_rng(0)
    days = pd.bdate_range("2024-01-01", periods=520)
    shock = rng.normal(0, 0.01, len(days))
    us = pd.Series(100 * np.exp(np.cumsum(shock)), index=days)
    asx = pd.Series(100 * np.exp(np.cumsum(np.roll(shock, -1))), index=days)
    daily_corr = us.pct_change().corr(asx.pct_change())
    weekly = RiskAssessor.weekly_returns({"US": us, "ASX": asx})
    weekly_corr = weekly["US"].corr(weekly["ASX"])
    assert abs(daily_corr) < 0.2          # the artefact the brief used to show
    assert weekly_corr > 0.7              # the relationship that is really there
