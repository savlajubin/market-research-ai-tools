#!/usr/bin/env python3
"""
ABS Data Fetcher

Fetches Australian macro data from the Australian Bureau of Statistics
Data API (https://api.data.abs.gov.au/). Open access — no key required.

The ABS API returns SDMX format. We request CSV (`Accept:
application/vnd.sdmx.data+csv`) so the response is human-readable rows
without needing an SDMX parser.

Why this exists alongside RBA + FRED: ABS publishes a *monthly* CPI
indicator with a ~1-month lag, fresher than FRED's quarterly relay
(~1 quarter lag) and the standard quarterly CPI from ABS itself
(~6 weeks lag). For an AU-focused user that's the biggest freshness win.

Usage:
    from abs_data import ABSFetcher
    fetcher = ABSFetcher()
    cpi = fetcher.cpi_monthly()   # latest monthly CPI YoY%
"""

import csv
import sys
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Dict, List, Optional

import requests


CACHE_DIR = Path(__file__).parent.parent / "data" / "cache"
CACHE_TTL_HOURS = 12

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; investment-toolkit)",
    "Accept": "application/vnd.sdmx.data+csv",
}


class ABSFetcher:
    """Fetches ABS Data API endpoints and exposes typed helpers.

    SDMX query syntax is `data/{dataflow}/{key}` where `key` is a dot-
    separated tuple of dimension codes. Empty dimensions are allowed
    (just leave the slot blank). We hardcode the known-good keys for
    the small set of indicators we care about.
    """

    BASE = "https://api.data.abs.gov.au/data"

    # CPI dataflow key dimensions (from CPI dataflow):
    #   MEASURE.INDEX.TSEST.REGION.FREQ
    # MEASURE: 1=index, 2=$ change, 3=annual % change
    # INDEX:   30002 = All groups CPI
    # TSEST:   10 = original, 20 = SA, 30 = trend
    # REGION:  50 = Australia (national)
    # FREQ:    M = monthly, Q = quarterly
    CPI_MONTHLY_KEY = "3.30002.10.50.M"   # All-groups CPI YoY%, original, monthly
    CPI_QUARTERLY_KEY = "3.30002.10.50.Q" # All-groups CPI YoY%, original, quarterly

    def __init__(self):
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def _cache_file(self, name: str) -> Path:
        return CACHE_DIR / f"abs_{name}.csv"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_hours = (datetime.now().timestamp() - path.stat().st_mtime) / 3600
        return age_hours < CACHE_TTL_HOURS

    def _fetch_csv(self, dataflow: str, key: str, cache_name: str,
                   start_period: str = None) -> Optional[str]:
        cache_path = self._cache_file(cache_name)
        if self._is_cache_fresh(cache_path):
            try:
                return cache_path.read_text(encoding="utf-8")
            except OSError:
                pass

        url = f"{self.BASE}/{dataflow}/{key}"
        params = {"dimensionAtObservation": "AllDimensions"}
        if start_period:
            params["startPeriod"] = start_period

        try:
            r = requests.get(url, headers=_HEADERS, params=params, timeout=30)
            r.raise_for_status()
            text = r.text
            try:
                cache_path.write_text(text, encoding="utf-8")
            except OSError as e:
                print(f"  ABS cache write failed: {e}", file=sys.stderr)
            return text
        except Exception as e:
            print(f"  ABS fetch error ({dataflow}/{key}): {e}", file=sys.stderr)
            return None

    def _parse_observations(self, csv_text: str) -> List[Dict]:
        """Parse the ABS CSV into observations, newest-first.

        Schema (consistent across dataflows):
          DATAFLOW,MEASURE,...,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,...
        """
        reader = csv.DictReader(StringIO(csv_text))
        observations: List[Dict] = []
        for row in reader:
            time_period = row.get("TIME_PERIOD", "").strip()
            obs_value = row.get("OBS_VALUE", "").strip()
            if not time_period or not obs_value:
                continue
            try:
                value = float(obs_value)
            except ValueError:
                continue

            # ABS time periods come as YYYY-MM (monthly), YYYY-Qn (quarterly),
            # or YYYY (annual). Normalise to a YYYY-MM-DD date for the
            # newest-first sort and downstream consistency.
            date_iso = self._normalize_period(time_period)
            if not date_iso:
                continue

            observations.append({"date": date_iso, "value": value, "period": time_period})

        observations.sort(key=lambda o: o["date"], reverse=True)
        return observations

    @staticmethod
    def _normalize_period(period: str) -> Optional[str]:
        """Map ABS TIME_PERIOD (YYYY-MM, YYYY-Qn, YYYY) → YYYY-MM-DD.

        For quarters we use the first day of the last month of the
        quarter (so Q1 → March 1, Q2 → June 1, etc.) — this matches how
        ABS itself reports CPI release dates.
        """
        s = period.strip()
        try:
            if "-Q" in s:
                year, q = s.split("-Q")
                month = {"1": "03", "2": "06", "3": "09", "4": "12"}.get(q)
                if month:
                    return f"{int(year):04d}-{month}-01"
            elif "-" in s:
                # YYYY-MM
                year, month = s.split("-")
                return f"{int(year):04d}-{int(month):02d}-01"
            elif s.isdigit() and len(s) == 4:
                return f"{int(s):04d}-12-01"
        except (ValueError, KeyError):
            return None
        return None

    @staticmethod
    def trend(observations: List[Dict], window: int = 6) -> str:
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
        if abs(diff) < 0.05:
            return "stable"
        return "rising" if diff > 0 else "declining"

    # ── Public typed helpers ──────────────────────────────────

    def cpi_monthly(self) -> Optional[Dict]:
        """Latest monthly CPI indicator (year-ended %). Faster than the
        quarterly headline — typically published mid-month for the prior
        month."""
        text = self._fetch_csv("CPI", self.CPI_MONTHLY_KEY, "cpi_monthly",
                               start_period="2024-01")
        if not text:
            return None
        obs = self._parse_observations(text)
        if not obs:
            return None
        return {
            "value": obs[0]["value"],
            "unit": "% YoY",
            "date": obs[0]["date"],
            "period": obs[0]["period"],
            "trend": self.trend(obs, window=6),
            "source": "ABS Monthly CPI Indicator (all groups, original, YoY%)",
        }


def main():
    """CLI: `python3 abs_data.py [cpi]`."""
    import json
    f = ABSFetcher()
    arg = sys.argv[1] if len(sys.argv) > 1 else "cpi"
    if arg == "cpi":
        print(json.dumps(f.cpi_monthly(), indent=2))


if __name__ == "__main__":
    main()
