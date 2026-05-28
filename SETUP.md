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
| **Alpha Vantage** | 25 calls/day | [alphavantage.co/support/#api-key](https://www.alphavantage.co/support/#api-key) | `economic_calendar.py`, `macro_analysis.py` — US Fed Funds, CPI, GDP, Treasury Yields, Unemployment |
| **FRED** | ~120/min, no daily cap | [fred.stlouisfed.org/docs/api/api_key.html](https://fred.stlouisfed.org/docs/api/api_key.html) | `economic_calendar.py`, `macro_analysis.py` — Australia GDP/unemployment/AUD-USD fallback, India macro (CPI, repo rate, real GDP, USD/INR) |
| **Finnhub** | 60 calls/min | [finnhub.io](https://finnhub.io/) | `economic_calendar.py`, `news_fetcher.py` — Earnings calendar (US-only), market news, company news, **economic calendar (US/AU/IN — upcoming RBA/RBI/Fed decisions, CPI prints, GDP releases)** |
| **NewsAPI** | 100 calls/day | [newsapi.org](https://newsapi.org/) | `news_fetcher.py` — Financial news search with regional domain bias (Indian press for `.NS` / `.BO` symbols, Australian press for `.AX` symbols) |

### Keyless Australian sources (no signup needed)

The toolkit also pulls Australia macro directly from official sources — these need **no key, no signup**:

| Source | Endpoint | Provides |
|--------|----------|----------|
| **RBA** | `rba.gov.au/statistics/tables/csv/` | Cash rate target (F1.1), govt bond yields 2Y/3Y/5Y/10Y daily (F2), CPI all variants including trimmed mean (G1) |
| **ABS** | `api.data.abs.gov.au/data/` | Monthly CPI Indicator (freshest AU inflation read, ~1-month lag) |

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
| Portfolio manager, research vault | Full — local files |
| US economic indicators (Fed, CPI, GDP) | Unavailable — needs Alpha Vantage |
| AU economic indicators (RBA, CPI, GDP) | Unavailable — needs FRED |
| India economic indicators (CPI, repo, GDP) | Unavailable — needs FRED |
| Earnings calendar | Unavailable — needs Finnhub (US-only on free tier) |
| News + sentiment | Unavailable — needs NewsAPI or Finnhub |
| VIX (US `^VIX`, AU `^AXVI`, India `^INDIAVIX`) | Available — yfinance |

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
# Market data — supports US, ASX (.AX), NSE (.NS), BSE (.BO)
python3 scripts/market_data.py --symbol VGS.AX
python3 scripts/market_data.py --symbol RELIANCE.NS

# Technical analysis
python3 scripts/technical_analysis.py --symbol AAPL --timeframe daily

# Fundamental + moat
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment

# Risk for single security
python3 scripts/risk_assessment.py --symbol AAPL --position-size

# News (various modes)
python3 scripts/news_fetcher.py --symbol AAPL --days 7
python3 scripts/news_fetcher.py --symbol RELIANCE.NS --days 7   # India press domains
python3 scripts/news_fetcher.py --market-news
python3 scripts/news_fetcher.py --sector technology

# Economic data — region-aware
python3 scripts/economic_calendar.py --indicators              # US (Alpha Vantage, default)
python3 scripts/economic_calendar.py --indicators --region AU  # Australia (RBA + ABS + FRED)
python3 scripts/economic_calendar.py --indicators --region IN  # India (FRED)
python3 scripts/economic_calendar.py --earnings                # Upcoming earnings (US-only)
python3 scripts/economic_calendar.py --calendar --region AU --impact medium  # AU upcoming events (RBA decisions, CPI, GDP)
python3 scripts/economic_calendar.py --calendar --region IN --impact high    # India high-impact events
python3 scripts/economic_calendar.py --vix                     # US VIX (^VIX)
python3 scripts/economic_calendar.py --vix --region AU         # ASX VIX (^AXVI)
python3 scripts/economic_calendar.py --vix --region IN         # India VIX (^INDIAVIX)
python3 scripts/economic_calendar.py --all --region AU         # Everything for AU

# Macro analysis (region-aware)
python3 scripts/macro_analysis.py --analyze --region US
python3 scripts/macro_analysis.py --analyze --region ASX     # Australia: RBA / ABS via FRED + ASX sector ETFs + ^AXVI
python3 scripts/macro_analysis.py --analyze --region NSE     # India sector ETFs

# FX rate spot-check (current rate only, no history)
python3 scripts/market_data.py --fx AUD/USD
python3 scripts/market_data.py --fx AUD/INR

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
| Fed Funds Rate (US) | Alpha Vantage / FRED | Real, cached 12h |
| US CPI, Inflation | Alpha Vantage / BLS | Real, cached 12h |
| US Treasury Yields | Alpha Vantage / Treasury | Real, cached 12h |
| US GDP, Unemployment | Alpha Vantage / BEA+BLS | Real, cached 12h |
| AU RBA cash rate | RBA F1.1 / FRED OECD fallback | Real monthly, cached 12h |
| AU govt bond yields (2Y/3Y/5Y/10Y) | RBA F2 | Real daily, cached 12h |
| AU yield curve (10Y - 2Y) | RBA F2 (derived) | Real daily, cached 12h |
| AU CPI YoY% (monthly indicator) | ABS Data API (CPI dataflow) | Real monthly (~1mo lag), cached 12h |
| AU CPI quarterly headline + trimmed mean | RBA G1 | Real quarterly, cached 12h |
| AU real GDP YoY% | FRED / OECD / ABS | Real quarterly, cached 12h |
| AU Unemployment | FRED / OECD / ABS | Real monthly, cached 12h |
| AUD/USD | FRED / Federal Reserve H.10 | Real daily, cached 12h |
| India CPI + YoY inflation | FRED / OECD | Real, cached 12h |
| India repo / discount rate | FRED / IMF | Real, cached 12h (lagged ~2y, see notes) |
| India real GDP (% YoY) | FRED / OECD | Real, cached 12h |
| USD/INR | FRED / Federal Reserve H.10 | Real daily, cached 12h |
| VIX (^VIX, ^AXVI, ^INDIAVIX) | yfinance | Real, cached 12h |
| Sector performance | yfinance (sector ETFs, region-aware) | Real |
| Earnings calendar | Finnhub | Real, cached 12h, US-only on free tier |
| Economic calendar (RBA/RBI/Fed events, CPI/GDP releases) | Finnhub `/calendar/economic` | Real, cached 12h, AU/IN/US all covered |
| Market news | Finnhub | Real |
| Company news | Finnhub (US) + NewsAPI (regional) | Real |
| News search | NewsAPI with regional domain bias | Real |
| News sentiment | Keyword-based scoring | Derived |
| Portfolio state | data/portfolio_state.json | Manual updates |

**No simulated or mock data anywhere in the toolkit.**
