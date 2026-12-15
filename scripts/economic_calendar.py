#!/usr/bin/env python3
"""
Economic Calendar & Indicators — Real Data

Combines:
  - Alpha Vantage: US economic indicators (Fed Funds, CPI, GDP, Unemployment, Treasury Yields)
  - FRED: India macro indicators (CPI, repo rate, real GDP, USD/INR) sourced
    from World Bank/IMF/OECD via the St Louis Fed
  - RBA + ABS (no key): Australian rates, bonds, CPI, unemployment, GDP
  - Finnhub: earnings calendar (per held symbol, or the whole window)
  - ForexFactory weekly feed + RBA/FOMC schedules: forward economic calendar
    (see calendar_sources.py; Finnhub's economic calendar is not on the free tier)
  - yfinance: VIX (^VIX for US, ^AXVI for AU, ^INDIAVIX for India)

All data is REAL. No mock/simulated data. Results are cached for 12h to respect API limits.

Usage:
    python3 scripts/economic_calendar.py --indicators                # US (default)
    python3 scripts/economic_calendar.py --indicators --region IN    # India
    python3 scripts/economic_calendar.py --earnings --days 7
    python3 scripts/economic_calendar.py --earnings --symbols ACN,NVDA --days 30
    python3 scripts/economic_calendar.py --calendar --region AU --impact medium --days 7
    python3 scripts/economic_calendar.py --all
    python3 scripts/economic_calendar.py --all --region IN

API Keys Required (config/api_keys.json):
    - alpha_vantage.api_key (free: 25 calls/day from alphavantage.co) — for US
    - fred.api_key          (free: from fred.stlouisfed.org)            — for IN, AUD/USD
    - finnhub.api_key       (free: 60 calls/min from finnhub.io)        — earnings
"""

import argparse
import json
import re
import sys
import time
import requests
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional


CACHE_DIR = Path(__file__).parent.parent / "data" / "cache"
CACHE_TTL_HOURS = 12
PORTFOLIO_FILE = Path(__file__).parent.parent / "data" / "portfolio_state.json"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from redact import redact  # noqa: E402,F401  (re-exported for callers)


