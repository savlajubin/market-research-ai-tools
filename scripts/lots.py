#!/usr/bin/env python3
"""
Tax-aware lot ledger.

Holds each purchase lot (acquisition date, quantity, broker cost, CGT cost
base, FX at acquisition) in data/lots.json and works out, per lot and in
AUD, what a sale would realise:

  - capital gain  = proceeds in AUD at the sale-date rate
                    - CGT cost base in AUD at the acquisition-date rate
  - 50% discount  when the lot has been held at least 12 months
                    (acquisition and sale days not counted)
  - taxable gain  = the discounted gain (losses are not discounted)

These are estimates for planning, not tax advice. Marginal rate is not
applied, so the output is the taxable gain, not tax payable.

ESPP lots: the CGT cost base is the market value on the purchase date, not
the discounted price paid (the discount is taxed as income when bought).

Usage:
    python3 scripts/lots.py --list
    python3 scripts/lots.py --report --symbol ACN
    python3 scripts/lots.py --report --symbol ACN --prices 220,246.56 --sale-dates 2026-12-15,2027-05-03
    python3 scripts/lots.py --add --symbol ACN --id LOT1 --acquired 2027-05-01 --quantity 20 \\
        --purchase-price 200 --cgt-cost 235.29 --account interactive_brokers --source ESPP
"""

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from paths import DATA_DIR, PORTFOLIO_FILE  # noqa: E402

LOTS_FILE = DATA_DIR / "lots.json"
DISCOUNT = 0.5
# Per the user's ESPP guide: from this date the 50% discount is replaced by
# indexation plus a minimum rate; gains accrued before it keep the discount.
CGT_REFORM_DATE = date(2027, 7, 1)


# ── Rules (pure) ─────────────────────────────────────────────────

def discount_eligible_from(acquired: date) -> date:
    """First sale date that clears 'held at least 12 months', excluding
    the acquisition day and the sale day."""
    try:
        anniversary = acquired.replace(year=acquired.year + 1)
    except ValueError:  # 29 Feb
        anniversary = acquired.replace(year=acquired.year + 1, day=28)
    return anniversary + timedelta(days=1)


def lot_outcome(lot: Dict, sale_price: float, fx_sale: float, sale_date: date) -> Dict:
    """One lot sold at `sale_price` (lot currency) on `sale_date`.
    FX rates are quoted as units of lot currency per A$1."""
    qty = lot["quantity"]
    fx_acq = lot["fx_at_acquisition"]
    cost_base_aud = qty * lot["cgt_cost_per_share"] / fx_acq
    proceeds_aud = qty * sale_price / fx_sale
    gain = proceeds_aud - cost_base_aud
    eligible_from = discount_eligible_from(date.fromisoformat(lot["acquired"]))
    eligible = sale_date >= eligible_from
    taxable = gain * DISCOUNT if (gain > 0 and eligible) else gain
    broker_profit_ccy = qty * (sale_price - lot["purchase_price"])
    out = {
        "id": lot["id"],
        "quantity": qty,
        "acquired": lot["acquired"],
        "cost_base_aud": round(cost_base_aud, 2),
        "proceeds_aud": round(proceeds_aud, 2),
        "capital_gain_aud": round(gain, 2),
        "discount_eligible_from": eligible_from.isoformat(),
        "discount_applies": eligible and gain > 0,
        "taxable_gain_aud": round(taxable, 2),
        "broker_profit": round(broker_profit_ccy, 2),
        "broker_profit_currency": lot["currency"],
    }
    if sale_date >= CGT_REFORM_DATE:
        out["rules_note"] = ("sale after 2027-07-01: the 50% discount is replaced for gains "
                             "accrued after that date — estimate not reliable, ask a tax agent")
    return out


def summarise(outcomes: List[Dict]) -> Dict:
    keys = ("quantity", "cost_base_aud", "proceeds_aud", "capital_gain_aud",
            "taxable_gain_aud", "broker_profit")
    return {k: round(sum(o[k] for o in outcomes), 2) for k in keys}


# ── Storage ──────────────────────────────────────────────────────

