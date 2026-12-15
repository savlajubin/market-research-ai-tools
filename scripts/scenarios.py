#!/usr/bin/env python3
"""
After-tax scenario comparison for an exit decision.

Takes a set of price scenarios with probabilities (proposed by an analyst,
human or AI) and compares strategies for the lots in data/lots.json:

  sell_now        sell every lot at today's price
  hold            sell every lot on the scenario date at the scenario price
  trim_<p>        sell fraction p now, hold the rest to the scenario date

For each strategy it reports expected AUD proceeds, expected taxable gain
and, when a marginal tax rate is given, expected after-tax proceeds, plus
the worst case and the break-even price for holding.

The arithmetic lives here so the analyst never does it by hand.

Usage:
    python3 scripts/scenarios.py --symbol ACN --scenarios scenarios.json [--marginal-rate 0.47] [--lot-ids ID1,ID2]

scenarios.json:
    {"date": "2027-05-03",
     "scenarios": [{"name": "bull", "probability": 0.25, "price": 290},
                   {"name": "base", "probability": 0.5,  "price": 245},
                   {"name": "bear", "probability": 0.25, "price": 190, "fx": 0.62}],
     "trims": [0.5]}
"""

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lots as L  # noqa: E402


def sell_all(lot_list: List[Dict], price: float, fx: float, on: date, fraction: float = 1.0) -> Dict:
    outs = [L.lot_outcome({**l, "quantity": l["quantity"] * fraction}, price, fx, on) for l in lot_list]
    return {"proceeds_aud": sum(o["proceeds_aud"] for o in outs),
            "taxable_gain_aud": sum(o["taxable_gain_aud"] for o in outs),
            "flags": sorted({o["rules_note"] for o in outs if o.get("rules_note")})}


def after_tax(r: Dict, rate: Optional[float]) -> Optional[float]:
    return None if rate is None else r["proceeds_aud"] - max(r["taxable_gain_aud"], 0) * rate


def compare(lot_list: List[Dict], spot: float, fx_now: float, today: date, horizon: date,
            scenarios: List[Dict], trims: List[float], rate: Optional[float]) -> Dict:
    total_p = sum(s["probability"] for s in scenarios)
    if abs(total_p - 1) > 1e-6:
        raise ValueError(f"probabilities sum to {total_p}, not 1")

    now = sell_all(lot_list, spot, fx_now, today)
    strategies = {"sell_now": {"expected_proceeds_aud": now["proceeds_aud"],
                               "expected_taxable_gain_aud": now["taxable_gain_aud"],
                               "expected_after_tax_aud": after_tax(now, rate),
                               "worst_after_tax_aud": after_tax(now, rate),
                               "worst_proceeds_aud": now["proceeds_aud"], "flags": now["flags"]}}

    def blend(fraction_now: float) -> Dict:
        part_now = sell_all(lot_list, spot, fx_now, today, fraction_now) if fraction_now else None
        rows = []
        for s in scenarios:
            later = sell_all(lot_list, s["price"], s.get("fx", fx_now), horizon, 1 - fraction_now)
            proceeds = later["proceeds_aud"] + (part_now["proceeds_aud"] if part_now else 0)
            taxable = later["taxable_gain_aud"] + (part_now["taxable_gain_aud"] if part_now else 0)
            at = None
            if rate is not None:
                at = after_tax(later, rate) + (after_tax(part_now, rate) if part_now else 0)
            rows.append({"scenario": s["name"], "probability": s["probability"], "price": s["price"],
                         "proceeds_aud": round(proceeds, 2), "taxable_gain_aud": round(taxable, 2),
                         "after_tax_aud": None if at is None else round(at, 2),
                         "flags": later["flags"]})
        exp = lambda k: None if rows[0][k] is None else round(sum(r[k] * r["probability"] for r in rows), 2)  # noqa: E731
        return {"expected_proceeds_aud": exp("proceeds_aud"), "expected_taxable_gain_aud": exp("taxable_gain_aud"),
                "expected_after_tax_aud": exp("after_tax_aud"),
                "worst_proceeds_aud": min(r["proceeds_aud"] for r in rows),
                "worst_after_tax_aud": None if rate is None else min(r["after_tax_aud"] for r in rows),
                "by_scenario": rows, "flags": sorted({f for r in rows for f in r["flags"]})}

    strategies["hold"] = blend(0.0)
    for t in trims:
        strategies[f"trim_{int(t * 100)}pct_now"] = blend(t)

    for k in ("sell_now",):
        strategies[k] = {kk: (round(v, 2) if isinstance(v, float) else v) for kk, v in strategies[k].items()}

    return {
        "spot": spot, "fx_now": fx_now, "today": today.isoformat(), "horizon": horizon.isoformat(),
        "marginal_rate": rate,
        "break_even_hold_price": break_even(lot_list, spot, fx_now, today, horizon, rate),
        "probability_weighted_price": round(sum(s["price"] * s["probability"] for s in scenarios), 2),
        "strategies": strategies,
        "note": ("Taxable gain is an estimate (CGT cost base derived for ESPP lots); after-tax figures apply "
                 "the given marginal rate to the taxable gain only. Not tax or investment advice."),
    }


def break_even(lot_list: List[Dict], spot: float, fx: float, today: date, horizon: date,
               rate: Optional[float]) -> Optional[float]:
    """Price at the horizon (same FX) at which holding matches selling now —
    after tax when a rate is given (the discount can make this below spot),
    otherwise on proceeds."""
    target_now = sell_all(lot_list, spot, fx, today)
    goal = after_tax(target_now, rate) if rate is not None else target_now["proceeds_aud"]
    lo, hi = spot * 0.3, spot * 2.0
    for _ in range(60):
        mid = (lo + hi) / 2
        later = sell_all(lot_list, mid, fx, horizon)
        val = after_tax(later, rate) if rate is not None else later["proceeds_aud"]
        lo, hi = (mid, hi) if val < goal else (lo, mid)
    return round((lo + hi) / 2, 2)


def main() -> int:
    ap = argparse.ArgumentParser(description="After-tax scenario comparison")
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--scenarios", required=True, help="JSON file (see module docstring)")
    ap.add_argument("--marginal-rate", type=float, help="e.g. 0.47 for 45%% + 2%% Medicare; omit for pre-tax only")
    ap.add_argument("--spot", type=float)
    ap.add_argument("--fx", type=float, help="Lot currency per A$1 now")
    ap.add_argument("--lot-ids", help="Comma-separated lot IDs to include (default: all lots for the symbol)")
    args = ap.parse_args()

    cfg = json.loads(Path(args.scenarios).read_text())
    lot_list = [l for l in L.load_lots()["lots"] if l["symbol"] == args.symbol]
    if args.lot_ids:
        wanted = {x.strip() for x in args.lot_ids.split(",")}
        lot_list = [l for l in lot_list if l["id"] in wanted]
    if not lot_list:
        print(json.dumps({"error": f"no lots for {args.symbol}"}))
        return 2
    spot = args.spot or L.live_price(args.symbol)["price"]
    fx = args.fx or L.live_fx(lot_list[0]["currency"])["rate"]
    try:
        out = compare(lot_list, spot, fx, date.today(), date.fromisoformat(cfg["date"]),
                      cfg["scenarios"], cfg.get("trims", []), args.marginal_rate)
    except ValueError as e:
        print(json.dumps({"error": str(e)}))
        return 2
    print(json.dumps({"symbol": args.symbol, "lot_quantity": sum(l["quantity"] for l in lot_list), **out}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
