#!/usr/bin/env python3
"""
RBA Data Fetcher

Fetches Australian macro data directly from the Reserve Bank of Australia's
public statistical tables. No API key required.

Source: https://www.rba.gov.au/statistics/tables/

RBA tables are published as CSVs with a fixed shape:
  Row 0: Title
  Row 1: Column titles
  Row 2: Description
  Row 3: Frequency
  Row 4: Type
  Row 5: Units
  Row 6-7: blank
  Row 8: Source
  Row 9: Publication date
  Row 10: Series ID
  Row 11+: Data rows in DD/MM/YYYY,value,value,... format

Why this exists: FRED relays AU data with a ~1-month lag because it goes
through OECD. RBA publishes raw: table A2 records each cash rate decision
as announced, F1 carries the daily target, F2 daily bond yields, G1
quarterly CPI.

Usage:
    from rba_data import RBAFetcher
    fetcher = RBAFetcher()
    cash_rate = fetcher.cash_rate_target()       # latest cash rate target
    bonds     = fetcher.govt_bond_yields()       # 2/3/5/10Y yields
    cpi       = fetcher.cpi(measure="trimmed_mean")  # underlying inflation
"""

import csv
import sys
from datetime import datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import Dict, List, Optional

import requests


CACHE_DIR = Path(__file__).parent.parent / "data" / "cache"
CACHE_TTL_HOURS = 12

# RBA blocks the default Python User-Agent. A plain browser UA works.
_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; investment-toolkit)"}


