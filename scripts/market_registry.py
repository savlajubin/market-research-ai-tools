#!/usr/bin/env python3
"""
Market Registry

Single source of truth for market metadata across the toolkit. Maps symbol
suffix → market → benchmark, currency, default broker, news handling, etc.

Adding a new market: extend MARKETS below. No other scripts should hardcode
market-specific knowledge — they consume this registry instead.

Usage:
    from market_registry import resolve, get_market, list_markets

    market = resolve("ATGL.NS")          # → MARKETS["NSE"]
    benchmark = market["benchmark"]      # → "^NSEI"
    broker = market["default_broker"]    # → "zerodha"
"""

from typing import Dict, List, Optional


# Each market entry describes one exchange / regional market.
#
# Fields:
#   suffix          - yfinance suffix used to resolve symbols. Empty string
#                     means "no suffix" (US-listed). Order matters: more
#                     specific suffixes are matched first via _SUFFIX_ORDER.
#   country         - ISO-style country tag for human-facing output
#   benchmark       - yfinance ticker for the broad-market index used as
#                     the beta reference and "what's the market doing"
#   vix             - yfinance ticker for the implied-volatility gauge
#   currency        - ISO 4217 currency code positions are quoted in
#   default_broker  - logical broker key used in portfolio_state.json's
#                     `accounts` dict (e.g. "betashares", "zerodha"). The
#                     toolkit uses this for symbol → broker routing in
#                     recommend.py and for picking the default account
#                     when a position is updated.
#   news_strip      - True if the suffix should be stripped before sending
#                     the symbol to news APIs (Finnhub uses bare US tickers,
#                     NewsAPI text-search likes the company name without
#                     suffix as well)
#   sector_etfs     - dict of sector → yfinance ETF ticker, used by
#                     macro_analysis.py to gauge sector performance.
#                     Empty dict means "fall back to US sector mapping".
MARKETS: Dict[str, Dict] = {
    "ASX": {
        "suffix": ".AX",
        "country": "AU",
        "benchmark": "^AXJO",
        "vix": "^AXVI",
        "currency": "AUD",
        "default_broker": "betashares",
        "news_strip": True,
        "sector_etfs": {
            # ASX sector ETFs — primarily VanEck MV-Sector family which
            # tracks ASX-listed sector indices. Used by macro_analysis.py
            # when run with --region ASX to gauge local sector strength.
            "financials":            "MVB.AX",   # VanEck Australian Banks
            "resources":             "MVR.AX",   # VanEck Australian Resources
            "energy":                "MVE.AX",   # VanEck Australian Energy
            "property":              "MVA.AX",   # VanEck Australian Property
            "small_caps":            "MVS.AX",   # VanEck Small Companies Masters
            "healthcare":            "DRUG.AX",  # BetaShares Global Healthcare (no AU-only ASX healthcare ETF available)
            "technology":            "ATEC.AX",  # BetaShares S&P/ASX Australian Technology
            "infrastructure":        "MICH.AX",  # Magellan Infrastructure (close ASX proxy)
        },
    },
    "NSE": {
        "suffix": ".NS",
        "country": "IN",
        "benchmark": "^NSEI",       # Nifty 50
        "vix": "^INDIAVIX",
        "currency": "INR",
        "default_broker": "zerodha",
        "news_strip": True,
        "sector_etfs": {
            # Major Nippon India ETFs trading on NSE — free via yfinance
            "nifty50": "NIFTYBEES.NS",
            "banking": "BANKBEES.NS",
            "it": "ITBEES.NS",
            "pharma": "PHARMABEES.NS",
            "gold": "GOLDBEES.NS",
        },
    },
    "BSE": {
        "suffix": ".BO",
        "country": "IN",
        "benchmark": "^BSESN",      # Sensex
        "vix": "^INDIAVIX",
        "currency": "INR",
        "default_broker": "zerodha",
        "news_strip": True,
        "sector_etfs": {},          # share NSE sector ETFs in practice
    },
    "US": {
        # US must come last when iterating because its suffix is "" (empty)
        # — anything not matched by a non-empty suffix falls through here.
        "suffix": "",
        "country": "US",
        "benchmark": "^GSPC",       # S&P 500
        "vix": "^VIX",
        "currency": "USD",
        "default_broker": "interactive_brokers",
        "news_strip": False,
        "sector_etfs": {
            "technology": "XLK",
            "financials": "XLF",
            "utilities": "XLU",
            "energy": "XLE",
            "healthcare": "XLV",
            "consumer_discretionary": "XLY",
            "consumer_staples": "XLP",
            "industrials": "XLI",
            "materials": "XLB",
            "real_estate": "XLRE",
            "communication": "XLC",
        },
    },
}


# Suffix-match order: longest, most specific suffix first. The empty
# US suffix is the catch-all and must be matched last.
_SUFFIX_ORDER: List[str] = sorted(
    [m["suffix"] for m in MARKETS.values()],
    key=lambda s: (-len(s), s),
)


def resolve(symbol: str) -> Dict:
    """
    Resolve a yfinance symbol to its market entry.

    Args:
        symbol: Security symbol such as "AAPL", "VAS.AX", "ATGL.NS",
                "RELIANCE.BO".

    Returns:
        Market dict from MARKETS. Falls back to US for any unrecognized
        suffix, matching the historical behaviour of the toolkit.
    """
    if not symbol:
        return MARKETS["US"]

    sym = symbol.strip().upper()
    for suffix in _SUFFIX_ORDER:
        if suffix and sym.endswith(suffix):
            for market in MARKETS.values():
                if market["suffix"] == suffix:
                    return market
    return MARKETS["US"]


def get_market(market_key: str) -> Optional[Dict]:
    """Get a market by its key (e.g. 'NSE', 'ASX', 'US', 'BSE')."""
    return MARKETS.get(market_key.upper())


def list_markets() -> List[str]:
    """Return all registered market keys."""
    return list(MARKETS.keys())


def strip_suffix(symbol: str) -> str:
    """
    Strip the yfinance suffix from a symbol so it can be passed to APIs
    that expect bare tickers (Finnhub, news search, etc.).
    """
    market = resolve(symbol)
    suffix = market["suffix"]
    if suffix and symbol.upper().endswith(suffix):
        return symbol[: -len(suffix)]
    return symbol


def market_for_broker(broker: str) -> Optional[Dict]:
    """Reverse lookup: given a broker key, return the market it serves."""
    for market in MARKETS.values():
        if market["default_broker"] == broker:
            return market
    return None


if __name__ == "__main__":
    # Quick CLI for debugging: `python3 market_registry.py SYMBOL`
    import json
    import sys

    if len(sys.argv) > 1:
        for sym in sys.argv[1:]:
            print(f"{sym} →")
            print(json.dumps(resolve(sym), indent=2))
    else:
        print(json.dumps(MARKETS, indent=2))
