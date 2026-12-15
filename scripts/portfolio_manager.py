#!/usr/bin/env python3
"""
Portfolio Manager

Reads and updates the portfolio state file. Each broker account holds
positions in its own native currency — ASX/Betashares in AUD, US/IBKR
in USD, NSE-BSE/Zerodha in INR. There is NO cross-currency aggregation:
totals stay per-account and per-currency.

Usage:
    # Read current portfolio
    python3 scripts/portfolio_manager.py --action read

    # Record a buy
    python3 scripts/portfolio_manager.py --action update \\
      --account betashares --symbol VAS.AX \\
      --quantity 100 --price 85.50 --action-type buy

    # Record an Indian trade (INR)
    python3 scripts/portfolio_manager.py --action update \\
      --account zerodha --symbol RELIANCE.NS \\
      --quantity 10 --price 2850.00 --action-type buy

    # Refresh totals + per-account allocations
    python3 scripts/portfolio_manager.py --action allocations
"""

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Dict

# Local import: market registry for default account currency mapping
sys.path.insert(0, str(Path(__file__).parent))
from paths import PORTFOLIO_FILE, project_path  # noqa: E402
from market_registry import market_for_broker  # noqa: E402


class PortfolioManager:
    """Portfolio state manager — per-account, per-currency."""

    SCHEMA_VERSION = "2.0"
    DEFAULT_FILE = str(PORTFOLIO_FILE)

    # Default broker accounts seeded into a fresh portfolio. Ordered.
    _DEFAULT_BROKERS = ["betashares", "interactive_brokers", "zerodha"]

    def __init__(self, portfolio_file: str = DEFAULT_FILE):
        self.portfolio_file = project_path(portfolio_file)
        self.portfolio_file.parent.mkdir(parents=True, exist_ok=True)

    # ── File IO ───────────────────────────────────────────────

    def _empty_account(self, broker: str) -> Dict:
        market = market_for_broker(broker)
        currency = market["currency"] if market else "USD"
        return {
            "account_id": "",
            "currency": currency,
            "cash": 0.0,
            "positions": [],
            "total_market_value": 0.0,
            "total_value": 0.0,
        }

    def _create_empty_portfolio(self) -> Dict:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "last_updated": datetime.now().isoformat(),
            "accounts": {b: self._empty_account(b) for b in self._DEFAULT_BROKERS},
        }

    def read(self) -> Dict:
        if not self.portfolio_file.exists():
            portfolio = self._create_empty_portfolio()
            self._write_atomic(portfolio)
            return portfolio

        try:
            with open(self.portfolio_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError as e:
            print(f"Error: invalid JSON in portfolio file: {e}", file=sys.stderr)
            sys.exit(3)
        except Exception as e:
            print(f"Error reading portfolio file: {e}", file=sys.stderr)
            sys.exit(3)

    def _write_atomic(self, portfolio: Dict) -> None:
        portfolio["last_updated"] = datetime.now().isoformat()

        temp_fd, temp_path = tempfile.mkstemp(
            dir=self.portfolio_file.parent,
            prefix=".portfolio_",
            suffix=".json.tmp",
        )
        try:
            with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
                json.dump(portfolio, f, indent=2, ensure_ascii=False)
            os.replace(temp_path, self.portfolio_file)
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise

    # ── Trade recording ───────────────────────────────────────

    def update(
        self,
        account: str,
        symbol: str,
        quantity: float,
        price: float,
        action_type: str,
    ) -> Dict:
        """Record a buy or sell. All amounts are in the account's currency."""
        portfolio = self.read()

        if account not in portfolio["accounts"]:
            print(f"Error: invalid account '{account}'", file=sys.stderr)
            sys.exit(1)

        account_data = portfolio["accounts"][account]
        trade_value = quantity * price

        # Find existing position
        position = next(
            (p for p in account_data["positions"] if p["symbol"] == symbol),
            None,
        )

        if action_type == "buy":
            if position:
                total_cost = position["total_cost"] + trade_value
                total_quantity = position["quantity"] + quantity
                position.update({
                    "quantity": total_quantity,
                    "avg_cost_per_share": total_cost / total_quantity,
                    "total_cost": total_cost,
                    "current_price": price,
                    "market_value": total_quantity * price,
                    "last_updated": datetime.now().isoformat(),
                })
            else:
                account_data["positions"].append({
                    "symbol": symbol,
                    "name": symbol,
                    "quantity": quantity,
                    "avg_cost_per_share": price,
                    "total_cost": trade_value,
                    "current_price": price,
                    "market_value": trade_value,
                    "unrealized_gain": 0.0,
                    "unrealized_gain_pct": 0.0,
                    "allocation_pct": 0.0,
                    "last_updated": datetime.now().isoformat(),
                })
            account_data["cash"] -= trade_value

        elif action_type == "sell":
            if not position:
                print(f"Error: no position found for {symbol}", file=sys.stderr)
                sys.exit(1)
            if position["quantity"] < quantity:
                print(
                    f"Error: insufficient quantity. Have {position['quantity']}, "
                    f"trying to sell {quantity}",
                    file=sys.stderr,
                )
                sys.exit(1)

            position["quantity"] -= quantity
            position["total_cost"] -= position["avg_cost_per_share"] * quantity
            position["current_price"] = price
            position["market_value"] = position["quantity"] * price
            position["last_updated"] = datetime.now().isoformat()

            if position["quantity"] == 0:
                account_data["positions"].remove(position)

            account_data["cash"] += trade_value

        else:
            print(
                f"Error: invalid action_type '{action_type}' "
                "(must be 'buy' or 'sell')",
                file=sys.stderr,
            )
            sys.exit(1)

        self._recalculate_totals(portfolio)
        self._write_atomic(portfolio)
        return portfolio

    # ── Aggregations (per-account only) ───────────────────────

    def _recalculate_totals(self, portfolio: Dict) -> None:
        """Recalculate per-account totals + per-position allocation% within
        each account. No cross-currency aggregation — each account is
        self-contained in its native currency."""
        for account_data in portfolio["accounts"].values():
            total_market_value = sum(p["market_value"] for p in account_data["positions"])
            account_data["total_market_value"] = round(total_market_value, 2)
            account_data["total_value"] = round(account_data["cash"] + total_market_value, 2)

            for pos in account_data["positions"]:
                pos["unrealized_gain"] = round(pos["market_value"] - pos["total_cost"], 2)
                if pos["total_cost"] > 0:
                    pos["unrealized_gain_pct"] = round(
                        (pos["unrealized_gain"] / pos["total_cost"]) * 100, 2
                    )

            # Allocation % within this account (positions vs cash + positions)
            denom = account_data["total_value"]
            if denom > 0:
                for pos in account_data["positions"]:
                    pos["allocation_pct"] = round(
                        (pos["market_value"] / denom) * 100, 2
                    )

    def get_allocations(self) -> Dict:
        portfolio = self.read()
        self._recalculate_totals(portfolio)
        self._write_atomic(portfolio)
        return portfolio


# ── CLI ───────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Portfolio state manager — per-account, per-currency."
    )
    parser.add_argument(
        "--action",
        required=True,
        choices=["read", "update", "allocations"],
        help="Action to perform",
    )
    parser.add_argument(
        "--portfolio-file",
        default=PortfolioManager.DEFAULT_FILE,
        help="Portfolio state file path",
    )
    parser.add_argument(
        "--account",
        help="Account name: betashares (AUD), interactive_brokers (USD), zerodha (INR)",
    )
    parser.add_argument("--symbol", help="Security symbol")
    parser.add_argument("--quantity", type=float, help="Number of shares/units")
    parser.add_argument("--price", type=float, help="Price per share in account's currency")
    parser.add_argument("--action-type", choices=["buy", "sell"], help="buy or sell")

    args = parser.parse_args()
    pm = PortfolioManager(portfolio_file=args.portfolio_file)

    try:
        if args.action == "read":
            print(json.dumps(pm.read(), indent=2))

        elif args.action == "update":
            required = ["account", "symbol", "quantity", "price", "action_type"]
            missing = [a for a in required if getattr(args, a) is None]
            if missing:
                print(
                    "Error: missing required arguments for update: "
                    + ", ".join(missing),
                    file=sys.stderr,
                )
                sys.exit(1)
            print(json.dumps(
                pm.update(
                    account=args.account,
                    symbol=args.symbol,
                    quantity=args.quantity,
                    price=args.price,
                    action_type=args.action_type,
                ),
                indent=2,
            ))

        elif args.action == "allocations":
            print(json.dumps(pm.get_allocations(), indent=2))

        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    sys.exit(main())