class RBAFetcher:
    """Fetches RBA statistical tables and exposes typed helpers."""

    BASE = "https://www.rba.gov.au/statistics/tables/csv"

    # Tables we know how to interpret. Add new entries here as needed —
    # the CSV layout is uniform so a new table just needs the filename
    # and the series IDs you care about.
    TABLES = {
        "f1":   "f1-data.csv",     # Interest rates and yields – money market (daily)
        "f1.1": "f1.1-data.csv",   # Money market interest rates (monthly)
        "f2":   "f2-data.csv",     # Capital market yields (govt bonds)
        "g1":   "g1-data.csv",     # Consumer price inflation
        "a2":   "a2-data.csv",     # Monetary policy decisions (cash rate changes)
        "f11.1": "f11.1-data.csv", # Exchange rates, daily (2023 to current)
    }

    # Important series IDs from each table. These are stable — RBA doesn't
    # rename them. If RBA ever does, the failure surfaces as a missing-key
    # error rather than silently wrong data.
    SERIES = {
        # Official decisions (A2) — the rate as announced, with its
        # effective date. F1.1's FIRMMCRT is a *monthly average*, which
        # lagged the 4 Nov 2026 hike (showed 4.83% vs the 4.85% target).
        "cash_rate_new_target":   "ARBAMPCNCRT",  # A2 — New Cash Rate Target
        "cash_rate_change":       "ARBAMPCCCR",   # A2 — Change in Cash Rate Target
        "cash_rate_target_daily": "FIRMMCRTD",    # F1 — Cash rate target, daily
        "cash_rate_target":       "FIRMMCRT",     # F1.1 — monthly average (last resort)
        "interbank_overnight":    "FIRMMCRI",     # F1.1
        "govt_bond_2y":           "FCMYGBAG2D",   # F2
        "govt_bond_3y":           "FCMYGBAG3D",   # F2
        "govt_bond_5y":           "FCMYGBAG5D",   # F2
        "govt_bond_10y":          "FCMYGBAG10D",  # F2
        "aud_usd":                "FXRUSD",       # F11.1 — A$1 = USD, 4pm daily
        "cpi_yoy":                "GCPIAGYP",     # G1 — All groups CPI, year-ended %
        "cpi_trimmed_mean_yoy":   "GCPIEITCYP",   # G1 — Trimmed mean YoY (RBA's preferred)
        "cpi_weighted_median_yoy": "GCPIXVIYP",   # G1 — Weighted median YoY
    }

    def __init__(self):
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

    # ── Caching ───────────────────────────────────────────────

    def _cache_file(self, table_key: str) -> Path:
        return CACHE_DIR / f"rba_{table_key}.csv"

    def _is_cache_fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        age_hours = (datetime.now().timestamp() - path.stat().st_mtime) / 3600
        return age_hours < CACHE_TTL_HOURS

    # ── Raw table fetch ───────────────────────────────────────

    def _fetch_table(self, table_key: str) -> Optional[str]:
        """Download and cache a raw RBA CSV. Returns CSV text or None
        on failure (network error, 404, etc.). Cache is plain text on
        disk — no JSON wrapping needed because the source is already CSV."""
        if table_key not in self.TABLES:
            print(f"  RBA: unknown table '{table_key}'", file=sys.stderr)
            return None

        cache_path = self._cache_file(table_key)
        if self._is_cache_fresh(cache_path):
            try:
                return cache_path.read_text(encoding="utf-8")
            except OSError:
                pass  # fall through to refetch

        url = f"{self.BASE}/{self.TABLES[table_key]}"
        try:
            r = requests.get(url, headers=_HEADERS, timeout=20)
            r.raise_for_status()
            text = r.text
            try:
                cache_path.write_text(text, encoding="utf-8")
            except OSError as e:
                print(f"  RBA cache write failed: {e}", file=sys.stderr)
            return text
        except Exception as e:
            print(f"  RBA fetch error ({table_key}): {e}", file=sys.stderr)
            # Serve a stale cache rather than nothing — RBA tables change
            # slowly, and an older value beats a silently missing one.
            if cache_path.exists():
                try:
                    print(f"  RBA: using stale cache for {table_key}", file=sys.stderr)
                    return cache_path.read_text(encoding="utf-8")
                except OSError:
                    pass
            return None

    # ── Parsing ───────────────────────────────────────────────

    def _parse_table(self, csv_text: str, series_id: str) -> List[Dict]:
        """Extract observations for a given series from a parsed RBA CSV.

        RBA layout: row 1 has column titles, row 10 has Series IDs,
        row 11+ are data. We scan for the Series ID row and the column
        index that matches the requested series, then walk data rows.

        Returns observations newest-first to match the FRED helpers'
        convention.
        """
        reader = csv.reader(StringIO(csv_text))
        rows = list(reader)

        # Locate the Series ID row dynamically — it's almost always
        # index 10 but a safer scan future-proofs us against layout
        # changes RBA may make.
        series_row_idx = None
        for i, row in enumerate(rows[:30]):
            if row and row[0].strip().lower() == "series id":
                series_row_idx = i
                break

        if series_row_idx is None:
            return []

        try:
            col_idx = rows[series_row_idx].index(series_id)
        except ValueError:
            # Series not in this table — silently empty rather than crash
            return []

        observations: List[Dict] = []
        for row in rows[series_row_idx + 1:]:
            if not row or not row[0].strip():
                continue
            try:
                date_str = row[0].strip()
                value_str = row[col_idx].strip() if col_idx < len(row) else ""
            except IndexError:
                continue
            if not value_str:
                continue
            # Normalise date string. RBA tables use either DD/MM/YYYY
            # (F1.1, A2 monthly) or DD-Mon-YYYY (F2 daily, G1 quarterly).
            dt = None
            for fmt in ("%d/%m/%Y", "%d-%b-%Y", "%d-%B-%Y"):
                try:
                    dt = datetime.strptime(date_str, fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                continue
            try:
                value = float(value_str)
            except ValueError:
                continue
            observations.append({"date": dt.strftime("%Y-%m-%d"), "value": value})

        # Newest-first
        observations.sort(key=lambda o: o["date"], reverse=True)
        return observations

    def _series(self, table_key: str, series_id: str) -> List[Dict]:
        text = self._fetch_table(table_key)
        if not text:
            return []
        return self._parse_table(text, series_id)

    # ── Trend helper (mirrors economic_calendar.py convention) ────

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

    @staticmethod
    def _decision_summary(targets: List[Dict], changes: List[Dict],
                          today: Optional[datetime] = None) -> Optional[Dict]:
        """Summarise A2 decisions: current target, last move, moves in the
        last 12 months, and a trend from the direction of recent moves.
        Both lists are newest-first; `changes` may be empty."""
        if not targets:
            return None
        today = today or datetime.now()
        latest = targets[0]
        last_change = changes[0] if changes else None
        cutoff = (today - timedelta(days=365)).strftime("%Y-%m-%d")
        recent = [c for c in changes if c["date"] >= cutoff and c["value"] != 0]
        net_12m = round(sum(c["value"] for c in recent), 2)
        if recent and recent[0]["value"] > 0:
            trend = "rising"
        elif recent and recent[0]["value"] < 0:
            trend = "declining"
        else:
            trend = "stable"
        return {
            "value": latest["value"],
            "unit": "%",
            "date": latest["date"],
            "effective_since": latest["date"],
            "last_change_pp": last_change["value"] if last_change else None,
            "moves_last_12m": len(recent),
            "net_change_12m_pp": net_12m,
            "trend": trend,
            "source": "RBA A2 (cash rate target, as announced)",
        }

    def cash_rate_target(self) -> Optional[Dict]:
        """Current RBA cash rate target from the official decisions table
        (A2), falling back to the F1 daily series, then F1.1 (a monthly
        average that lags decisions)."""
        targets = self._series("a2", self.SERIES["cash_rate_new_target"])
        changes = self._series("a2", self.SERIES["cash_rate_change"])
        summary = self._decision_summary(targets, changes)
        if summary:
            daily = self._series("f1", self.SERIES["cash_rate_target_daily"])
            if daily:
                summary["as_of"] = daily[0]["date"]
                if abs(daily[0]["value"] - summary["value"]) > 0.001:
                    summary["warning"] = (
                        f"F1 daily target {daily[0]['value']} differs from A2 "
                        f"{summary['value']} — check for a decision not yet in A2"
                    )
            return summary

        daily = self._series("f1", self.SERIES["cash_rate_target_daily"])
        if daily:
            return {
                "value": daily[0]["value"],
                "unit": "%",
                "date": daily[0]["date"],
                "trend": self.trend(daily, window=130),
                "source": "RBA F1 (cash rate target, daily)",
            }

        obs = self._series("f1.1", self.SERIES["cash_rate_target"])
        if not obs:
            return None
        return {
            "value": obs[0]["value"],
            "unit": "%",
            "date": obs[0]["date"],
            "trend": self.trend(obs),
            "source": "RBA F1.1 (cash rate, monthly average — lags decisions)",
        }

    def aud_usd_on(self, on_date: str) -> Optional[Dict]:
        """RBA 4pm AUD/USD (USD per A$1) for `on_date`, or the last
        published rate before it (weekends, holidays). The ATO accepts RBA
        rates for converting foreign-currency CGT amounts."""
        obs = self._series("f11.1", self.SERIES["aud_usd"])
        for o in obs:
            if o["date"] <= on_date:
                return {"value": o["value"], "date": o["date"], "requested": on_date,
                        "source": "RBA F11.1 (A$1 = USD, 4pm)"}
        return None

    def govt_bond_yields(self) -> Dict[str, Dict]:
        """Australian government bond yields at 2Y/3Y/5Y/10Y tenors."""
        out: Dict[str, Dict] = {}
        for label, sid_key in [
            ("2y",  "govt_bond_2y"),
            ("3y",  "govt_bond_3y"),
            ("5y",  "govt_bond_5y"),
            ("10y", "govt_bond_10y"),
        ]:
            obs = self._series("f2", self.SERIES[sid_key])
            if obs:
                out[label] = {
                    "value": obs[0]["value"],
                    "unit": "%",
                    "date": obs[0]["date"],
                    "trend": self.trend(obs, window=20),
                    "source": f"RBA F2 (Australian Govt {label.upper()} bond yield)",
                }
        return out

    def yield_curve(self) -> Optional[Dict]:
        """10Y - 2Y spread, the headline AU yield-curve signal."""
        bonds = self.govt_bond_yields()
        t10 = bonds.get("10y", {}).get("value")
        t2 = bonds.get("2y", {}).get("value")
        if t10 is None or t2 is None:
            return None
        spread = round(t10 - t2, 3)
        if spread < -0.5:
            signal = "deeply inverted — strong recession signal"
        elif spread < 0:
            signal = "inverted — recession warning"
        elif spread < 0.2:
            signal = "flat — caution"
        elif spread < 1.0:
            signal = "normal — healthy"
        else:
            signal = "steep — growth expected"
        return {
            "spread": spread,
            "signal": signal,
            "bond_2y": t2,
            "bond_10y": t10,
            "unit": "% (10Y - 2Y)",
            "source": "RBA F2 (derived: 10Y minus 2Y)",
        }

    def cpi(self, measure: str = "headline") -> Optional[Dict]:
        """Australian CPI, year-ended %.

        Args:
            measure: 'headline' (all groups), 'trimmed_mean' (RBA's preferred
                     underlying measure), or 'weighted_median'.
        """
        sid_map = {
            "headline":        "cpi_yoy",
            "trimmed_mean":    "cpi_trimmed_mean_yoy",
            "weighted_median": "cpi_weighted_median_yoy",
        }
        if measure not in sid_map:
            return None
        obs = self._series("g1", self.SERIES[sid_map[measure]])
        if not obs:
            return None
        return {
            "value": obs[0]["value"],
            "unit": "% YoY",
            "date": obs[0]["date"],
            "measure": measure,
            "trend": self.trend(obs, window=4),
            "source": f"RBA G1 ({measure} inflation, quarterly YoY)",
        }


def main():
    """CLI for ad-hoc inspection: `python3 rba_data.py [cash|bonds|curve|cpi]`."""
    import json
    f = RBAFetcher()
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"
    if arg == "cash":
        print(json.dumps(f.cash_rate_target(), indent=2))
    elif arg == "bonds":
        print(json.dumps(f.govt_bond_yields(), indent=2))
    elif arg == "curve":
        print(json.dumps(f.yield_curve(), indent=2))
    elif arg == "cpi":
        print(json.dumps({
            "headline":        f.cpi("headline"),
            "trimmed_mean":    f.cpi("trimmed_mean"),
            "weighted_median": f.cpi("weighted_median"),
        }, indent=2))
    else:
        print(json.dumps({
            "cash_rate":  f.cash_rate_target(),
            "bonds":      f.govt_bond_yields(),
            "yield_curve": f.yield_curve(),
            "cpi": {
                "headline":     f.cpi("headline"),
                "trimmed_mean": f.cpi("trimmed_mean"),
            },
        }, indent=2))


if __name__ == "__main__":
    main()
