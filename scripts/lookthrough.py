#!/usr/bin/env python3
"""
Look-through exposure: what the portfolio actually owns underneath its ETFs.

Each ETF's published top holdings (yfinance; usually the top 10) are scaled
by the AUD value held, funds of funds (diversified multi-asset ETFs) are expanded through the funds
they hold, and direct shares count in full. The result is the biggest
underlying companies across the whole portfolio, and which of them sit in
more than one fund. Only top holdings are published, so `covered_pct` says
how much of the portfolio the look-through actually explains.

Usage:
    python3 scripts/lookthrough.py            # uses data/portfolio_state.json and live prices
"""

import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import PORTFOLIO_FILE  # noqa: E402

MAX_DEPTH = 2


def expand(symbol: str, value: float, holdings: Dict[str, Optional[Dict[str, float]]],
           depth: int = 0, via: str = "") -> List[Dict]:
    """Split `value` of `symbol` into underlying exposures. `holdings` maps a
    fund to {underlying: weight 0-1} or None for a plain stock."""
    h = holdings.get(symbol)
    if not h or depth >= MAX_DEPTH:
        return [{"symbol": symbol, "value_aud": value, "via": via or "direct"}]
    out = []
    for under, w in h.items():
        out.extend(expand(under, value * w, holdings, depth + 1, via or symbol))
    return out


def aggregate(pieces: List[Dict], total: float, top_n: int = 15) -> Dict:
    by = defaultdict(lambda: {"value_aud": 0.0, "via": set()})
    for p in pieces:
        by[p["symbol"]]["value_aud"] += p["value_aud"]
        by[p["symbol"]]["via"].add(p["via"])
    rows = sorted(({"symbol": s, "value_aud": round(v["value_aud"], 2),
                    "weight_pct": round(v["value_aud"] / total * 100, 2) if total else None,
                    "via": sorted(v["via"])} for s, v in by.items()), key=lambda r: -r["value_aud"])
    covered = sum(r["value_aud"] for r in rows)
    return {"top": rows[:top_n],
            "in_two_or_more_funds": [r for r in rows if len([v for v in r["via"] if v != "direct"]) >= 2][:top_n],
            "covered_pct": round(covered / total * 100, 1) if total else None}


def fund_holdings(symbol: str) -> Optional[Dict[str, float]]:
    import yfinance as yf
    try:
        th = yf.Ticker(symbol).funds_data.top_holdings
    except Exception:
        return None
    if th is None or th.empty or "Holding Percent" not in th.columns:
        return None
    return {str(s): float(w) for s, w in th["Holding Percent"].items() if w}


def main() -> int:
    import yfinance as yf
    state = json.loads(PORTFOLIO_FILE.read_text())
    h = yf.Ticker("AUDUSD=X").history(period="5d")["Close"].dropna()
    aud_per = {"AUD": 1.0, "USD": 1 / float(h.iloc[-1])}

    positions, holdings = [], {}
    for acc in state.get("accounts", {}).values():
        rate = aud_per.get(acc.get("currency", "AUD"))
        for p in acc.get("positions", []):
            if (p.get("quantity") or 0) <= 0 or rate is None:
                continue
            px = yf.Ticker(p["symbol"]).history(period="5d")["Close"].dropna()
            if px.empty:
                continue
            positions.append({"symbol": p["symbol"], "value_aud": p["quantity"] * float(px.iloc[-1]) * rate})
            holdings[p["symbol"]] = fund_holdings(p["symbol"]) if p["symbol"].endswith(".AX") else None

    for fund in [s for s, h in holdings.items() if h]:
        for under in holdings[fund]:
            if under.endswith(".AX") and under not in holdings:
                holdings[under] = fund_holdings(under)

    total = sum(p["value_aud"] for p in positions)
    pieces = [x for p in positions for x in expand(p["symbol"], p["value_aud"], holdings)]
    out = {"total_aud": round(total, 2), **aggregate(pieces, total),
           "funds_without_holdings": sorted(p["symbol"] for p in positions
                                            if p["symbol"].endswith(".AX") and not holdings.get(p["symbol"])),
           "note": "Top-10 holdings only; the uncovered remainder is spread across smaller positions."}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
