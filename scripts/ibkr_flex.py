#!/usr/bin/env python3
"""
IBKR Flex Reconciler

Pulls an Activity Flex statement from the IBKR Flex Web Service and
reconciles the interactive_brokers sleeve of data/portfolio_state.json
against it. Read-only unless --apply is given.

Setup (one time):
    In IBKR Client Portal: Performance & Reports -> Flex Queries.
    1. Create an Activity Flex Query with sections Open Positions
       (symbol, position, costBasisPrice, costBasisMoney, markPrice,
       currency, assetCategory, levelOfDetail), Cash Report
       (currency, endingCash) and Net Asset Value in Base
       (reportDate, total). Period: Last Business Day. Format: XML.
    2. Flex Web Service Configuration -> enable, generate a token.
    3. Put both in config/api_keys.json:
         "ibkr_flex": {"token": "...", "query_id": "..."}
       or set IBKR_FLEX_TOKEN / IBKR_FLEX_QUERY_ID in the environment.

Usage:
    python3 scripts/ibkr_flex.py --reconcile            # report only
    python3 scripts/ibkr_flex.py --reconcile --apply    # fix the IBKR sleeve
    python3 scripts/ibkr_flex.py --reconcile --file statement.xml   # offline

--apply writes only quantity, avg_cost_per_share, total_cost and cash for
the IBKR sleeve (and adds/removes positions to match). It backs up the
state file first and never writes the account number unless
--write-account-id is passed.

Exit codes: 0 ok, 1 error, 2 token expired/invalid (IBKR 1012) or not configured.
"""

import argparse
import json
import os
import re
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from portfolio_manager import PortfolioManager  # noqa: E402

BASE_URL = "https://ndcdyn.interactivebrokers.com/AccountManagement/FlexWebService"
from paths import API_KEYS_FILE as API_KEYS, CACHE_DIR  # noqa: E402

CACHE_FILE = CACHE_DIR / "ibkr_flex_latest.xml"
ACCOUNT = "interactive_brokers"
HEADERS = {"User-Agent": "investment-toolkit/ibkr_flex"}

QTY_TOL = 1e-4
CASH_TOL = 0.01

_TOKEN_RE = re.compile(r"([?&](?:t|q|token)=)[^&\s'\"]+")


def redact(msg) -> str:
    """Remove the Flex token (and reference code) from error text —
    requests embeds the full query string in its exception messages."""
    return _TOKEN_RE.sub(lambda m: m.group(1) + "***", str(msg))


def apply_guard(stmt: Dict, result: Dict, allow_removals: bool) -> Optional[str]:
    """Reasons --apply must not write, or None if it is safe.

    An empty statement (IBKR glitch, wrong query, LOT-only rows) would
    otherwise replace every position — ACN included — with nothing. A
    position disappearing is also refused unless explicitly allowed, so a
    sale is confirmed by a person rather than inferred from one file."""
    if not stmt["positions"] and result["missing_in_ibkr"]:
        return ("statement has no positions but the state file has "
                f"{len(result['missing_in_ibkr'])}; refusing to wipe them")
    if result["missing_in_ibkr"] and not allow_removals:
        syms = ", ".join(m["symbol"] for m in result["missing_in_ibkr"])
        return (f"would remove {syms} (not in the IBKR statement); re-run with "
                "--allow-removals if those positions really were sold or transferred out")
    return None


class TokenError(Exception):
    pass


class NotConfiguredError(TokenError):
    pass


def load_credentials() -> Tuple[str, str]:
    token = os.environ.get("IBKR_FLEX_TOKEN", "")
    query_id = os.environ.get("IBKR_FLEX_QUERY_ID", "")
    if (not token or not query_id) and API_KEYS.exists():
        cfg = json.loads(API_KEYS.read_text(encoding="utf-8")).get("ibkr_flex", {})
        token = token or str(cfg.get("token", ""))
        query_id = query_id or str(cfg.get("query_id", ""))
    if not token or not query_id:
        raise NotConfiguredError("IBKR Flex not configured: add ibkr_flex.token and ibkr_flex.query_id "
                         "to config/api_keys.json (see script header)")
    return token, query_id


def _check_error(root: ET.Element) -> None:
    code = root.findtext("ErrorCode")
    if code:
        msg = root.findtext("ErrorMessage") or ""
        if code in ("1012", "1015"):
            raise TokenError(f"IBKR error {code}: {msg} (token expired or invalid; regenerate it "
                             "in Client Portal -> Flex Web Service Configuration)")
        raise RuntimeError(f"IBKR error {code}: {msg}")


