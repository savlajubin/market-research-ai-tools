#!/usr/bin/env python3
"""
Betashares Direct Activity Importer

Replays a Betashares Direct activity (transaction history) CSV export to
rebuild the betashares sleeve, and compares it with data/portfolio_state.json.
Report-only unless --apply is given.

Usage:
    # Compare a fresh export against the state file (never writes)
    python3 scripts/betashares_import.py --reconcile --csv ~/Downloads/activity.csv

    # Add only rows dated after the last import (the safe default)
    python3 scripts/betashares_import.py --reconcile --csv activity.csv --apply

    # Override the cutoff (rows strictly after this date are added)
    python3 scripts/betashares_import.py --reconcile --csv activity.csv --apply --since 2026-11-02

    # Replace the whole sleeve with the replay (refused if the export
    # looks truncated, e.g. running cash goes negative)
    python3 scripts/betashares_import.py --reconcile --csv activity.csv --apply --full

    # Reset the sleeve to a holdings snapshot (units per ETF, as shown in
    # Betashares Direct). Use this to re-baseline when the state file is
    # missing holdings or has drifted, since DRP units arrive with no trade.
    python3 scripts/betashares_import.py --reconcile --holdings holdings.csv
    python3 scripts/betashares_import.py --reconcile --holdings holdings.csv --as-of 2026-12-04 --apply

A successful apply in any mode stamps every Betashares position's
last_updated and records last_import_through, so the brief's staleness
check reflects the import.

Why incremental by default: a full replay is only right when the export
covers the account from its first deposit. The Betashares Direct
"transactions" export (columns Effective Date, Activity Type, Gross, Symbol,
Brokerage, Price, Quantity, Details) does, so --full is safe with it. A
shorter export would silently delete real holdings, which is why --full
refuses when the running cash goes negative.

Row handling (matched on the type/description text, case-insensitive):
    Deposit                      -> cash +amount
    Withdrawal                   -> cash -amount
    Buy                          -> units/cost +, cash -amount
    Sell                         -> units -, cost by avg, cash +amount
    Distribution (cash)          -> cash +amount
    Distribution reinvestment/DRP -> units/cost +, cash -amount
    Fee                          -> cash -amount
Betashares books a DRP as a cash Distribution row followed by a
"Distribution reinvestment" row that spends it, so the two net to zero.

Columns are detected by header name, so small format changes still parse.
The detected column map is printed so you can check it.

Exit codes: 0 ok, 1 error, 3 refused (unsafe apply).
"""

import argparse
import csv
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portfolio_manager import PortfolioManager  # noqa: E402

ACCOUNT = "betashares"
QTY_TOL = 1e-4

COLUMNS = {
    "date": ["trade date", "transaction date", "date", "settlement date", "effective date"],
    "type": ["transaction type", "activity type", "type", "activity", "action", "description", "details"],
    "code": ["asx code", "code", "symbol", "ticker", "security code", "security", "investment"],
    "units": ["units", "quantity", "qty", "no. of units", "number of units"],
    "price": ["unit price", "price", "price per unit"],
    "amount": ["net amount", "gross", "amount", "value", "total", "consideration", "net value"],
}
HOLDINGS_COLUMNS = {
    "code": ["asx code", "code", "symbol", "ticker", "security code", "security", "investment"],
    "units": ["units", "units held", "quantity", "qty", "holding", "balance"],
    "cost": ["cost base", "total cost", "cost", "book value", "amount invested"],
    "avg_cost": ["average cost", "avg cost", "average price", "cost per unit", "avg price"],
}
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y", "%Y/%m/%d"]


def detect_columns(headers: List[str]) -> Dict[str, str]:
    return detect_columns_for(headers, COLUMNS)


def detect_columns_for(headers: List[str], spec: Dict[str, List[str]]) -> Dict[str, str]:
    norm = {h: h.strip().lower() for h in headers}
    found: Dict[str, str] = {}
    for key, names in spec.items():
        for name in names:  # exact match first, in priority order
            hit = next((h for h, n in norm.items() if n == name and h not in found.values()), None)
            if hit:
                found[key] = hit
                break
        if key not in found:
            for name in names:
                hit = next((h for h, n in norm.items() if name in n and h not in found.values()), None)
                if hit:
                    found[key] = hit
                    break
    return found


def parse_number(text: str) -> float:
    t = (text or "").strip()
    if not t or t in ("-", "—"):
        return 0.0
    neg = t.startswith("(") and t.endswith(")") or t.startswith("-")
    t = re.sub(r"[^\d.]", "", t)
    v = float(t) if t else 0.0
    return -v if neg else v


