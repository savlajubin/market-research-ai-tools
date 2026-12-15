#!/usr/bin/env python3
"""
Decision log: what was decided, why, at what price, and when to look back.

Each entry is one line of data/decision_log.jsonl (private, not in git).
Recording the reasoning at the time — and reviewing it later against what
actually happened — is what turns a run of decisions into feedback.

Usage:
    python3 scripts/decision_log.py --add --symbol ACN --action hold \\
        --rationale "Results beat; waiting for the CGT discount date" \\
        --expected "Above $240 by May" --review-on 2027-05-03
    python3 scripts/decision_log.py --list
    python3 scripts/decision_log.py --due
    python3 scripts/decision_log.py --review            # every entry vs today's price
    python3 scripts/decision_log.py --close ID --outcome "Sold at $252 on 2027-05-04"
"""

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from brief_calcs import decisions_due, pct_change  # noqa: E402
from paths import DATA_DIR  # noqa: E402

LOG_FILE = DATA_DIR / "decision_log.jsonl"
ACTIONS = ("buy", "sell", "trim", "hold", "transfer", "set-level", "rule", "other")


def load(path: Path = LOG_FILE) -> List[Dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def save(entries: List[Dict], path: Path = LOG_FILE) -> None:
    tmp = path.with_suffix(".jsonl.tmp")
    tmp.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    tmp.replace(path)


def close_on(symbol: str, on: str) -> Optional[float]:
    import yfinance as yf
    import pandas as pd
    h = yf.Ticker(symbol).history(start=(pd.Timestamp(on) - pd.Timedelta(days=7)).strftime("%Y-%m-%d"),
                                  end=(pd.Timestamp(on) + pd.Timedelta(days=1)).strftime("%Y-%m-%d"))["Close"].dropna()
    return round(float(h.iloc[-1]), 2) if not h.empty else None


def review_entry(e: Dict, price_now: Optional[float], today: date) -> Dict:
    out = {"id": e["id"], "date": e["date"], "symbol": e.get("symbol"), "action": e["action"],
           "rationale": e.get("rationale"), "expected": e.get("expected"),
           "price_then": e.get("price"), "price_now": price_now,
           "days_since": (today - date.fromisoformat(e["date"])).days}
    if e.get("price") and price_now:
        out["change_since_pct"] = pct_change(e["price"], price_now)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Decision log")
    mode = ap.add_mutually_exclusive_group(required=True)
    for m in ("add", "list", "due", "review"):
        mode.add_argument(f"--{m}", action="store_true")
    mode.add_argument("--close", metavar="ID")
    ap.add_argument("--symbol")
    ap.add_argument("--action", choices=ACTIONS)
    ap.add_argument("--rationale", default="")
    ap.add_argument("--expected", default="", help="What you expect to happen, so it can be checked later")
    ap.add_argument("--review-on", help="YYYY-MM-DD to look back at this decision")
    ap.add_argument("--date", help="Decision date (default today)")
    ap.add_argument("--price", type=float, help="Price at the decision (default: that day's close)")
    ap.add_argument("--outcome", default="")
    ap.add_argument("--source", default="user")
    args = ap.parse_args()
    today = date.today()
    entries = load()

    if args.add:
        if not args.action:
            print(json.dumps({"error": "--add needs --action"}))
            return 1
        on = args.date or today.isoformat()
        price = args.price if args.price is not None else (close_on(args.symbol, on) if args.symbol else None)
        e = {"id": f"{on}-{len(entries) + 1:03d}", "date": on, "symbol": args.symbol, "action": args.action,
             "price": price, "rationale": args.rationale, "expected": args.expected,
             "review_on": args.review_on, "source": args.source,
             "logged": datetime.now().isoformat(timespec="seconds")}
        entries.append(e)
        save(entries)
        print(json.dumps({"added": e}, indent=2))
        return 0

    if args.close:
        hit = [e for e in entries if e["id"] == args.close]
        if not hit:
            print(json.dumps({"error": f"no entry {args.close}"}))
            return 1
        hit[0].update({"reviewed": today.isoformat(), "outcome": args.outcome})
        save(entries)
        print(json.dumps({"closed": hit[0]}, indent=2))
        return 0

    if args.list:
        print(json.dumps(entries, indent=2))
        return 0

    chosen = decisions_due(entries, today) if args.due else entries
    prices: Dict[str, Optional[float]] = {}
    out = []
    for e in chosen:
        s = e.get("symbol")
        if s and s not in prices:
            prices[s] = close_on(s, today.isoformat())
        out.append(review_entry(e, prices.get(s), today))
    print(json.dumps({"today": today.isoformat(), "entries": out}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