def fetch_statement(token: str, query_id: str) -> str:
    r = requests.get(f"{BASE_URL}/SendRequest", params={"t": token, "q": query_id, "v": "3"},
                     headers=HEADERS, timeout=30)
    r.raise_for_status()
    root = ET.fromstring(r.text)
    if root.findtext("Status") != "Success":
        _check_error(root)
        raise RuntimeError(f"SendRequest failed: {r.text[:300]}")
    ref = root.findtext("ReferenceCode")
    url = root.findtext("Url") or f"{BASE_URL}/GetStatement"

    for attempt in range(10):
        time.sleep(3 if attempt == 0 else 5)
        r = requests.get(url, params={"t": token, "q": ref, "v": "3"}, headers=HEADERS, timeout=60)
        r.raise_for_status()
        root = ET.fromstring(r.text)
        if root.tag == "FlexQueryResponse":
            CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
            CACHE_FILE.write_text(r.text, encoding="utf-8")
            return r.text
        code = root.findtext("ErrorCode")
        if code in ("1019", "1018"):  # statement still generating / too many requests
            continue
        _check_error(root)
        raise RuntimeError(f"GetStatement failed: {r.text[:300]}")
    raise RuntimeError("Statement not ready after ~50s; try again later")


def _f(value: Optional[str]) -> float:
    try:
        return float(value) if value not in (None, "") else 0.0
    except ValueError:
        return 0.0


def parse_statement(xml_text: str) -> Dict:
    root = ET.fromstring(xml_text)
    stmt = root.find(".//FlexStatement")
    if stmt is None:
        raise RuntimeError("No FlexStatement in response")

    positions: Dict[str, Dict] = {}
    for p in stmt.iter("OpenPosition"):
        if p.get("levelOfDetail", "SUMMARY") not in ("SUMMARY", ""):
            continue
        sym = p.get("symbol", "")
        if not sym:
            continue
        cur = positions.setdefault(sym, {"symbol": sym, "quantity": 0.0, "total_cost": 0.0,
                                          "currency": p.get("currency", ""),
                                          "description": p.get("description", ""),
                                          "mark_price": _f(p.get("markPrice"))})
        cur["quantity"] += _f(p.get("position"))
        cur["total_cost"] += _f(p.get("costBasisMoney"))
    for pos in positions.values():
        q = pos["quantity"]
        pos["avg_cost_per_share"] = round(pos["total_cost"] / q, 6) if q else 0.0
        pos["total_cost"] = round(pos["total_cost"], 2)

    cash: Dict[str, float] = {}
    for c in stmt.iter("CashReportCurrency"):
        cur = c.get("currency", "")
        if cur and cur != "BASE_SUMMARY":
            cash[cur] = round(_f(c.get("endingCash")), 2)

    nav_rows = list(stmt.iter("EquitySummaryByReportDateInBase"))
    nav_total = _f(nav_rows[-1].get("total")) if nav_rows else None
    if nav_total is None:
        nav = stmt.find(".//ChangeInNAV")
        nav_total = _f(nav.get("endingValue")) if nav is not None else None

    return {
        "account_alias": stmt.get("accountId", ""),
        "from_date": stmt.get("fromDate", ""),
        "to_date": stmt.get("toDate", ""),
        "when_generated": stmt.get("whenGenerated", ""),
        "positions": positions,
        "cash": cash,
        "nav_total_base": round(nav_total, 2) if nav_total is not None else None,
    }


def reconcile(stmt: Dict, account: Dict) -> Dict:
    state_pos = {p["symbol"]: p for p in account.get("positions", [])}
    ibkr_pos = stmt["positions"]
    drifts: List[Dict] = []

    for sym in sorted(set(state_pos) & set(ibkr_pos)):
        s, i = state_pos[sym], ibkr_pos[sym]
        diffs = {}
        if abs(s.get("quantity", 0) - i["quantity"]) > QTY_TOL:
            diffs["quantity"] = {"state": s.get("quantity"), "ibkr": i["quantity"]}
        if abs(s.get("total_cost", 0) - i["total_cost"]) > max(CASH_TOL, abs(i["total_cost"]) * 0.001):
            diffs["total_cost"] = {"state": s.get("total_cost"), "ibkr": i["total_cost"]}
        if diffs:
            drifts.append({"symbol": sym, **diffs})

    missing_in_state = [{"symbol": s, "quantity": ibkr_pos[s]["quantity"],
                         "total_cost": ibkr_pos[s]["total_cost"]}
                        for s in sorted(set(ibkr_pos) - set(state_pos))]
    missing_in_ibkr = [{"symbol": s, "quantity": state_pos[s].get("quantity")}
                       for s in sorted(set(state_pos) - set(ibkr_pos))]

    acct_cur = account.get("currency", "USD")
    ibkr_cash = stmt["cash"].get(acct_cur, 0.0)
    state_cash = round(account.get("cash", 0.0), 2)
    cash_match = abs(state_cash - ibkr_cash) <= CASH_TOL
    other_cash = {k: v for k, v in stmt["cash"].items() if k != acct_cur and abs(v) > CASH_TOL}

    drift_count = len(drifts) + len(missing_in_state) + len(missing_in_ibkr) + (0 if cash_match else 1)
    return {
        "in_sync": drift_count == 0,
        "drift_count": drift_count,
        "drifts": drifts,
        "missing_in_state": missing_in_state,
        "missing_in_ibkr": missing_in_ibkr,
        "cash": {"currency": acct_cur, "state": state_cash, "ibkr": ibkr_cash, "match": cash_match},
        "untracked_cash_other_currencies": other_cash,
        "nav_total_base": stmt["nav_total_base"],
        "from_date": stmt["from_date"],
        "to_date": stmt["to_date"],
        "account_alias": stmt["account_alias"],
    }