def parse_date(text: str) -> Optional[date]:
    t = (text or "").strip()
    for candidate in (t, t.split("T")[0], t.split(" ")[0]):
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None


def classify(type_text: str) -> str:
    t = type_text.lower()
    if "reinvest" in t or "drp" in t:
        return "drp"
    if "withdraw" in t:
        return "withdrawal"
    if "deposit" in t or "transfer in" in t:
        return "deposit"
    if "sell" in t or "sale" in t:
        return "sell"
    if "buy" in t or "purchase" in t:
        return "buy"
    if "distribution" in t or "dividend" in t:
        return "distribution"
    if "fee" in t:
        return "fee"
    return "unknown"


def to_symbol(code: str) -> str:
    c = (code or "").strip().upper()
    m = re.match(r"^([A-Z0-9]{2,6})\b", c)
    c = m.group(1) if m else c
    return c if not c or "." in c else f"{c}.AX"


def load_rows(path: Path, warnings: List[str]) -> (List[Dict], Dict[str, str]):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cols = detect_columns(reader.fieldnames or [])
        missing = [k for k in ("date", "type", "amount") if k not in cols]
        if missing:
            raise ValueError(f"CSV is missing columns for {missing}; headers were {reader.fieldnames}")
        rows = []
        for n, r in enumerate(reader, start=2):
            d = parse_date(r.get(cols["date"], ""))
            if d is None:
                warnings.append(f"line {n}: unreadable date '{r.get(cols['date'])}', skipped")
                continue
            kind = classify(r.get(cols["type"], ""))
            if kind == "unknown":
                warnings.append(f"line {n}: unknown type '{r.get(cols['type'])}', skipped")
                continue
            rows.append({
                "line": n, "date": d, "kind": kind,
                "symbol": to_symbol(r.get(cols.get("code", ""), "")) if "code" in cols else "",
                "units": abs(parse_number(r.get(cols.get("units", ""), ""))) if "units" in cols else 0.0,
                "price": abs(parse_number(r.get(cols.get("price", ""), ""))) if "price" in cols else 0.0,
                "amount": abs(parse_number(r.get(cols["amount"], ""))),
            })
    # Betashares exports newest-first, so within a day a deposit sits below the buys it
    # funded. Restore chronological order within each day before the stable date sort.
    if rows and rows[0]["date"] > rows[-1]["date"]:
        rows.reverse()
    rows.sort(key=lambda x: x["date"])
    return rows, cols


def replay(rows: List[Dict], warnings: List[str]) -> Dict:
    """Apply rows to an empty book. Returns positions, cash and completeness."""
    qty: Dict[str, float] = defaultdict(float)
    cost: Dict[str, float] = defaultdict(float)
    cash = 0.0
    complete = True
    for r in rows:
        k, sym, units = r["kind"], r["symbol"], r["units"]
        amount = r["amount"] or units * r["price"]
        if k in ("buy", "drp", "sell") and (not sym or not units):
            warnings.append(f"line {r['line']}: {k} without symbol/units, skipped")
            continue
        if k == "deposit":
            cash += amount
        elif k in ("withdrawal", "fee"):
            cash -= amount
        elif k == "distribution":
            cash += amount
        elif k in ("buy", "drp"):
            qty[sym] += units
            cost[sym] += amount
            cash -= amount
        elif k == "sell":
            if qty[sym] - units < -QTY_TOL:
                complete = False
                warnings.append(f"line {r['line']}: sells {units} {sym} but replay holds {qty[sym]:.4f}; "
                                "export is probably truncated")
            avg = cost[sym] / qty[sym] if qty[sym] > 0 else 0.0
            qty[sym] -= units
            cost[sym] -= avg * units
            cash += amount
        if cash < -0.01 and complete:
            complete = False
            warnings.append(f"line {r['line']}: running cash balance went to {cash:.2f}; "
                            "export is probably truncated")
    positions = {s: {"quantity": round(q, 6), "total_cost": round(cost[s], 2)}
                 for s, q in qty.items() if q > QTY_TOL}
    return {"positions": positions, "cash": round(cash, 2), "history_looks_complete": complete and bool(rows)}


