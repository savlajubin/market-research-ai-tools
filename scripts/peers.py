#!/usr/bin/env python3
"""
Peer valuation comparison.

Puts a stock's valuation and growth next to its peer group (config/peers.json)
so "cheap" or "expensive" is judged against similar companies, not only in
absolute terms.

Usage:
    python3 scripts/peers.py --symbol ACN
    python3 scripts/peers.py --symbol ACN --peers IBM,CTSH,INFY
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import CONFIG_DIR  # noqa: E402

PEERS_FILE = CONFIG_DIR / "peers.json"
METRICS = ("forward_pe", "trailing_pe", "fcf_yield_pct", "revenue_growth_pct",
           "operating_margin_pct", "change_1y_pct")
RATIO_METRICS = ("forward_pe", "trailing_pe")  # compared as % premium; the rest in percentage points


def _pct(v) -> Optional[float]:
    return round(v * 100, 2) if isinstance(v, (int, float)) else None


def _num(v) -> Optional[float]:
    return round(float(v), 2) if isinstance(v, (int, float)) and np.isfinite(v) else None


def fetch_metrics(symbol: str) -> Dict:
    import yfinance as yf
    t = yf.Ticker(symbol)
    info = t.info or {}
    mcap, fcf = info.get("marketCap"), info.get("freeCashflow")
    # ADRs report cash flow in the home currency but price in USD (Wipro: INR
    # cash flow over a USD market cap gave a 488% "yield").
    same_ccy = (info.get("financialCurrency") or info.get("currency")) == info.get("currency")
    change_1y = None
    try:
        h = t.history(period="1y")["Close"].dropna()
        if len(h) > 1:
            change_1y = round((h.iloc[-1] / h.iloc[0] - 1) * 100, 2)
    except Exception:
        pass
    return {
        "symbol": symbol,
        "name": info.get("shortName") or symbol,
        "currency": info.get("currency"),
        "forward_pe": _num(info.get("forwardPE")),
        "trailing_pe": _num(info.get("trailingPE")),
        "fcf_yield_pct": round(fcf / mcap * 100, 2) if fcf and mcap and same_ccy else None,
        "revenue_growth_pct": _pct(info.get("revenueGrowth")),
        "operating_margin_pct": _pct(info.get("operatingMargins")),
        "change_1y_pct": change_1y,
    }


def compare(target: Dict, peers: List[Dict]) -> Dict:
    """Peer medians, and where the target sits: premium/discount to the
    median and its rank (1 = highest value) among target + peers."""
    out = {}
    for m in METRICS:
        vals = [p[m] for p in peers if p.get(m) is not None]
        t = target.get(m)
        if not vals:
            continue
        med = float(np.median(vals))
        everyone = sorted(vals + ([t] if t is not None else []), reverse=True)
        row = {
            "target": t,
            "peer_median": round(med, 2),
            "rank_high_to_low": everyone.index(t) + 1 if t is not None else None,
            "of": len(everyone),
        }
        if t is not None and m in RATIO_METRICS and med:
            row["vs_median_pct"] = round((t / med - 1) * 100, 1)
        elif t is not None:
            row["vs_median_pp"] = round(t - med, 2)
        out[m] = row
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Peer valuation comparison")
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--peers", help="Comma-separated peers (default: config/peers.json)")
    args = ap.parse_args()

    cfg = json.loads(PEERS_FILE.read_text()) if PEERS_FILE.exists() else {}
    group = cfg.get(args.symbol, {})
    peer_syms = [p.strip() for p in args.peers.split(",")] if args.peers else group.get("peers", [])
    if not peer_syms:
        print(json.dumps({"error": f"no peers configured for {args.symbol} in {PEERS_FILE}"}))
        return 2

    target = fetch_metrics(args.symbol)
    peers, failed = [], []
    for p in peer_syms:
        try:
            peers.append(fetch_metrics(p))
        except Exception as e:
            failed.append(f"{p}: {e}")

    print(json.dumps({
        "symbol": args.symbol,
        "group": group.get("group"),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "target": target,
        "peers": peers,
        "failed": failed,
        "comparison": compare(target, peers),
        "note": "Ratios mix currencies and accounting regimes; treat as a rough relative read.",
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