def apply_fix(stmt: Dict, pm: PortfolioManager, write_account_id: bool) -> str:
    backup = pm.portfolio_file.with_name(
        f"portfolio_state.backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
    shutil.copy2(pm.portfolio_file, backup)

    portfolio = pm.read()
    account = portfolio["accounts"].setdefault(ACCOUNT, pm._empty_account(ACCOUNT))
    now = datetime.now().isoformat()
    existing = {p["symbol"]: p for p in account.get("positions", [])}
    new_positions = []
    for sym, i in sorted(stmt["positions"].items()):
        p = existing.get(sym)
        if p is None:
            price = i["mark_price"] or i["avg_cost_per_share"]
            p = {"symbol": sym, "name": i["description"] or sym, "current_price": price,
                 "market_value": 0.0, "unrealized_gain": 0.0, "unrealized_gain_pct": 0.0,
                 "allocation_pct": 0.0}
        p["quantity"] = i["quantity"]
        p["avg_cost_per_share"] = i["avg_cost_per_share"]
        p["total_cost"] = i["total_cost"]
        p["market_value"] = round(p["quantity"] * (p.get("current_price") or 0.0), 2)
        p["last_updated"] = now
        new_positions.append(p)

    account["positions"] = new_positions
    account["cash"] = stmt["cash"].get(account.get("currency", "USD"), 0.0)
    if write_account_id:
        account["account_id"] = stmt["account_alias"]
    pm._recalculate_totals(portfolio)
    pm._write_atomic(portfolio)
    return str(backup)


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile the IBKR sleeve against a Flex statement")
    parser.add_argument("--reconcile", action="store_true", required=True)
    parser.add_argument("--apply", action="store_true", help="Write IBKR figures into the state file")
    parser.add_argument("--file", help="Use a saved Flex XML instead of calling IBKR")
    parser.add_argument("--write-account-id", action="store_true")
    parser.add_argument("--allow-removals", action="store_true",
                        help="Let --apply delete positions missing from the statement")
    parser.add_argument("--portfolio", default=PortfolioManager.DEFAULT_FILE)
    args = parser.parse_args()

    try:
        if args.file:
            xml_text = Path(args.file).read_text(encoding="utf-8")
        else:
            xml_text = fetch_statement(*load_credentials())
        stmt = parse_statement(xml_text)
    except NotConfiguredError as e:
        print(json.dumps({"error": str(e), "not_configured": True, "token_expired": False}, indent=2))
        return 2
    except TokenError as e:
        print(json.dumps({"error": str(e), "not_configured": False, "token_expired": True}, indent=2))
        return 2
    except (requests.RequestException, ET.ParseError, RuntimeError, OSError) as e:
        print(json.dumps({"error": redact(e)}, indent=2))
        return 1

    pm = PortfolioManager(args.portfolio)
    account = pm.read()["accounts"].get(ACCOUNT, {"positions": [], "cash": 0.0, "currency": "USD"})
    result = reconcile(stmt, account)

    blocked = apply_guard(stmt, result, args.allow_removals) if args.apply else None
    if args.apply and blocked:
        result["applied"] = False
        result["apply_blocked"] = blocked
    elif args.apply and not result["in_sync"]:
        result["applied"] = True
        result["backup"] = apply_fix(stmt, pm, args.write_account_id)
        result["after_apply"] = reconcile(stmt, pm.read()["accounts"][ACCOUNT])
    elif args.apply:
        result["applied"] = False
        result["note"] = "already in sync; nothing written"

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