def compare(rebuilt: Dict, account: Dict) -> Dict:
    state = {p["symbol"]: p for p in account.get("positions", [])}
    diffs = []
    for sym in sorted(set(state) | set(rebuilt["positions"])):
        s_q = state.get(sym, {}).get("quantity", 0.0)
        r_q = rebuilt["positions"].get(sym, {}).get("quantity", 0.0)
        if abs(s_q - r_q) > QTY_TOL:
            diffs.append({"symbol": sym, "state_qty": s_q, "csv_qty": r_q, "delta": round(r_q - s_q, 6)})
    return {"position_diffs": diffs, "cash_state": round(account.get("cash", 0.0), 2),
            "cash_csv": rebuilt["cash"]}


def oldest_update(account: Dict) -> Optional[str]:
    stamps = [p.get("last_updated", "") for p in account.get("positions", []) if p.get("last_updated")]
    return min(stamps)[:10] if stamps else None


def apply_incremental(rows: List[Dict], cutoff: date, pm: PortfolioManager, warnings: List[str]) -> Dict:
    portfolio = pm.read()
    account = portfolio["accounts"].setdefault(ACCOUNT, pm._empty_account(ACCOUNT))
    state = {p["symbol"]: p for p in account["positions"]}

    # Safety: rows on or before the last import are already in the state; a cutoff earlier
    # than that would apply them twice.
    prev = account.get("last_import_through")
    if prev and cutoff.isoformat() < prev:
        raise PermissionError(f"--since {cutoff} is before last_import_through {prev}; rows in between "
                              "are already in the state and would be applied twice")

    # Safety: state minus everything in the CSV up to the cutoff must be >= 0 for every symbol,
    # otherwise the state and the CSV disagree about history and adding rows would compound it.
    upto = replay([r for r in rows if r["date"] <= cutoff], [])
    bad = [s for s, p in upto["positions"].items()
           if state.get(s, {}).get("quantity", 0.0) - p["quantity"] < -QTY_TOL]
    if bad:
        raise PermissionError(f"state holds fewer units than the CSV up to {cutoff} for {bad}; "
                              "check the cutoff (--since) before applying")

    new_rows = [r for r in rows if r["date"] > cutoff]
    # Cash may dip below zero inside the delta (buys funded by existing state cash), so its
    # truncation warnings are meaningless here and are discarded.
    delta = replay(new_rows, [])
    now = datetime.now().isoformat()

    for r in new_rows:
        if r["kind"] not in ("buy", "drp", "sell") or not r["symbol"] or not r["units"]:
            continue
        p = state.get(r["symbol"])
        if p is None:
            p = {"symbol": r["symbol"], "name": r["symbol"], "quantity": 0.0, "avg_cost_per_share": 0.0,
                 "total_cost": 0.0, "current_price": r["price"], "market_value": 0.0,
                 "unrealized_gain": 0.0, "unrealized_gain_pct": 0.0, "allocation_pct": 0.0}
            account["positions"].append(p)
            state[r["symbol"]] = p
        amount = r["amount"] or r["units"] * r["price"]
        if r["kind"] == "sell":
            avg = p["total_cost"] / p["quantity"] if p["quantity"] else 0.0
            p["quantity"] -= r["units"]
            p["total_cost"] -= avg * r["units"]
        else:
            p["quantity"] += r["units"]
            p["total_cost"] += amount
        p["quantity"] = round(p["quantity"], 6)
        p["total_cost"] = round(p["total_cost"], 2)
        p["avg_cost_per_share"] = round(p["total_cost"] / p["quantity"], 6) if p["quantity"] > QTY_TOL else 0.0
        p["market_value"] = round(p["quantity"] * (p.get("current_price") or 0.0), 2)
        p["last_updated"] = now

    account["positions"] = [p for p in account["positions"] if p["quantity"] > QTY_TOL]
    account["cash"] = round(account.get("cash", 0.0) + delta["cash"], 2)
    # Every row up to the CSV's last date is now reflected, so the whole sleeve is current
    # through that date, including positions that had no activity (the brief's staleness
    # check reads per-position last_updated).
    through = max([cutoff] + [r["date"] for r in rows])
    account["last_import_through"] = through.isoformat()
    for p in account["positions"]:
        p["last_updated"] = now
    pm._recalculate_totals(portfolio)
    pm._write_atomic(portfolio)
    return {"rows_applied": len(new_rows), "cash_delta": delta["cash"],
            "last_import_through": account.get("last_import_through")}