def load_lots(path: Path = LOTS_FILE) -> Dict:
    if not path.exists():
        return {"schema_version": "1.0", "lots": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_lots(data: Dict, path: Path = LOTS_FILE) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def held_quantity(symbol: str) -> Optional[float]:
    try:
        state = json.loads(PORTFOLIO_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return sum(p.get("quantity", 0) for a in state.get("accounts", {}).values()
               for p in a.get("positions", []) if p.get("symbol") == symbol)


# ── Live inputs ──────────────────────────────────────────────────

def live_price(symbol: str) -> Dict:
    import yfinance as yf
    h = yf.Ticker(symbol).history(period="5d")["Close"].dropna()
    return {"price": round(float(h.iloc[-1]), 2), "as_of_date": h.index[-1].strftime("%Y-%m-%d")}


def live_fx(currency: str) -> Dict:
    """Units of `currency` per A$1, latest."""
    if currency == "AUD":
        return {"rate": 1.0, "as_of": None}
    import yfinance as yf
    h = yf.Ticker(f"AUD{currency}=X").history(period="5d", interval="1h")["Close"].dropna()
    if h.empty:
        h = yf.Ticker(f"AUD{currency}=X").history(period="5d")["Close"].dropna()
    return {"rate": round(float(h.iloc[-1]), 4), "as_of": h.index[-1].isoformat()}


def acquisition_fx(currency: str, acquired: str) -> Dict:
    if currency == "AUD":
        return {"value": 1.0, "date": acquired, "source": "AUD lot"}
    if currency != "USD":
        raise ValueError(f"no historical FX source for {currency}; pass --fx-at-acquisition")
    from rba_data import RBAFetcher
    fx = RBAFetcher().aud_usd_on(acquired)
    if not fx:
        raise ValueError(f"RBA has no AUD/USD rate on or before {acquired}")
    return fx


# ── Report ───────────────────────────────────────────────────────

def report(symbol: str, prices: Optional[List[float]], sale_dates: Optional[List[date]],
           data: Optional[Dict] = None, spot: Optional[Dict] = None, fx: Optional[Dict] = None,
           held: Optional[float] = None, today: Optional[date] = None) -> Dict:
    data = data or load_lots()
    lots = [l for l in data["lots"] if l["symbol"] == symbol]
    if not lots:
        return {"symbol": symbol, "error": f"no lots recorded for {symbol} in {LOTS_FILE}"}
    today = today or date.today()
    currency = lots[0]["currency"]
    spot = spot or live_price(symbol)
    fx = fx or live_fx(currency)
    prices = prices or [spot["price"]]
    eligible_dates = sorted({discount_eligible_from(date.fromisoformat(l["acquired"])) for l in lots})
    all_eligible = eligible_dates[-1]
    sale_dates = sale_dates or sorted({today, *eligible_dates})

    scenarios = []
    for d in sale_dates:
        for p in prices:
            outs = [lot_outcome(l, p, fx["rate"], d) for l in lots]
            scenarios.append({"sale_date": d.isoformat(), "sale_price": p,
                              "totals": summarise(outs), "lots": outs})

    lot_qty = sum(l["quantity"] for l in lots)
    held = held_quantity(symbol) if held is None else held
    out = {
        "symbol": symbol,
        "currency": currency,
        "spot": spot,
        "fx_now": {"pair": f"AUD/{currency}", **fx},
        "fx_note": "Capital gains use the RBA rate on the acquisition date for cost and the current rate for proceeds.",
        "lots": [{k: l[k] for k in ("id", "acquired", "quantity", "purchase_price", "cgt_cost_per_share",
                                    "fx_at_acquisition", "source") if k in l} for l in lots],
        "lot_quantity": lot_qty,
        "held_quantity_in_state": held,
        "discount_eligible_dates": [d.isoformat() for d in eligible_dates],
        "all_lots_discount_eligible_from": all_eligible.isoformat(),
        "days_until_all_eligible": max(0, (all_eligible - today).days),
        "cgt_reform_date": CGT_REFORM_DATE.isoformat(),
        "scenarios": scenarios,
        "disclaimer": "Estimate of taxable capital gain, not tax payable or advice. Confirm with a registered tax agent.",
    }
    if held is not None and abs(held - lot_qty) > 1e-6:
        out["quantity_mismatch"] = (f"lots total {lot_qty} but the state file holds {held} — "
                                    "a lot may be in transit, sold, or missing from the ledger")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Tax-aware lot ledger")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--report", action="store_true")
    mode.add_argument("--add", action="store_true")
    ap.add_argument("--symbol")
    ap.add_argument("--prices", help="Comma-separated sale prices (default: current price)")
    ap.add_argument("--sale-dates", help="Comma-separated YYYY-MM-DD (default: today and each lot's discount date)")
    ap.add_argument("--id")
    ap.add_argument("--acquired")
    ap.add_argument("--quantity", type=float)
    ap.add_argument("--purchase-price", type=float, help="Price paid per share (broker cost)")
    ap.add_argument("--cgt-cost", type=float, help="CGT cost base per share (ESPP: market value on purchase date)")
    ap.add_argument("--currency", default="USD")
    ap.add_argument("--account", default="interactive_brokers")
    ap.add_argument("--source", default="purchase")
    ap.add_argument("--fx-at-acquisition", type=float, help="Units of currency per A$1; default RBA rate")
    ap.add_argument("--note", default="")
    args = ap.parse_args()

    if args.list:
        print(json.dumps(load_lots(), indent=2))
        return 0

    if args.add:
        need = ("symbol", "id", "acquired", "quantity", "purchase_price")
        missing = [n for n in need if getattr(args, n) in (None, "")]
        if missing:
            print(json.dumps({"error": f"--add needs {missing}"}))
            return 1
        data = load_lots()
        if any(l["id"] == args.id for l in data["lots"]):
            print(json.dumps({"error": f"lot {args.id} already exists"}))
            return 1
        if args.fx_at_acquisition:
            fx = {"value": args.fx_at_acquisition, "date": args.acquired, "source": "given"}
        else:
            fx = acquisition_fx(args.currency, args.acquired)
        lot = {
            "id": args.id, "symbol": args.symbol, "account": args.account, "source": args.source,
            "acquired": args.acquired, "quantity": args.quantity, "currency": args.currency,
            "purchase_price": args.purchase_price,
            "cgt_cost_per_share": args.cgt_cost if args.cgt_cost is not None else args.purchase_price,
            "fx_at_acquisition": fx["value"], "fx_source": f"{fx['source']} ({fx['date']})",
            "note": args.note, "added": datetime.now().isoformat(timespec="seconds"),
        }
        data["lots"].append(lot)
        save_lots(data)
        print(json.dumps({"added": lot}, indent=2))
        return 0

    if not args.symbol:
        print(json.dumps({"error": "--report needs --symbol"}))
        return 1
    prices = [float(x) for x in args.prices.split(",")] if args.prices else None
    dates = [date.fromisoformat(x) for x in args.sale_dates.split(",")] if args.sale_dates else None
    result = report(args.symbol, prices, dates)
    print(json.dumps(result, indent=2))
    return 2 if "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
