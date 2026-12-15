#!/usr/bin/env python3
"""
Results-day data for one stock.

--snapshot (before the report): saves the consensus going in — quarter EPS
and revenue, full-year EPS for this and next fiscal year, and the EPS trend —
to data/cache/earnings_snapshot_{SYMBOL}_{DATE}.json. Run it any time in the
week before results; the daily brief engine does it automatically.

--review (after the report): compares the reported quarter with that
snapshot, and adds what the market and analysts did next: the price move
across the release, how far full-year consensus has moved since the
snapshot, analyst rating and target changes since the report, and the
headlines.

Usage:
    python3 scripts/earnings_review.py --symbol ACN --snapshot
    python3 scripts/earnings_review.py --symbol ACN --review
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import CACHE_DIR, ROOT  # noqa: E402


def _f(v) -> Optional[float]:
    try:
        f = float(v)
        return None if pd.isna(f) else f
    except (TypeError, ValueError):
        return None


def snapshot_path(symbol: str, report_date: str) -> Path:
    return CACHE_DIR / f"earnings_snapshot_{symbol}_{report_date}.json"


def next_report(ticker) -> Optional[pd.Timestamp]:
    ed = ticker.get_earnings_dates(limit=12)
    if ed is None or ed.empty:
        return None
    now = pd.Timestamp.now(tz=ed.index.tz)
    upcoming = ed[ed.index > now - pd.Timedelta(hours=12)].sort_index()
    return upcoming.index[0] if not upcoming.empty else None


def last_report(ticker) -> Optional[pd.Timestamp]:
    ed = ticker.get_earnings_dates(limit=12)
    if ed is None or ed.empty:
        return None
    done = ed[ed["Reported EPS"].notna()].sort_index()
    return done.index[-1] if not done.empty else None


def consensus(ticker) -> Dict:
    def rows(df, cols):
        if df is None or df.empty:
            return {}
        return {p: {c: _f(df.loc[p, c]) for c in cols if c in df.columns} for p in df.index}
    return {
        "eps": rows(ticker.earnings_estimate, ["avg", "low", "high", "numberOfAnalysts", "yearAgoEps"]),
        "revenue": rows(ticker.revenue_estimate, ["avg", "low", "high", "numberOfAnalysts", "yearAgoRevenue"]),
        "eps_trend": rows(ticker.eps_trend, ["current", "7daysAgo", "30daysAgo", "90daysAgo"]),
    }


def take_snapshot(symbol: str) -> Dict:
    import yfinance as yf
    t = yf.Ticker(symbol)
    when = next_report(t)
    if when is None:
        return {"symbol": symbol, "error": "no upcoming report date"}
    path = snapshot_path(symbol, when.strftime("%Y-%m-%d"))
    snap = {"symbol": symbol, "report_datetime": when.isoformat(), "taken": datetime.now().isoformat(timespec="seconds"),
            "consensus": consensus(t)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, indent=2))
    return {**snap, "saved_to": str(path.relative_to(ROOT))}


def revisions_since(snapshot: Dict, now: Dict) -> Dict:
    """% change in full-year EPS consensus between the snapshot and now."""
    out = {}
    for period in ("0y", "+1y"):
        before = (snapshot.get("eps") or {}).get(period, {}).get("avg")
        after = (now.get("eps") or {}).get(period, {}).get("avg")
        if before and after:
            out[period] = {"before": round(before, 2), "after": round(after, 2),
                           "change_pct": round((after / before - 1) * 100, 2)}
    return out


def review(symbol: str) -> Dict:
    import yfinance as yf
    from fundamental_analysis import FundamentalAnalyzer as FA
    t = yf.Ticker(symbol)
    when = last_report(t)
    if when is None:
        return {"symbol": symbol, "error": "no reported quarter found"}
    report_date = when.strftime("%Y-%m-%d")
    ed = t.get_earnings_dates(limit=12)
    row = ed.loc[when]
    closes = t.history(period="1y", interval="1d")["Close"].dropna()
    snap_file = snapshot_path(symbol, report_date)
    snap = json.loads(snap_file.read_text())["consensus"] if snap_file.exists() else None
    now = consensus(t)

    actions = FA.merge_action_cache(symbol, t.upgrades_downgrades)
    since = None
    if actions is not None and not actions.empty:
        idx = pd.DatetimeIndex(actions.index)
        recent = actions[idx >= pd.Timestamp(report_date)]
        since = [{"date": pd.Timestamp(ts).strftime("%Y-%m-%d"), "firm": r.get("Firm"), "action": r.get("Action"),
                  "from_grade": r.get("FromGrade") or None, "to_grade": r.get("ToGrade"),
                  "target_from": _f(r.get("priorPriceTarget")) or None, "target_to": _f(r.get("currentPriceTarget"))}
                 for ts, r in recent.iterrows()]

    news = None
    try:
        r = subprocess.run([sys.executable, str(Path(__file__).parent / "news_fetcher.py"), "--symbol", symbol,
                            "--days", "3"], capture_output=True, text=True, timeout=120, cwd=ROOT)
        arts = json.loads(r.stdout).get("articles", [])
        news = [{"published": a.get("published", "")[:16], "source": a.get("source"), "title": a.get("title"),
                 "summary": (a.get("summary") or "")[:300]} for a in arts[:15]]
    except Exception:
        pass

    quarter = {"eps_estimate": _f(row.get("EPS Estimate")), "eps_actual": _f(row.get("Reported EPS")),
               "surprise_pct": _f(row.get("Surprise(%)"))}
    if snap:
        q = (snap.get("revenue") or {}).get("0q", {})
        quarter["revenue_estimate"] = q.get("avg")
        quarter["revenue_estimate_range"] = [q.get("low"), q.get("high")]
        quarter["eps_estimate_range"] = [(snap.get("eps") or {}).get("0q", {}).get(k) for k in ("low", "high")]

    return {
        "symbol": symbol,
        "report_datetime": when.isoformat(),
        "quarter": quarter,
        "price_reaction_pct": FA.earnings_reaction(closes, when),
        "close_before_and_after": [round(float(x), 2) for x in closes[closes.index.normalize() >= when.normalize() - pd.Timedelta(days=4)].iloc[:4]],
        "consensus_revisions_since_snapshot": revisions_since(snap, now) if snap else None,
        "snapshot_found": bool(snap),
        "consensus_now": now,
        "analyst_actions_since_report": since,
        "headlines": news,
        "note": ("Revenue actual and guidance come from the company release; when not in this data, "
                 "take them from the headlines and say where they came from."),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Results-day snapshot and review")
    ap.add_argument("--symbol", required=True)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--snapshot", action="store_true")
    mode.add_argument("--review", action="store_true")
    args = ap.parse_args()
    out = take_snapshot(args.symbol) if args.snapshot else review(args.symbol)
    print(json.dumps(out, indent=2, default=str))
    return 2 if "error" in out else 0


if __name__ == "__main__":
    sys.exit(main())
