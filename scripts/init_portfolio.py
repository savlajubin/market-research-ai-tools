#!/usr/bin/env python3
"""
Initialize Portfolio

Helper script to set up initial portfolio with cash balances.

Usage:
    python scripts/init_portfolio.py --betashares-cash 50000 --ib-cash 30000
"""

import argparse
import json
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description='Initialize portfolio with cash balances')
    parser.add_argument('--betashares-cash', type=float, default=0, help='Initial AUD cash in Betashares account')
    parser.add_argument('--ib-cash', type=float, default=0, help='Initial USD cash in Interactive Brokers account')
    parser.add_argument('--betashares-id', default='', help='Betashares account ID')
    parser.add_argument('--ib-id', default='', help='Interactive Brokers account ID')
    parser.add_argument('--fx-rate', type=float, default=0.65, help='AUD/USD exchange rate')
    
    args = parser.parse_args()
    
    portfolio_file = Path('data/portfolio_state.json')
    
    # Read existing or create new
    if portfolio_file.exists():
        with open(portfolio_file, 'r') as f:
            portfolio = json.load(f)
    else:
        from datetime import datetime
        portfolio = {
            "schema_version": "1.0",
            "last_updated": datetime.now().isoformat(),
            "accounts": {
                "betashares": {
                    "account_id": "",
                    "currency": "AUD",
                    "cash": 0.0,
                    "positions": [],
                    "total_market_value": 0.0,
                    "total_value": 0.0
                },
                "interactive_brokers": {
                    "account_id": "",
                    "currency": "USD",
                    "cash": 0.0,
                    "positions": [],
                    "total_market_value": 0.0,
                    "total_value": 0.0
                }
            },
            "total_value_aud": 0.0,
            "fx_rate_aud_usd": 0.65
        }
    
    # Update cash and account IDs
    portfolio['accounts']['betashares']['cash'] = args.betashares_cash
    portfolio['accounts']['betashares']['account_id'] = args.betashares_id
    portfolio['accounts']['betashares']['total_value'] = args.betashares_cash
    
    portfolio['accounts']['interactive_brokers']['cash'] = args.ib_cash
    portfolio['accounts']['interactive_brokers']['account_id'] = args.ib_id
    portfolio['accounts']['interactive_brokers']['total_value'] = args.ib_cash
    
    portfolio['fx_rate_aud_usd'] = args.fx_rate
    
    # Calculate total in AUD
    ib_value_aud = args.ib_cash / args.fx_rate if args.fx_rate > 0 else 0
    portfolio['total_value_aud'] = round(args.betashares_cash + ib_value_aud, 2)
    
    # Write
    portfolio_file.parent.mkdir(parents=True, exist_ok=True)
    with open(portfolio_file, 'w') as f:
        json.dump(portfolio, f, indent=2)
    
    print(f"✅ Portfolio initialized:")
    print(f"   Betashares: ${args.betashares_cash:,.2f} AUD")
    print(f"   Interactive Brokers: ${args.ib_cash:,.2f} USD")
    print(f"   Total: ${portfolio['total_value_aud']:,.2f} AUD")
    
    return 0


if __name__ == '__main__':
    sys.exit(main())
