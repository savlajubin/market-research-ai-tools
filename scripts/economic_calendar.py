#!/usr/bin/env python3
"""
Economic Calendar & Indicators — Real Data

Combines:
  - Alpha Vantage: Real economic indicators (Fed Funds, CPI, GDP, Unemployment, Treasury Yields)
  - Finnhub: Upcoming earnings calendar (free tier)
  - yfinance: VIX, yield spreads, market indices

All data is REAL. No mock/simulated data. Results are cached for 24h to respect API limits.

Usage:
    python3 scripts/economic_calendar.py --indicators
    python3 scripts/economic_calendar.py --earnings --days 7
    python3 scripts/economic_calendar.py --all

API Keys Required (config/api_keys.json):
    - alpha_vantage.api_key (free: 25 calls/day from alphavantage.co)
    - finnhub.api_key (free: 60 calls/min from finnhub.io)
"""

import argparse
import json
import sys
import time
import requests
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional


CACHE_DIR = Path(__file__).parent.parent / "data" / "cache"
CACHE_TTL_HOURS = 12


class EconomicData:
    """Fetches real economic indicators and earnings calendar"""

    SCHEMA_VERSION = "2.0"
    AV_BASE = "https://www.alphavantage.co/query"
    FINNHUB_BASE = "https://finnhub.io/api/v1"

    def __init__(self):
        """Load API keys from config"""
        config = self._load_config()
        self.av_key = config.get("alpha_vantage", {}).get("api_key")
        self.fh_key = config.get("finnhub", {}).get("api_key")

        if not self.av_key or self.av_key == "YOUR_ALPHAVANTAGE_KEY_HERE":
            print(
                "WARNING: Alpha Vantage API key not set. Economic indicators unavailable.\n"
                "  Get free key: https://www.alphavantage.co/support/#api-key",
                file=sys.stderr,
            )
            self.av_key = None

        if not self.fh_key or self.fh_key == "YOUR_FINNHUB_KEY_HERE":
            print(
                "WARNING: Finnhub API key not set. Earnings calendar unavailable.\n"
                "  Get free key: https://finnhub.io/",
                file=sys.stderr,
            )
            self.fh_key = None

        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _load_config(self) -> Dict:
        config_path = Path(__file__).parent.parent / "config" / "api_keys.json"
        if config_path.exists():
            with open(config_path, "r") as f:
                return json.load(f)
        return {}

    # ── Caching ──────────────────────────────────────────────

    def _cache_key(self, name: str) -> Path:
        return CACHE_DIR / f"econ_{name}.json"

    def _read_cache(self, name: str) -> Optional[Dict]:
        path = self._cache_key(name)
        if not path.exists():
            return None
        try:
            with open(path, "r") as f:
                cached = json.load(f)
            cached_at = datetime.fromisoformat(cached["_cached_at"])
            if datetime.now() - cached_at < timedelta(hours=CACHE_TTL_HOURS):
                return cached["data"]
        except Exception:
            pass
        return None

    def _write_cache(self, name: str, data):
        path = self._cache_key(name)
        with open(path, "w") as f:
            json.dump({"_cached_at": datetime.now().isoformat(), "data": data}, f)

    # ── Alpha Vantage Indicators ─────────────────────────────

    def _av_fetch(self, function: str, extra_params: Dict = None) -> Optional[Dict]:
        """Fetch from Alpha Vantage with caching"""
        if not self.av_key:
            return None

        cache_name = f"av_{function}"
        cached = self._read_cache(cache_name)
        if cached is not None:
            return cached

        params = {"function": function, "apikey": self.av_key}
        if extra_params:
            params.update(extra_params)

        try:
            resp = requests.get(self.AV_BASE, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()

            if "Information" in data or "Note" in data:
                print(
                    f"  Alpha Vantage rate limit hit for {function}",
                    file=sys.stderr,
                )
                return None

            self._write_cache(cache_name, data)
            time.sleep(1.5)  # respect 1 req/sec limit
            return data
        except Exception as e:
            print(f"  Alpha Vantage error ({function}): {e}", file=sys.stderr)
            return None

    def _latest_value(self, data: Dict) -> Optional[Dict]:
        """Extract latest value from Alpha Vantage time series"""
        series = data.get("data", [])
        if not series:
            return None
        latest = series[0]
        return {"date": latest.get("date"), "value": latest.get("value")}

    def _trend_from_series(self, data: Dict, periods: int = 6) -> str:
        """Determine trend from last N data points"""
        series = data.get("data", [])[:periods]
        if len(series) < 2:
            return "unknown"
        values = []
        for s in series:
            try:
                values.append(float(s["value"]))
            except (ValueError, TypeError):
                continue
        if len(values) < 2:
            return "unknown"
        # Compare latest to oldest in window
        diff = values[0] - values[-1]
        if abs(diff) < 0.1:
            return "stable"
        return "rising" if diff > 0 else "declining"

    def fetch_indicators(self) -> Dict:
        """Fetch all key economic indicators from Alpha Vantage"""
        print("  Fetching economic indicators...", file=sys.stderr)

        indicators = {}

        # Federal Funds Rate
        ff_data = self._av_fetch("FEDERAL_FUNDS_RATE")
        if ff_data:
            latest = self._latest_value(ff_data)
            indicators["federal_funds_rate"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "%",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(ff_data),
                "source": "Alpha Vantage / FRED",
            }

        # CPI
        cpi_data = self._av_fetch("CPI", {"interval": "monthly"})
        if cpi_data:
            latest = self._latest_value(cpi_data)
            indicators["cpi"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "index",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(cpi_data),
                "source": "Alpha Vantage / BLS",
            }

        # Inflation Rate
        inf_data = self._av_fetch("INFLATION")
        if inf_data:
            latest = self._latest_value(inf_data)
            indicators["inflation_rate"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "%",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(inf_data),
                "source": "Alpha Vantage / World Bank",
            }

        # 10-Year Treasury Yield
        ty_data = self._av_fetch("TREASURY_YIELD", {"interval": "daily", "maturity": "10year"})
        if ty_data:
            latest = self._latest_value(ty_data)
            indicators["treasury_10y"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "%",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(ty_data, periods=10),
                "source": "Alpha Vantage / Treasury",
            }

        # 2-Year Treasury Yield (for yield curve)
        ty2_data = self._av_fetch("TREASURY_YIELD", {"interval": "daily", "maturity": "2year"})
        if ty2_data:
            latest = self._latest_value(ty2_data)
            indicators["treasury_2y"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "%",
                "date": latest["date"] if latest else None,
                "source": "Alpha Vantage / Treasury",
            }

        # Yield curve spread
        if indicators.get("treasury_10y", {}).get("value") and indicators.get("treasury_2y", {}).get("value"):
            spread = indicators["treasury_10y"]["value"] - indicators["treasury_2y"]["value"]
            indicators["yield_curve_spread"] = {
                "value": round(spread, 3),
                "unit": "% (10Y - 2Y)",
                "signal": "normal" if spread > 0 else "inverted (recession signal)",
            }

        # Unemployment
        unemp_data = self._av_fetch("UNEMPLOYMENT")
        if unemp_data:
            latest = self._latest_value(unemp_data)
            indicators["unemployment_rate"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "%",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(unemp_data),
                "source": "Alpha Vantage / BLS",
            }

        # Real GDP
        gdp_data = self._av_fetch("REAL_GDP", {"interval": "quarterly"})
        if gdp_data:
            latest = self._latest_value(gdp_data)
            indicators["real_gdp"] = {
                "value": float(latest["value"]) if latest else None,
                "unit": "billions USD",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(gdp_data, periods=4),
                "source": "Alpha Vantage / BEA",
            }

        return indicators

    # ── Finnhub Earnings Calendar ────────────────────────────

    def fetch_earnings(self, days: int = 7) -> List[Dict]:
        """Fetch upcoming earnings from Finnhub"""
        if not self.fh_key:
            return []

        cache_name = f"earnings_{days}d"
        cached = self._read_cache(cache_name)
        if cached is not None:
            return cached

        now = datetime.now()
        from_date = now.strftime("%Y-%m-%d")
        to_date = (now + timedelta(days=days)).strftime("%Y-%m-%d")

        try:
            resp = requests.get(
                f"{self.FINNHUB_BASE}/calendar/earnings",
                params={"from": from_date, "to": to_date, "token": self.fh_key},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
            earnings = data.get("earningsCalendar", [])

            # Normalize
            result = []
            for e in earnings[:50]:  # limit to top 50
                result.append({
                    "symbol": e.get("symbol", ""),
                    "date": e.get("date", ""),
                    "hour": e.get("hour", ""),
                    "quarter": e.get("quarter"),
                    "year": e.get("year"),
                    "eps_estimate": e.get("epsEstimate"),
                    "eps_actual": e.get("epsActual"),
                    "revenue_estimate": e.get("revenueEstimate"),
                    "revenue_actual": e.get("revenueActual"),
                })

            self._write_cache(cache_name, result)
            return result

        except Exception as e:
            print(f"  Finnhub earnings error: {e}", file=sys.stderr)
            return []

    # ── VIX from yfinance ────────────────────────────────────

    def fetch_vix(self) -> Optional[Dict]:
        """Fetch current VIX from yfinance"""
        cache_name = "vix"
        cached = self._read_cache(cache_name)
        if cached is not None:
            return cached

        try:
            import yfinance as yf
            vix = yf.Ticker("^VIX")
            hist = vix.history(period="5d")
            if hist.empty:
                return None
            current = float(hist["Close"].iloc[-1])
            prev = float(hist["Close"].iloc[-2]) if len(hist) > 1 else current
            result = {
                "value": round(current, 2),
                "previous": round(prev, 2),
                "change": round(current - prev, 2),
                "level": (
                    "low" if current < 15
                    else "normal" if current < 20
                    else "elevated" if current < 30
                    else "high" if current < 40
                    else "extreme"
                ),
            }
            self._write_cache(cache_name, result)
            return result
        except Exception as e:
            print(f"  VIX fetch error: {e}", file=sys.stderr)
            return None

    # ── Combined Output ──────────────────────────────────────

    def fetch_all(self, earnings_days: int = 7) -> Dict:
        """Fetch all economic data"""
        now = datetime.now()

        indicators = self.fetch_indicators()
        earnings = self.fetch_earnings(earnings_days)
        vix = self.fetch_vix()

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": now.isoformat(),
            "data_source": "Alpha Vantage + Finnhub + yfinance (all real)",
            "indicators": indicators,
            "vix": vix,
            "earnings_calendar": {
                "days_ahead": earnings_days,
                "count": len(earnings),
                "events": earnings,
            },
        }


def main():
    parser = argparse.ArgumentParser(
        description="Economic indicators & earnings calendar — real data"
    )
    parser.add_argument("--indicators", action="store_true", help="Fetch economic indicators only")
    parser.add_argument("--earnings", action="store_true", help="Fetch earnings calendar only")
    parser.add_argument("--vix", action="store_true", help="Fetch VIX only")
    parser.add_argument("--all", action="store_true", help="Fetch everything")
    parser.add_argument("--days", type=int, default=7, help="Days ahead for earnings")

    args = parser.parse_args()
    if not any([args.indicators, args.earnings, args.vix, args.all]):
        args.all = True

    econ = EconomicData()

    try:
        if args.all:
            result = econ.fetch_all(args.days)
        elif args.indicators:
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "indicators": econ.fetch_indicators(),
            }
        elif args.earnings:
            earnings = econ.fetch_earnings(args.days)
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "earnings_calendar": {"days_ahead": args.days, "count": len(earnings), "events": earnings},
            }
        elif args.vix:
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "vix": econ.fetch_vix(),
            }

        print(json.dumps(result, indent=2))
        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    sys.exit(main())
