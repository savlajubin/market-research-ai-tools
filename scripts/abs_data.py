#!/usr/bin/env python3
"""
ABS Data Fetcher

Fetches Australian macro data from the Australian Bureau of Statistics
Data API (https://data.api.abs.gov.au/rest/). Open access — no key required.

The ABS API returns SDMX. We request CSV (`Accept:
application/vnd.sdmx.data+csv`) so the response is plain rows without an
SDMX parser.

What it provides (all verified against the live API, Dec 2026):
  - Monthly CPI, all groups, year-ended %          CPI  3.10001.10.50.M
  - Monthly CPI, trimmed mean (SA), year-ended %   CPI  3.999902.20.50.M
  - Unemployment rate, persons 15+, SA, monthly    LF   M13.3.1599.20.AUS.M
  - Real GDP (chain volume, SA), quarterly         ANA_AGG M1 (level) / M2 (q/q %)

Usage:
    from abs_data import ABSFetcher
    f = ABSFetcher()
    f.cpi_monthly()          # headline monthly CPI YoY%
    f.cpi_trimmed_mean()     # trimmed mean monthly YoY%
    f.unemployment()         # unemployment rate %
    f.real_gdp()             # real GDP q/q % and y/y %

CLI:
    python3 scripts/abs_data.py [cpi|unemployment|gdp|all]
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
    """Fetches ABS Data API series and exposes typed helpers.

    SDMX query syntax is `data/ABS,{dataflow}/{key}` where `key` is a
    dot-separated tuple of dimension codes, in the dataflow's dimension
    order. The keys below are hardcoded known-good values.
    """

    # The API moved from api.data.abs.gov.au/data to this host in 2026;
    # the old host no longer resolves.
    BASE = "https://data.api.abs.gov.au/rest/data"

    # CPI key dimensions: MEASURE.INDEX.TSEST.REGION.FREQ
    #   MEASURE 3 = % change from corresponding period of previous year
    #   INDEX   10001 = All groups CPI; 999902 = Trimmed mean
    #           (30002 is "Bread and cereal products" — NOT all groups)
    #   TSEST   10 = original, 20 = seasonally adjusted
    #   REGION  50 = Weighted average of eight capital cities
    CPI_HEADLINE_KEY = "3.10001.10.50.M"
    CPI_TRIMMED_MEAN_KEY = "3.999902.20.50.M"

    # LF key dimensions: MEASURE.SEX.AGE.TSEST.REGION.FREQ
    #   M13 = unemployment rate, 3 = persons, 1599 = 15 years and over
    UNEMPLOYMENT_KEY = "M13.3.1599.20.AUS.M"

    # ANA_AGG key dimensions: MEASURE.DATA_ITEM.TSEST.REGION.FREQ
    #   M1 = chain volume measures ($m), M2 = % change from previous period
    #   GPM = GDP
    GDP_LEVEL_KEY = "M1.GPM.20.AUS.Q"
    GDP_QOQ_KEY = "M2.GPM.20.AUS.Q"

    def __init__(self):
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # ── Fetch with cache (stale cache served if a refresh fails) ──

    def _cache_file(self, name: str) -> Path:
        return CACHE_DIR / f"abs_{name}.csv"

    @staticmethod
    def _cache_age_hours(path: Path) -> Optional[float]:
        if not path.exists():
            return None
        return (datetime.now().timestamp() - path.stat().st_mtime) / 3600

    def _fetch_csv(self, dataflow: str, key: str, cache_name: str,
                   start_period: str = None) -> Optional[Dict]:
        """Return {"text": csv, "stale": bool} or None.

        A fresh cache is used as-is. Otherwise we refetch; if the refetch
        fails and any cache exists, it is returned with stale=True so a
        temporary outage degrades to an older (flagged) value rather than
        a missing one."""
        cache_path = self._cache_file(cache_name)
        age = self._cache_age_hours(cache_path)
        if age is not None and age < CACHE_TTL_HOURS:
            try:
                return {"text": cache_path.read_text(encoding="utf-8"), "stale": False}
            except OSError:
                pass

        url = f"{self.BASE}/ABS,{dataflow}/{key}"
        params = {"dimensionAtObservation": "AllDimensions"}
        if start_period:
            params["startPeriod"] = start_period
        try:
            r = requests.get(url, headers=_HEADERS, params=params, timeout=30)
            r.raise_for_status()
            text = r.text
            first_line = text.splitlines()[0] if text else ""
            if "TIME_PERIOD" not in first_line:
                raise ValueError("response is not an SDMX CSV")
            try:
                cache_path.write_text(text, encoding="utf-8")
            except OSError as e:
                print(f"  ABS cache write failed: {e}", file=sys.stderr)
            return {"text": text, "stale": False}
        except Exception as e:
            print(f"  ABS fetch error ({dataflow}/{key}): {e}", file=sys.stderr)
            if cache_path.exists():
                try:
                    return {"text": cache_path.read_text(encoding="utf-8"), "stale": True}
                except OSError:
                    pass
            return None

    # ── Parsing ───────────────────────────────────────────────

    def _parse_observations(self, csv_text: str) -> List[Dict]:
        """Parse an ABS SDMX CSV into observations, newest-first.
        Rows arrive in no guaranteed order, so we always sort."""
        reader = csv.DictReader(StringIO(csv_text))
        observations: List[Dict] = []
        for row in reader:
            time_period = (row.get("TIME_PERIOD") or "").strip()
            obs_value = (row.get("OBS_VALUE") or "").strip()
            if not time_period or not obs_value:
                continue
            try:
                value = float(obs_value)
            except ValueError:
                continue
            date_iso = self._normalize_period(time_period)
            if not date_iso:
                continue
            observations.append({"date": date_iso, "value": value, "period": time_period})
        observations.sort(key=lambda o: o["date"], reverse=True)
        return observations

    @staticmethod
    def _normalize_period(period: str) -> Optional[str]:
        """Map ABS TIME_PERIOD (YYYY-MM, YYYY-Qn, YYYY) → YYYY-MM-DD.
        A quarter maps to the first day of its last month (Q3 → Sep 1)."""
        s = period.strip()
        try:
            if "-Q" in s:
                year, q = s.split("-Q")
                month = {"1": "03", "2": "06", "3": "09", "4": "12"}.get(q)
                if month:
                    return f"{int(year):04d}-{month}-01"
            elif "-" in s:
                year, month = s.split("-")
                return f"{int(year):04d}-{int(month):02d}-01"
            elif s.isdigit() and len(s) == 4:
                return f"{int(s):04d}-12-01"
        except (ValueError, KeyError):
            return None
        return None

    @staticmethod
    def trend(observations: List[Dict], window: int = 6, threshold: float = 0.05) -> str:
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
        if abs(diff) < threshold:
            return "stable"
        return "rising" if diff > 0 else "declining"

    def _latest(self, dataflow: str, key: str, cache_name: str, start_period: str,
                source: str, unit: str, window: int = 6, decimals: int = 2) -> Optional[Dict]:
        got = self._fetch_csv(dataflow, key, cache_name, start_period=start_period)
        if not got:
            return None
        obs = self._parse_observations(got["text"])
        if not obs:
            return None
        out = {
            "value": round(obs[0]["value"], decimals),
            "unit": unit,
            "date": obs[0]["date"],
            "period": obs[0]["period"],
            "previous": round(obs[1]["value"], decimals) if len(obs) > 1 else None,
            "trend": self.trend(obs, window=window),
            "source": source,
        }
        if got["stale"]:
            out["stale"] = True
        return out

    # ── Public typed helpers ──────────────────────────────────

    def cpi_monthly(self) -> Optional[Dict]:
        """Monthly CPI, all groups, year-ended % (headline)."""
        r = self._latest("CPI", self.CPI_HEADLINE_KEY, "cpi_headline_monthly", "2025-01",
                         "ABS Monthly CPI (all groups, original, YoY%)", "% YoY", decimals=1)
        if r:
            r["measure"] = "headline"
        return r

    def cpi_trimmed_mean(self) -> Optional[Dict]:
        """Monthly CPI trimmed mean (seasonally adjusted), year-ended %."""
        r = self._latest("CPI", self.CPI_TRIMMED_MEAN_KEY, "cpi_trimmed_mean_monthly", "2025-01",
                         "ABS Monthly CPI (trimmed mean, SA, YoY%)", "% YoY", decimals=1)
        if r:
            r["measure"] = "trimmed_mean"
        return r

    def unemployment(self) -> Optional[Dict]:
        """Unemployment rate, persons 15+, seasonally adjusted, monthly."""
        return self._latest("LF", self.UNEMPLOYMENT_KEY, "unemployment_monthly", "2025-01",
                            "ABS Labour Force (unemployment rate, SA, monthly)", "%",
                            decimals=2)

    def real_gdp(self) -> Optional[Dict]:
        """Real GDP growth: quarter-on-quarter % (ABS published) and
        year-on-year % (derived from chain volume levels)."""
        qoq = self._latest("ANA_AGG", self.GDP_QOQ_KEY, "gdp_qoq", "2024-Q1",
                           "ABS National Accounts (real GDP, SA, q/q %)", "% q/q",
                           window=4, decimals=2)
        if not qoq:
            return None
        got = self._fetch_csv("ANA_AGG", self.GDP_LEVEL_KEY, "gdp_level", start_period="2023-Q1")
        yoy_series = []
        if got:
            obs = self._parse_observations(got["text"])
            yoy_series = self.yoy_from_levels(obs)
        qoq["qoq_pct"] = qoq["value"]
        qoq["yoy_pct"] = yoy_series[0]["value"] if yoy_series and yoy_series[0]["period"] == qoq["period"] else None
        qoq["yoy_previous_pct"] = yoy_series[1]["value"] if len(yoy_series) > 1 else None
        # Year-on-year trend is steadier than the quarterly prints.
        if len(yoy_series) >= 2:
            qoq["yoy_trend"] = self.trend(yoy_series, window=2, threshold=0.1)
        return qoq

    @staticmethod
    def yoy_from_levels(obs: List[Dict]) -> List[Dict]:
        """Quarterly levels (newest-first) → year-on-year % changes
        (newest-first), matching each quarter to the same quarter a year
        earlier."""
        levels = {o["period"]: o["value"] for o in obs}
        out = []
        for o in obs:
            try:
                y, q = o["period"].split("-Q")
            except ValueError:
                continue
            prior = levels.get(f"{int(y) - 1}-Q{q}")
            if prior:
                out.append({"period": o["period"], "date": o["date"],
                            "value": round((o["value"] / prior - 1) * 100, 2)})
        return out


def main():
    import json
    f = ABSFetcher()
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"
    out = {}
    if arg in ("cpi", "all"):
        out["cpi_headline"] = f.cpi_monthly()
        out["cpi_trimmed_mean"] = f.cpi_trimmed_mean()
    if arg in ("unemployment", "all"):
        out["unemployment"] = f.unemployment()
    if arg in ("gdp", "all"):
        out["real_gdp"] = f.real_gdp()
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