def _num(value) -> Optional[float]:
    """float(value), or None for missing-data sentinels like "." / ""."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class EconomicData:
    """Fetches real economic indicators and earnings calendar."""

    SCHEMA_VERSION = "2.1"
    AV_BASE = "https://www.alphavantage.co/query"
    FINNHUB_BASE = "https://finnhub.io/api/v1"
    FRED_BASE = "https://api.stlouisfed.org/fred"

    # FRED series IDs for India macro. Picked for cadence + free-tier
    # availability. Add more if you need (full list at fred.stlouisfed.org).
    FRED_INDIA_SERIES = {
        "cpi":           "INDCPIALLMINMEI",  # Consumer Price Index, India, monthly
        "repo_rate":     "INTDSRINM193N",    # India discount/repo rate, monthly
        "real_gdp_yoy":  "INDGDPRQPSMEI",    # India real GDP, quarterly, % YoY
        "usd_inr":       "DEXINUS",          # USD/INR exchange rate, daily
        # India unemployment isn't on FRED's free tier at a useful
        # cadence (only annual ILO snapshots). Skip it rather than fake it.
    }

    # FRED series IDs for Australia macro. All current as of mid-2026.
    FRED_AU_SERIES = {
        "cash_rate":     "IRSTCI01AUM156N",  # Interbank call rate (tracks RBA cash rate target), monthly
        "cpi_yoy":       "CPALTT01AUQ659N",  # AU CPI YoY%, quarterly (OECD)
        "real_gdp_yoy":  "AUSGDPRQPSMEI",    # AU real GDP YoY%, quarterly (OECD)
        "unemployment":  "LRUNTTTTAUM156S",  # AU unemployment rate, monthly (OECD)
        "aud_usd":       "DEXUSAL",          # USD per 1 AUD, daily (Federal Reserve H.10)
        "gov_10y":       "IRLTLT01AUM156N",  # AU 10-year govt bond yield, monthly
    }

    def __init__(self):
        """Load API keys from config"""
        config = self._load_config()
        self.av_key = config.get("alpha_vantage", {}).get("api_key")
        self.fh_key = config.get("finnhub", {}).get("api_key")
        self.fred_key = config.get("fred", {}).get("api_key")

        if not self.av_key or self.av_key.startswith("YOUR_"):
            print(
                "WARNING: Alpha Vantage API key not set. US economic indicators unavailable.\n"
                "  Get free key: https://www.alphavantage.co/support/#api-key",
                file=sys.stderr,
            )
            self.av_key = None

        if not self.fh_key or self.fh_key.startswith("YOUR_"):
            print(
                "WARNING: Finnhub API key not set. Earnings calendar unavailable.\n"
                "  Get free key: https://finnhub.io/",
                file=sys.stderr,
            )
            self.fh_key = None

        if not self.fred_key or self.fred_key.startswith("YOUR_"):
            # Don't print a warning here — FRED is only needed for India
            # queries. We'll surface a warning in fetch_indicators_in() if
            # the user actually asks for India macro without a key.
            self.fred_key = None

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

        # Key on the params too: TREASURY_YIELD is called for both 10year
        # and 2year, and a function-only key made the 2Y read return the
        # cached 10Y series (a fake 0.0 spread / "inversion").
        suffix = "_".join(f"{k}-{v}" for k, v in sorted((extra_params or {}).items()))
        cache_name = f"av_{function}" + (f"_{suffix}" if suffix else "")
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
            if "Error Message" in data or not data.get("data"):
                # Don't cache an error body as if it were data
                print(f"  Alpha Vantage returned no data for {function}", file=sys.stderr)
                return None

            self._write_cache(cache_name, data)
            time.sleep(1.5)  # respect 1 req/sec limit
            return data
        except Exception as e:
            print(f"  Alpha Vantage error ({function}): {redact(e)}", file=sys.stderr)
            return None

    def _latest_value(self, data: Dict) -> Optional[Dict]:
        """Extract latest value from Alpha Vantage time series"""
        for row in data.get("data", []):
            # Skip "." rows (US bond-market holidays) and other blanks
            if _num(row.get("value")) is not None:
                return {"date": row.get("date"), "value": row.get("value")}
        return None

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

    # ── FRED (India macro) ────────────────────────────────────

    def _fred_fetch(self, series_id: str, periods: int = 12) -> Optional[List[Dict]]:
        """Fetch the latest N observations of a FRED series.

        Returns observations newest-first, matching the AV "data" array
        convention so the existing `_latest_value` and `_trend_from_series`
        helpers can operate on the result without changes.
        """
        if not self.fred_key:
            return None

        cache_name = f"fred_{series_id}_{periods}"
        cached = self._read_cache(cache_name)
        if cached is not None:
            return cached

        try:
            resp = requests.get(
                f"{self.FRED_BASE}/series/observations",
                params={
                    "series_id": series_id,
                    "api_key": self.fred_key,
                    "file_type": "json",
                    "sort_order": "desc",
                    "limit": periods,
                },
                timeout=15,
            )
            resp.raise_for_status()
            payload = resp.json()
            observations = payload.get("observations", [])

            # Skip "." values that FRED uses as missing-data sentinels
            cleaned = [
                {"date": o.get("date"), "value": o.get("value")}
                for o in observations
                if o.get("value") not in (None, "", ".")
            ]

            self._write_cache(cache_name, cleaned)
            return cleaned
        except Exception as e:
            print(f"  FRED error ({series_id}): {redact(e)}", file=sys.stderr)
            return None

    def _fred_latest(self, series_id: str, periods: int = 12) -> Optional[Dict]:
        """Convenience wrapper: latest single observation as {date, value}."""
        obs = self._fred_fetch(series_id, periods)
        if not obs:
            return None
        return obs[0]

    @staticmethod
    def _fred_trend(observations: Optional[List[Dict]], window: int = 6) -> str:
        """Trend over last N observations. Mirrors `_trend_from_series`."""
        if not observations or len(observations) < 2:
            return "unknown"
        values = []
        for o in observations[:window]:
            try:
                values.append(float(o["value"]))
            except (TypeError, ValueError):
                continue
        if len(values) < 2:
            return "unknown"
        diff = values[0] - values[-1]
        if abs(diff) < 0.1:
            return "stable"
        return "rising" if diff > 0 else "declining"

    # ── Region dispatcher ────────────────────────────────────

    @staticmethod
    def _normalize_region(region: str) -> str:
        """Map registry market keys (US/ASX/NSE/BSE) and country codes
        (US/AU/IN) onto the macro-region keys we serve: US, AU, or IN.
        Each maps to a distinct data pipeline:
          US → Alpha Vantage (Fed/BLS/BEA/Treasury)
          AU → FRED (RBA/ABS via OECD relay)
          IN → FRED (RBI/MoSPI via OECD/IMF relay)
        """
        r = (region or "US").upper()
        if r in ("IN", "NSE", "BSE", "INDIA"):
            return "IN"
        if r in ("AU", "ASX", "AUS", "AUSTRALIA"):
            return "AU"
        return "US"

    def fetch_indicators(self, region: str = "US") -> Dict:
        """Fetch macro indicators for the given region (US, AU, or IN)."""
        region = self._normalize_region(region)
        if region == "IN":
            return self._fetch_indicators_in()
        if region == "AU":
            return self._fetch_indicators_au()
        return self._fetch_indicators_us()

    # ── India indicators (FRED) ──────────────────────────────

    def _fetch_indicators_in(self) -> Dict:
        """Fetch India macro indicators from FRED.

        Note on lag: FRED relays World Bank/IMF/OECD data so India CPI
        typically lags 1–2 months, real GDP lags 1 quarter. This is fine
        for macro context but not for tactical positioning — use Indian
        broker / RBI sites for live numbers.
        """
        print("  Fetching India macro indicators (FRED)...", file=sys.stderr)

        if not self.fred_key:
            print(
                "WARNING: FRED API key not set. India macro indicators unavailable.\n"
                "  Get free key: https://fred.stlouisfed.org/docs/api/api_key.html",
                file=sys.stderr,
            )
            return {}

        ind: Dict[str, Dict] = {}

        # Repo / discount rate
        repo = self._fred_fetch(self.FRED_INDIA_SERIES["repo_rate"])
        if repo:
            ind["repo_rate"] = {
                "value": float(repo[0]["value"]) if repo else None,
                "unit": "%",
                "date": repo[0]["date"] if repo else None,
                "trend": self._fred_trend(repo),
                "source": "FRED / IMF (India discount rate)",
            }

        # CPI (level + YoY%)
        cpi = self._fred_fetch(self.FRED_INDIA_SERIES["cpi"], periods=24)
        if cpi:
            latest_val = float(cpi[0]["value"])
            ind["cpi"] = {
                "value": latest_val,
                "unit": "index",
                "date": cpi[0]["date"],
                "trend": self._fred_trend(cpi),
                "source": "FRED / OECD (India CPI All Items)",
            }
            # Year-over-year inflation = (latest - 12mo ago) / 12mo ago * 100
            if len(cpi) >= 13:
                try:
                    yoy = (latest_val - float(cpi[12]["value"])) / float(cpi[12]["value"]) * 100
                    ind["inflation_rate"] = {
                        "value": round(yoy, 2),
                        "unit": "% YoY",
                        "date": cpi[0]["date"],
                        "trend": self._fred_trend(cpi),
                        "source": "FRED / OECD (derived from India CPI)",
                    }
                except (ValueError, ZeroDivisionError):
                    pass

        # Real GDP YoY growth (quarterly, %)
        gdp = self._fred_fetch(self.FRED_INDIA_SERIES["real_gdp_yoy"], periods=8)
        if gdp:
            ind["real_gdp"] = {
                "value": float(gdp[0]["value"]),
                "unit": "% YoY",
                "date": gdp[0]["date"],
                "trend": self._fred_trend(gdp, window=4),
                "source": "FRED / OECD (India real GDP, quarterly YoY%)",
            }

        # USD/INR exchange rate (daily)
        fx = self._fred_fetch(self.FRED_INDIA_SERIES["usd_inr"], periods=30)
        if fx:
            ind["usd_inr"] = {
                "value": float(fx[0]["value"]),
                "unit": "INR per USD",
                "date": fx[0]["date"],
                "trend": self._fred_trend(fx, window=10),
                "source": "FRED / Federal Reserve H.10 (USD/INR)",
            }

        return ind

    # ── Australia indicators (RBA → ABS → FRED, layered freshness) ──

    def _fetch_indicators_au(self) -> Dict:
        """Fetch Australia macro indicators with a freshness-first strategy:

          1. RBA — direct from rba.gov.au (cash rate, govt bond yields,
             CPI variants including trimmed mean). Fastest update cadence.
          2. ABS — monthly CPI (headline + trimmed mean), monthly
             unemployment, quarterly real GDP. No key required.
          3. FRED — fallback for anything still missing, plus AUD/USD
             (needs a FRED key; skipped without one).

        Each source is independent: if one layer fails the others still
        produce output.
        """
        from rba_data import RBAFetcher
        from abs_data import ABSFetcher
        print("  Fetching Australia macro indicators (RBA + ABS + FRED)...", file=sys.stderr)

        ind: Dict[str, Dict] = {}

        # ── Layer 1: RBA (preferred for rates, bonds, quarterly CPI) ──
        try:
            rba = RBAFetcher()

            cash = rba.cash_rate_target()
            if cash:
                ind["cash_rate"] = cash

            bonds = rba.govt_bond_yields()
            if bonds:
                ind["govt_bonds"] = bonds
                # Pick out 10Y as the headline long-rate indicator
                if "10y" in bonds:
                    ind["gov_10y"] = {**bonds["10y"], "source": "RBA F2 (10Y bond)"}

            curve = rba.yield_curve()
            if curve:
                ind["yield_curve_spread"] = {
                    "value": curve["spread"],
                    "unit": curve["unit"],
                    "signal": curve["signal"],
                    "source": curve["source"],
                }

            # RBA trimmed mean — RBA's preferred underlying inflation measure
            tm = rba.cpi("trimmed_mean")
            if tm:
                ind["cpi_trimmed_mean"] = tm

            # RBA quarterly headline CPI (deeper than ABS monthly indicator)
            headline_q = rba.cpi("headline")
            if headline_q:
                ind["cpi_quarterly"] = headline_q
        except Exception as e:
            print(f"  RBA layer error: {e}", file=sys.stderr)

        # ── Layer 2: ABS monthly data (freshest inflation, jobs, GDP) ──
        try:
            abs_f = ABSFetcher()
            cpi_monthly = abs_f.cpi_monthly()
            if cpi_monthly:
                # Monthly all-groups CPI is the most current headline read.
                ind["inflation_rate"] = cpi_monthly
                ind["cpi"] = cpi_monthly
            tm_monthly = abs_f.cpi_trimmed_mean()
            if tm_monthly:
                # Monthly trimmed mean supersedes the RBA quarterly one as
                # the headline underlying measure; keep the quarterly too.
                if "cpi_trimmed_mean" in ind:
                    ind["cpi_trimmed_mean_quarterly"] = ind["cpi_trimmed_mean"]
                ind["cpi_trimmed_mean"] = tm_monthly
            unemp = abs_f.unemployment()
            if unemp:
                ind["unemployment_rate"] = unemp
            gdp = abs_f.real_gdp()
            if gdp and gdp.get("yoy_pct") is not None:
                # Growth assessors read value as YoY % and trend as its
                # direction; the q/q print rides along for the brief.
                ind["real_gdp"] = {
                    **gdp,
                    "value": gdp["yoy_pct"],
                    "unit": "% YoY",
                    "trend": gdp.get("yoy_trend", gdp.get("trend", "unknown")),
                }
        except Exception as e:
            print(f"  ABS layer error: {e}", file=sys.stderr)

        # ABS monthly unavailable: use the RBA trimmed mean (the RBA's own
        # policy-relevant measure) rather than reporting inflation missing.
        if "inflation_rate" not in ind:
            fallback = ind.get("cpi_trimmed_mean") or ind.get("cpi_quarterly")
            if fallback:
                ind["inflation_rate"] = fallback
                ind.setdefault("cpi", fallback)

        # If still no inflation_rate, we'll fall back to FRED below.

        # ── Layer 3: FRED fallback for whatever's still missing ──
        if not self.fred_key:
            # No FRED key — return what we got from layers 1+2
            if "inflation_rate" not in ind:
                print(
                    "WARNING: FRED key not set and no inflation data from RBA/ABS.",
                    file=sys.stderr,
                )
            return ind

        # FRED fills the gaps that RBA/ABS don't cover on this free path:
        # real GDP YoY%, monthly unemployment, AUD/USD spot.
        gdp = None if "real_gdp" in ind else self._fred_fetch(self.FRED_AU_SERIES["real_gdp_yoy"], periods=8)
        if gdp:
            ind["real_gdp"] = {
                "value": round(float(gdp[0]["value"]), 2),
                "unit": "% YoY",
                "date": gdp[0]["date"],
                "trend": self._fred_trend(gdp, window=4),
                "source": "FRED / OECD / ABS (Australia real GDP, quarterly YoY%)",
            }

        unemp = None if "unemployment_rate" in ind else self._fred_fetch(self.FRED_AU_SERIES["unemployment"], periods=12)
        if unemp:
            ind["unemployment_rate"] = {
                "value": round(float(unemp[0]["value"]), 2),
                "unit": "%",
                "date": unemp[0]["date"],
                "trend": self._fred_trend(unemp),
                "source": "FRED / OECD / ABS (Australia unemployment, monthly)",
            }

        # If RBA didn't provide cash rate (fetch failed), fall back to FRED
        if "cash_rate" not in ind:
            cash = self._fred_fetch(self.FRED_AU_SERIES["cash_rate"])
            if cash:
                ind["cash_rate"] = {
                    "value": float(cash[0]["value"]),
                    "unit": "%",
                    "date": cash[0]["date"],
                    "trend": self._fred_trend(cash),
                    "source": "FRED / OECD (AU interbank call rate, RBA proxy)",
                }

        # If RBA didn't provide gov_10y, fall back to FRED's monthly series
        if "gov_10y" not in ind:
            gov10 = self._fred_fetch(self.FRED_AU_SERIES["gov_10y"])
            if gov10:
                ind["gov_10y"] = {
                    "value": float(gov10[0]["value"]),
                    "unit": "%",
                    "date": gov10[0]["date"],
                    "trend": self._fred_trend(gov10),
                    "source": "FRED / OECD (Australia 10Y govt bond yield)",
                }

        # If ABS+RBA didn't provide inflation, fall back to FRED quarterly
        if "inflation_rate" not in ind:
            cpi = self._fred_fetch(self.FRED_AU_SERIES["cpi_yoy"], periods=12)
            if cpi:
                ind["inflation_rate"] = {
                    "value": round(float(cpi[0]["value"]), 2),
                    "unit": "% YoY",
                    "date": cpi[0]["date"],
                    "trend": self._fred_trend(cpi, window=4),
                    "source": "FRED / OECD / ABS (Australia CPI YoY%, quarterly)",
                }
                ind["cpi"] = ind["inflation_rate"]

        # AUD/USD daily — DEXUSAL is "USD per 1 AUD", which is exactly
        # how AUD/USD is normally quoted (e.g. 0.65). Use raw value.
        fx = self._fred_fetch(self.FRED_AU_SERIES["aud_usd"], periods=30)
        if fx:
            ind["aud_usd"] = {
                "value": float(fx[0]["value"]),
                "unit": "USD per AUD",
                "date": fx[0]["date"],
                "trend": self._fred_trend(fx, window=10),
                "source": "FRED / Federal Reserve H.10 (DEXUSAL — USD per AUD)",
            }

        return ind

    # ── US indicators (Alpha Vantage) ────────────────────────

    @staticmethod
    def _yoy_from_quarterly(data: Dict) -> List[Dict]:
        """Quarterly level series (AV shape, newest-first) → YoY % list,
        newest-first, each quarter matched to the same quarter a year ago."""
        rows = []
        for row in data.get("data", []):
            v = _num(row.get("value"))
            if v is not None and row.get("date"):
                rows.append((row["date"], v))
        by_date = dict(rows)
        out = []
        for d, v in rows:
            prior = by_date.get(f"{int(d[:4]) - 1}{d[4:]}")
            if prior:
                out.append({"date": d, "value": round((v / prior - 1) * 100, 2)})
        return out

    @staticmethod
    def _cpi_yoy_series(cpi_data: Dict) -> List[tuple]:
        """[(date, yoy_pct), ...] newest-first, matching each monthly CPI
        print to the print exactly 12 months earlier."""
        by_month = {}
        for row in cpi_data.get("data", []):
            try:
                by_month[row["date"][:7]] = (row["date"], float(row["value"]))
            except (KeyError, TypeError, ValueError):
                continue
        out = []
        for ym in sorted(by_month, reverse=True):
            y, m = int(ym[:4]), ym[5:7]
            prior = by_month.get(f"{y - 1}-{m}")
            if prior and prior[1] > 0:
                date, val = by_month[ym]
                out.append((date, (val / prior[1] - 1) * 100))
        return out

    def _fetch_indicators_us(self) -> Dict:
        """Fetch all key economic indicators from Alpha Vantage"""
        print("  Fetching economic indicators...", file=sys.stderr)

        indicators = {}

        # Federal Funds Rate
        ff_data = self._av_fetch("FEDERAL_FUNDS_RATE")
        if ff_data:
            latest = self._latest_value(ff_data)
            indicators["federal_funds_rate"] = {
                "value": _num(latest["value"]) if latest else None,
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
                "value": _num(latest["value"]) if latest else None,
                "unit": "index",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(cpi_data),
                "source": "Alpha Vantage / BLS",
            }

        # Inflation Rate — prefer CPI YoY derived from the monthly BLS series
        # (current to last month). Alpha Vantage's INFLATION endpoint is the
        # World Bank annual figure and can be years old.
        cpi_yoy = self._cpi_yoy_series(cpi_data) if cpi_data else []
        if cpi_yoy:
            values = [v for _, v in cpi_yoy[:6]]
            diff = values[0] - values[-1]
            indicators["inflation_rate"] = {
                "value": round(cpi_yoy[0][1], 2),
                "unit": "% YoY",
                "date": cpi_yoy[0][0],
                "trend": "stable" if abs(diff) < 0.1 else ("rising" if diff > 0 else "declining"),
                "source": "Derived: BLS CPI-U YoY (via Alpha Vantage)",
            }
        inf_data = None if cpi_yoy else self._av_fetch("INFLATION")
        if inf_data:
            latest = self._latest_value(inf_data)
            indicators["inflation_rate"] = {
                "value": _num(latest["value"]) if latest else None,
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
                "value": _num(latest["value"]) if latest else None,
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
                "value": _num(latest["value"]) if latest else None,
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
                "date": min(indicators["treasury_10y"]["date"] or "", indicators["treasury_2y"]["date"] or "") or None,
                "signal": "normal" if spread > 0 else "inverted (recession signal)",
            }

        # Unemployment
        unemp_data = self._av_fetch("UNEMPLOYMENT")
        if unemp_data:
            latest = self._latest_value(unemp_data)
            indicators["unemployment_rate"] = {
                "value": _num(latest["value"]) if latest else None,
                "unit": "%",
                "date": latest["date"] if latest else None,
                "trend": self._trend_from_series(unemp_data),
                "source": "Alpha Vantage / BLS",
            }

        # Real GDP
        gdp_data = self._av_fetch("REAL_GDP", {"interval": "quarterly"})
        if gdp_data:
            # Levels → year-on-year %, so growth is judged on the same
            # "% YoY" scale as Australia (a raw $bn level has no meaning
            # against growth thresholds).
            yoy = self._yoy_from_quarterly(gdp_data)
            if yoy:
                prev = yoy[1]["value"] if len(yoy) > 1 else None
                indicators["real_gdp"] = {
                    "value": yoy[0]["value"],
                    "unit": "% YoY",
                    "date": yoy[0]["date"],
                    "previous": prev,
                    "trend": ("unknown" if prev is None else "stable" if abs(yoy[0]["value"] - prev) < 0.1
                              else "rising" if yoy[0]["value"] > prev else "declining"),
                    "source": "Derived: BEA real GDP YoY (via Alpha Vantage)",
                }

        return indicators

    # ── Finnhub Earnings Calendar ────────────────────────────

    @staticmethod
    def _normalize_earnings(rows: List[Dict]) -> List[Dict]:
        hour_label = {"bmo": "before market open", "amc": "after market close",
                      "dmh": "during market hours"}
        out = []
        for e in rows:
            out.append({
                "symbol": e.get("symbol", ""),
                "date": e.get("date", ""),
                "hour": e.get("hour", ""),
                "timing": hour_label.get(e.get("hour", ""), "time not announced"),
                "quarter": e.get("quarter"),
                "year": e.get("year"),
                "eps_estimate": e.get("epsEstimate"),
                "eps_actual": e.get("epsActual"),
                "revenue_estimate": e.get("revenueEstimate"),
                "revenue_actual": e.get("revenueActual"),
            })
        out.sort(key=lambda x: (x["date"], x["symbol"]))
        return out

    def fetch_earnings(self, days: int = 7, symbols: Optional[List[str]] = None) -> List[Dict]:
        """Upcoming earnings from Finnhub.

        With `symbols`, queries each symbol directly (reliable — this is
        how a holding's date should be checked). Without, returns the
        whole window (US-centric on the free tier), uncapped and sorted."""
        if not self.fh_key:
            return []

        now = datetime.now()
        from_date = now.strftime("%Y-%m-%d")
        to_date = (now + timedelta(days=days)).strftime("%Y-%m-%d")

        queries = [s.strip().upper() for s in symbols if s.strip()] if symbols else [None]
        results: List[Dict] = []
        for sym in queries:
            cache_name = f"earnings_{sym or 'all'}_{days}d"
            cached = self._read_cache(cache_name)
            if cached is not None:
                results.extend(cached)
                continue
            params = {"from": from_date, "to": to_date, "token": self.fh_key}
            if sym:
                params["symbol"] = sym
            try:
                resp = requests.get(f"{self.FINNHUB_BASE}/calendar/earnings",
                                    params=params, timeout=15)
                resp.raise_for_status()
                rows = self._normalize_earnings(resp.json().get("earningsCalendar", []))
                self._write_cache(cache_name, rows)
                results.extend(rows)
            except Exception as e:
                print(f"  Finnhub earnings error ({sym or 'all'}): {redact(e)}", file=sys.stderr)
        results.sort(key=lambda x: (x["date"], x["symbol"]))
        return results

    @staticmethod
    def held_us_symbols() -> List[str]:
        """US-listed symbols currently held (no exchange suffix)."""
        try:
            with open(PORTFOLIO_FILE) as f:
                state = json.load(f)
        except Exception:
            return []
        out = []
        for acct in state.get("accounts", {}).values():
            for pos in acct.get("positions", []):
                sym = pos.get("symbol", "")
                if sym and "." not in sym and (pos.get("quantity") or 0) > 0:
                    out.append(sym)
        return sorted(set(out))

    # ── Economic calendar (ForexFactory feed + central-bank schedules) ──

    def fetch_economic_calendar(
        self, region: str = "US", days: int = 7, min_impact: str = "low",
    ) -> Dict:
        """Upcoming economic releases and rate decisions for a region.

        Finnhub's /calendar/economic is not on the free tier (403), so this
        uses calendar_sources.build_calendar: the free ForexFactory weekly
        feed plus the published RBA/FOMC meeting schedules. Times are
        given in Sydney time. Returns the full calendar dict (events,
        status, coverage notes)."""
        from calendar_sources import build_calendar
        region = self._normalize_region(region)
        try:
            cal = build_calendar(region, days=days, min_impact=min_impact)
        except Exception as e:
            cal = {"region": region, "days_ahead": days, "min_impact": min_impact,
                   "count": 0, "events": [], "status": f"unavailable: {redact(e)}"}
        self.calendar_status = cal.get("status", "unknown")
        return cal

    # ── VIX from yfinance ────────────────────────────────────

    def fetch_vix(self, region: str = "US") -> Optional[Dict]:
        """Fetch current VIX from yfinance.

        Region-aware: ^VIX for US, ^AXVI for AU, ^INDIAVIX for India.
        """
        region = self._normalize_region(region)
        ticker_symbol = (
            "^INDIAVIX" if region == "IN"
            else "^AXVI" if region == "AU"
            else "^VIX"
        )
        cache_name = f"vix_{region.lower()}"

        cached = self._read_cache(cache_name)
        if cached is not None:
            return cached

        try:
            import yfinance as yf
            vix = yf.Ticker(ticker_symbol)
            hist = vix.history(period="5d")
            if hist.empty:
                return None
            current = float(hist["Close"].iloc[-1])
            prev = float(hist["Close"].iloc[-2]) if len(hist) > 1 else current
            result = {
                "ticker": ticker_symbol,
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
            print(f"  VIX fetch error ({ticker_symbol}): {e}", file=sys.stderr)
            return None

    # ── Combined Output ──────────────────────────────────────

    def fetch_all(self, earnings_days: int = 7, region: str = "US") -> Dict:
        """Fetch all economic data for the given region. Earnings are
        checked for the US-listed symbols actually held."""
        region = self._normalize_region(region)
        now = datetime.now()

        indicators = self.fetch_indicators(region=region)
        held = self.held_us_symbols()
        earnings = self.fetch_earnings(max(earnings_days, 30), symbols=held) if held else []
        vix = self.fetch_vix(region=region)
        calendar = self.fetch_economic_calendar(region=region, days=earnings_days, min_impact="medium")

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": now.isoformat(),
            "region": region,
            "data_source": (
                "FRED + Finnhub + yfinance (India)" if region == "IN"
                else "RBA + ABS + FRED + Finnhub + yfinance (Australia)" if region == "AU"
                else "Alpha Vantage + Finnhub + yfinance (US)"
            ),
            "indicators": indicators,
            "vix": vix,
            "earnings_calendar": {
                "days_ahead": max(earnings_days, 30),
                "symbols": held,
                "count": len(earnings),
                "events": earnings,
                "note": "Held US-listed symbols only (Finnhub, per symbol).",
            },
            "economic_calendar": calendar,
        }


def main():
    parser = argparse.ArgumentParser(
        description="Economic indicators & calendars — real data"
    )
    parser.add_argument("--indicators", action="store_true", help="Fetch economic indicators only")
    parser.add_argument("--earnings", action="store_true", help="Fetch earnings calendar only (US-only on free tier)")
    parser.add_argument("--calendar", action="store_true", help="Fetch upcoming economic events for the chosen region")
    parser.add_argument("--vix", action="store_true", help="Fetch VIX only")
    parser.add_argument("--all", action="store_true", help="Fetch everything")
    parser.add_argument("--days", type=int, default=7, help="Days ahead for earnings/economic calendar")
    parser.add_argument("--symbols", help="Comma-separated symbols for --earnings (default: whole window)")
    parser.add_argument(
        "--region",
        default="US",
        help=(
            "Macro region: US (Alpha Vantage), AU/ASX (RBA + ABS + FRED), "
            "or IN/NSE/BSE (FRED). Default US."
        ),
    )
    parser.add_argument(
        "--impact",
        default="low",
        choices=["low", "medium", "high"],
        help="Minimum impact level for --calendar (default: low = include all)",
    )

    args = parser.parse_args()
    if not any([args.indicators, args.earnings, args.calendar, args.vix, args.all]):
        args.all = True

    econ = EconomicData()

    try:
        if args.all:
            result = econ.fetch_all(args.days, region=args.region)
        elif args.indicators:
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "region": EconomicData._normalize_region(args.region),
                "indicators": econ.fetch_indicators(region=args.region),
            }
        elif args.earnings:
            syms = args.symbols.split(",") if args.symbols else None
            earnings = econ.fetch_earnings(args.days, symbols=syms)
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "earnings_calendar": {"days_ahead": args.days, "symbols": syms,
                                      "count": len(earnings), "events": earnings},
            }
        elif args.calendar:
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "region": EconomicData._normalize_region(args.region),
                "economic_calendar": econ.fetch_economic_calendar(
                    region=args.region, days=args.days, min_impact=args.impact,
                ),
            }
        elif args.vix:
            result = {
                "schema_version": EconomicData.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "region": EconomicData._normalize_region(args.region),
                "vix": econ.fetch_vix(region=args.region),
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