def load_holdings(path: Path) -> (Dict[str, Dict], Dict[str, str]):
    """Read a holdings snapshot: one row per ETF with its current units (and cost, if given)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cols = detect_columns_for(reader.fieldnames or [], HOLDINGS_COLUMNS)
        missing = [k for k in ("code", "units") if k not in cols]
        if missing:
            raise ValueError(f"holdings CSV is missing columns for {missing}; headers were {reader.fieldnames}")
        out: Dict[str, Dict] = {}
        for r in reader:
            sym = to_symbol(r.get(cols["code"], ""))
            units = parse_number(r.get(cols["units"], ""))
            if not sym or units <= QTY_TOL:
                continue
            h = out.setdefault(sym, {"quantity": 0.0, "total_cost": None})
            h["quantity"] = round(h["quantity"] + units, 6)
            if "cost" in cols:
                h["total_cost"] = round((h["total_cost"] or 0.0) + abs(parse_number(r.get(cols["cost"], ""))), 2)
            elif "avg_cost" in cols:
                h["total_cost"] = round((h["total_cost"] or 0.0)
                                        + units * abs(parse_number(r.get(cols["avg_cost"], ""))), 2)
    return out, cols


def apply_holdings(holdings: Dict[str, Dict], as_of: str, pm: PortfolioManager, warnings: List[str]) -> Dict:
    """Set the sleeve's units to the snapshot. Cost comes from the snapshot when it has a cost
    column, otherwise the existing cost per unit is kept. New holdings without a cost get
    cost_unknown=True so nobody reports a profit figure off a made-up basis."""
    portfolio = pm.read()
    account = portfolio["accounts"].setdefault(ACCOUNT, pm._empty_account(ACCOUNT))
    old = {p["symbol"]: p for p in account["positions"]}
    now = datetime.now().isoformat()
    positions = []
    for sym, h in sorted(holdings.items()):
        p = old.get(sym, {"symbol": sym, "name": sym, "avg_cost_per_share": 0.0, "current_price": 0.0,
                          "unrealized_gain": 0.0, "unrealized_gain_pct": 0.0, "allocation_pct": 0.0})
        q = h["quantity"]
        if h["total_cost"] is not None:
            total = h["total_cost"]
            p.pop("cost_unknown", None)
        elif sym in old and old[sym].get("avg_cost_per_share") and not old[sym].get("cost_unknown"):
            # DRP units are bought at market, so this understates cost slightly; flagged below.
            total = round(q * old[sym]["avg_cost_per_share"], 2)
            if abs(q - old[sym].get("quantity", 0.0)) > QTY_TOL:
                warnings.append(f"{sym}: units changed with no cost in the snapshot; kept the old "
                                "cost per unit, so its cost basis is approximate")
        else:
            total = 0.0
            p["cost_unknown"] = True
            warnings.append(f"{sym}: new holding with no cost in the snapshot; cost marked unknown")
        p.update({"quantity": q, "total_cost": total,
                  "avg_cost_per_share": round(total / q, 6) if total else 0.0, "last_updated": now})
        p["market_value"] = round(q * (p.get("current_price") or 0.0), 2)
        positions.append(p)
    removed = sorted(set(old) - set(holdings))
    account["positions"] = positions
    account["last_import_through"] = as_of
    pm._recalculate_totals(portfolio)
    pm._write_atomic(portfolio)
    return {"positions_set": len(positions), "removed": removed, "last_import_through": as_of}


def apply_full(rebuilt: Dict, pm: PortfolioManager) -> None:
    portfolio = pm.read()
    account = portfolio["accounts"].setdefault(ACCOUNT, pm._empty_account(ACCOUNT))
    old = {p["symbol"]: p for p in account["positions"]}
    now = datetime.now().isoformat()
    positions = []
    for sym, r in sorted(rebuilt["positions"].items()):
        p = old.get(sym, {"symbol": sym, "name": sym, "current_price": 0.0, "unrealized_gain": 0.0,
                          "unrealized_gain_pct": 0.0, "allocation_pct": 0.0})
        p.update({"quantity": r["quantity"], "total_cost": r["total_cost"],
                  "avg_cost_per_share": round(r["total_cost"] / r["quantity"], 6),
                  "last_updated": now})
        p["market_value"] = round(p["quantity"] * (p.get("current_price") or 0.0), 2)
        positions.append(p)
    account["positions"] = positions
    account["cash"] = rebuilt["cash"]
    if rebuilt.get("last_date"):
        account["last_import_through"] = rebuilt["last_date"]
    pm._recalculate_totals(portfolio)
    pm._write_atomic(portfolio)


def run_holdings(args) -> int:
    warnings: List[str] = []
    as_of = args.as_of or date.today().isoformat()
    try:
        datetime.strptime(as_of, "%Y-%m-%d")
        holdings, cols = load_holdings(Path(args.holdings).expanduser())
    except (OSError, ValueError, csv.Error) as e:
        print(json.dumps({"error": str(e)}, indent=2))
        return 1

    pm = PortfolioManager(args.portfolio)
    account = pm.read()["accounts"].get(ACCOUNT, {"positions": [], "cash": 0.0})
    oldest = oldest_update(account)
    result = {
        "holdings": args.holdings,
        "as_of": as_of,
        "columns_detected": cols,
        "snapshot": holdings,
        "state_oldest_last_updated": oldest,
        "state_age_days": (date.today() - datetime.strptime(oldest, "%Y-%m-%d").date()).days if oldest else None,
        "comparison": compare({"positions": holdings, "cash": account.get("cash", 0.0)}, account),
    }
    if args.apply:
        if not holdings:
            result["refused"] = "snapshot has no holdings; refusing to empty the sleeve"
            print(json.dumps(result, indent=2, default=str))
            return 3
        backup = pm.portfolio_file.with_name(
            f"portfolio_state.backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
        shutil.copy2(pm.portfolio_file, backup)
        result["applied"] = {"mode": "holdings", **apply_holdings(holdings, as_of, pm, warnings)}
        result["backup"] = str(backup)
    result["warnings"] = warnings
    print(json.dumps(result, indent=2, default=str))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a Betashares Direct activity CSV")
    parser.add_argument("--reconcile", action="store_true", required=True)
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", help="Path to the activity (transaction history) export CSV")
    src.add_argument("--holdings", help="Path to a holdings snapshot CSV (code + units, cost optional)")
    parser.add_argument("--as-of", help="Date the holdings snapshot was taken (YYYY-MM-DD, default today)")
    parser.add_argument("--apply", action="store_true", help="Write to the state file")
    parser.add_argument("--since", help="Cutoff date YYYY-MM-DD; only later rows are applied")
    parser.add_argument("--full", action="store_true", help="Replace the sleeve with the full replay")
    parser.add_argument("--portfolio", default=PortfolioManager.DEFAULT_FILE)
    args = parser.parse_args()

    if args.holdings:
        return run_holdings(args)

    warnings: List[str] = []
    try:
        rows, cols = load_rows(Path(args.csv).expanduser(), warnings)
    except (OSError, ValueError, csv.Error) as e:
        print(json.dumps({"error": str(e)}, indent=2))
        return 1

    pm = PortfolioManager(args.portfolio)
    account = pm.read()["accounts"].get(ACCOUNT, {"positions": [], "cash": 0.0})
    rebuilt = replay(rows, warnings)
    rebuilt["last_date"] = rows[-1]["date"].isoformat() if rows else None
    oldest = oldest_update(account)
    result = {
        "csv": args.csv,
        "columns_detected": cols,
        "rows": len(rows),
        "csv_first_date": rows[0]["date"].isoformat() if rows else None,
        "csv_last_date": rows[-1]["date"].isoformat() if rows else None,
        "history_looks_complete": rebuilt["history_looks_complete"],
        "state_oldest_last_updated": oldest,
        "state_last_import_through": account.get("last_import_through"),
        "state_age_days": (date.today() - datetime.strptime(oldest, "%Y-%m-%d").date()).days if oldest else None,
        "rebuilt": rebuilt,
        "comparison": compare(rebuilt, account),
    }

    if args.apply:
        backup = pm.portfolio_file.with_name(
            f"portfolio_state.backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
        try:
            if args.full:
                if not rebuilt["history_looks_complete"]:
                    raise PermissionError("export looks truncated; refusing --full (use the incremental default)")
                shutil.copy2(pm.portfolio_file, backup)
                apply_full(rebuilt, pm)
                result["applied"] = {"mode": "full"}
            else:
                cutoff_s = args.since or account.get("last_import_through")
                if not cutoff_s:
                    raise PermissionError("no cutoff known: pass --since YYYY-MM-DD (date of the last "
                                          "activity already in the state file)")
                cutoff = datetime.strptime(cutoff_s, "%Y-%m-%d").date()
                shutil.copy2(pm.portfolio_file, backup)
                result["applied"] = {"mode": "incremental", "cutoff": cutoff_s,
                                     **apply_incremental(rows, cutoff, pm, warnings)}
            result["backup"] = str(backup)
        except PermissionError as e:
            result["refused"] = str(e)
            result["warnings"] = warnings
            print(json.dumps(result, indent=2, default=str))
            return 3

    result["warnings"] = warnings
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
