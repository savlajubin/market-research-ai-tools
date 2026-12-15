#!/usr/bin/env python3
"""
Initialize Portfolio

Helper to set up the portfolio file with starting cash balances per
broker account. Each account stays in its own currency — no FX
conversion happens here.

Usage:
    python3 scripts/init_portfolio.py \\
        --betashares-cash 50000 \\
        --ib-cash 30000 \\
        --zerodha-cash 200000
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path


def _empty_account(currency: str) -> dict:
    return {
        "account_id": "",
        "currency": currency,
        "cash": 0.0,
        "positions": [],
        "total_market_value": 0.0,
        "total_value": 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Initialize portfolio with cash balances across Betashares "
            "(AUD), Interactive Brokers (USD), and Zerodha (INR). "
            "Each account is independent — no cross-currency aggregation."
        )
    )
    parser.add_argument("--betashares-cash", type=float, default=None,
                        help="Initial AUD cash in Betashares account")
    parser.add_argument("--ib-cash", type=float, default=None,
                        help="Initial USD cash in Interactive Brokers account")
    parser.add_argument("--zerodha-cash", type=float, default=None,
                        help="Initial INR cash in Zerodha account")

    parser.add_argument("--betashares-id", default=None, help="Betashares account ID")
    parser.add_argument("--ib-id", default=None, help="Interactive Brokers account ID")
    parser.add_argument("--zerodha-id", default=None, help="Zerodha account ID")

    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from paths import PORTFOLIO_FILE
    portfolio_file = PORTFOLIO_FILE

    if portfolio_file.exists():
        with open(portfolio_file, "r") as f:
            portfolio = json.load(f)
    else:
        portfolio = {
            "schema_version": "2.0",
            "last_updated": datetime.now().isoformat(),
            "accounts": {},
        }

    accounts = portfolio.setdefault("accounts", {})
    accounts.setdefault("betashares", _empty_account("AUD"))
    accounts.setdefault("interactive_brokers", _empty_account("USD"))
    accounts.setdefault("zerodha", _empty_account("INR"))

    if args.betashares_cash is not None:
        accounts["betashares"]["cash"] = args.betashares_cash
        accounts["betashares"]["total_value"] = args.betashares_cash
    if args.betashares_id is not None:
        accounts["betashares"]["account_id"] = args.betashares_id

    if args.ib_cash is not None:
        accounts["interactive_brokers"]["cash"] = args.ib_cash
        accounts["interactive_brokers"]["total_value"] = args.ib_cash
    if args.ib_id is not None:
        accounts["interactive_brokers"]["account_id"] = args.ib_id

    if args.zerodha_cash is not None:
        accounts["zerodha"]["cash"] = args.zerodha_cash
        accounts["zerodha"]["total_value"] = args.zerodha_cash
    if args.zerodha_id is not None:
        accounts["zerodha"]["account_id"] = args.zerodha_id

    portfolio["last_updated"] = datetime.now().isoformat()

    portfolio_file.parent.mkdir(parents=True, exist_ok=True)
    with open(portfolio_file, "w") as f:
        json.dump(portfolio, f, indent=2)

    print("✅ Portfolio initialized:")
    print(f"   Betashares:          {accounts['betashares']['cash']:>12,.2f} AUD")
    print(f"   Interactive Brokers: {accounts['interactive_brokers']['cash']:>12,.2f} USD")
    print(f"   Zerodha:             {accounts['zerodha']['cash']:>12,.2f} INR")
    return 0


if __name__ == "__main__":
    sys.exit(main())
