# Setup Guide

## 1. Python Environment

```bash
# Requires Python 3.8+
python3 --version

# Install dependencies
pip3 install -r requirements.txt

# Or use virtual environment
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 2. API Keys (Required)

The toolkit uses **3 free APIs** — all require registration but are completely free.

### Get Your Keys

| API | Free Tier | Sign Up | Used By |
|-----|-----------|---------|---------|
| **Alpha Vantage** | 25 calls/day | [alphavantage.co/support/#api-key](https://www.alphavantage.co/support/#api-key) | `economic_calendar.py`, `macro_analysis.py` — Fed Funds, CPI, GDP, Treasury Yields, Unemployment |
| **Finnhub** | 60 calls/min | [finnhub.io](https://finnhub.io/) | `economic_calendar.py`, `news_fetcher.py` — Earnings calendar, market news, company news |
| **NewsAPI** | 100 calls/day | [newsapi.org](https://newsapi.org/) | `news_fetcher.py` — Financial news search with keyword filtering |

### Configure

```bash
# Copy template
cp config/api_keys.json.example config/api_keys.json

# Edit with your keys
```

Your `config/api_keys.json` should look like:
```json
{
  "newsapi": {
    "api_key": "your_actual_key_here",
    "url": "https://newsapi.org/v2/everything",
    "note": "Get free API key from https://newsapi.org/"
  },
  "alpha_vantage": {
    "api_key": "your_actual_key_here",
    "url": "https://www.alphavantage.co/query",
    "note": "Get free API key from https://www.alphavantage.co/support/#api-key"
  },
  "finnhub": {
    "api_key": "your_actual_key_here",
    "url": "https://finnhub.io/api/v1",
    "note": "Get free API key from https://finnhub.io/"
  }
}
```

**Important**: `api_keys.json` is gitignored — your keys will NOT be committed.

### What Works Without Keys

| Component | Without API Keys |
|-----------|-----------------|
| Market data, technicals, risk | Full — uses yfinance (no key needed) |
| Fundamental analysis, moat scoring | Full — uses yfinance |
| Fee calculator, broker selector | Full — config-driven |
| Portfolio manager, research vault | Full — local files |
| Economic indicators (Fed, CPI, GDP) | Unavailable — needs Alpha Vantage |
| Earnings calendar | Unavailable — needs Finnhub |
| News + sentiment | Unavailable — needs NewsAPI or Finnhub |
| Macro analysis (VIX only) | Partial — VIX works via yfinance |

## 3. Verify Setup

```bash
# Test market data (no API key needed)
python3 scripts/market_data.py --symbol AAPL

# Test economic indicators (needs Alpha Vantage key)
python3 scripts/economic_calendar.py --indicators

# Test news (needs NewsAPI or Finnhub key)
python3 scripts/news_fetcher.py --market-news

# Test full macro analysis (needs all keys)
python3 scripts/macro_analysis.py --analyze

# Test full recommendation (combines everything)
python3 scripts/recommend.py --symbol AAPL --action analyze
```

## 4. API Rate Limits & Caching

The toolkit caches API responses to minimize calls:

| API | Free Limit | Cache TTL | Typical Daily Usage |
|-----|-----------|-----------|---------------------|
| Alpha Vantage | 25 calls/day | 12 hours | 7 calls (one per indicator) |
| Finnhub | 60 calls/min | 12 hours | 2-5 calls |
| NewsAPI | 100 calls/day | No cache (fresh each time) | 5-15 calls |
| yfinance | Unlimited | 5 min | 20-50 calls |

Cache files are stored in `data/cache/`. Delete them to force fresh data:
```bash
rm data/cache/econ_*.json  # Clear economic indicator cache
```

## 5. Script Quick Reference

### Core Analysis Chain (as used in AGENT_GUIDE.md)
```bash
# Step 1: Macro environment (real indicators + VIX + sector performance)
python3 scripts/macro_analysis.py --analyze

# Step 2: News sentiment
python3 scripts/news_fetcher.py --keywords "market,economy,fed" --days 3

# Step 3: Economic indicators + earnings calendar
python3 scripts/economic_calendar.py --all

# Step 4: Analyze a specific stock
python3 scripts/recommend.py --symbol AAPL --action analyze

# Step 5: Compare multiple options
python3 scripts/recommend.py --symbols "VGS.AX,IVV.AX,GOLD.AX" --action compare

# Step 6: Portfolio risk & correlations
python3 scripts/risk_assessment.py --portfolio
python3 scripts/risk_assessment.py --correlations "VGS.AX,GOLD.AX,NDQ.AX"
```

### Individual Scripts
```bash
# Market data
python3 scripts/market_data.py --symbol VGS.AX

# Technical analysis
python3 scripts/technical_analysis.py --symbol AAPL --timeframe daily

# Fundamental + moat
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment

# Risk for single security
python3 scripts/risk_assessment.py --symbol AAPL --position-size

# Fee comparison
python3 scripts/broker_selector.py --symbol VGS.AX --quantity 20 --action buy --compare

# Detailed fee breakdown
python3 scripts/fee_calculator.py --broker betashares --symbol VGS.AX --quantity 20 --price 141.42

# News (various modes)
python3 scripts/news_fetcher.py --symbol AAPL --days 7
python3 scripts/news_fetcher.py --market-news
python3 scripts/news_fetcher.py --sector technology

# Economic data (various modes)
python3 scripts/economic_calendar.py --indicators    # Fed rate, CPI, GDP, yields
python3 scripts/economic_calendar.py --earnings      # Upcoming earnings
python3 scripts/economic_calendar.py --vix           # Current VIX
python3 scripts/economic_calendar.py --all           # Everything

# Portfolio management
python3 scripts/portfolio_manager.py --action read
python3 scripts/research_manager.py --search --tags "AAPL"
```

## 6. Data Sources Summary

| Data | Source | Type |
|------|--------|------|
| Stock/ETF prices | yfinance (Yahoo Finance) | Real-time + cached |
| Technical indicators | yfinance + local calculation | Real |
| Fundamentals, moat | yfinance | Real |
| Dividends, analyst recs | yfinance | Real |
| Fed Funds Rate | Alpha Vantage / FRED | Real, cached 12h |
| CPI, Inflation | Alpha Vantage / BLS | Real, cached 12h |
| Treasury Yields | Alpha Vantage / Treasury | Real, cached 12h |
| GDP, Unemployment | Alpha Vantage / BEA+BLS | Real, cached 12h |
| VIX | yfinance | Real, cached 12h |
| Sector performance | yfinance (sector ETFs) | Real |
| Earnings calendar | Finnhub | Real, cached 12h |
| Market news | Finnhub | Real |
| Company news | Finnhub | Real |
| News search | NewsAPI | Real |
| News sentiment | Keyword-based scoring | Derived |
| Brokerage fees | config/fee_schedules.json | Manual config |
| Portfolio state | data/portfolio_state.json | Manual updates |

**No simulated or mock data anywhere in the toolkit.**
