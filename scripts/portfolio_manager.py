#!/usr/bin/env python3
"""
Portfolio Manager

Manages portfolio state file operations including reading current positions,
updating after trades, and calculating allocations.

Usage:
    # Read current portfolio state
    python scripts/portfolio_manager.py --action read

    # Update position after trade
    python scripts/portfolio_manager.py --action update \
      --account betashares \
      --symbol VAS.AX \
      --quantity 100 \
      --price 85.50 \
      --action-type buy

    # Get current allocations
    python scripts/portfolio_manager.py --action allocations

Requirements: 1.1, 1.2, 1.3, 1.4, 1.6, 10.6
"""

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional


class PortfolioManager:
    """Manages portfolio state file operations"""
    
    SCHEMA_VERSION = "1.0"
    DEFAULT_FILE = "data/portfolio_state.json"
    
    def __init__(self, portfolio_file: str = DEFAULT_FILE):
        """
        Initialize portfolio manager
        
        Args:
            portfolio_file: Path to portfolio state JSON file
        """
        self.portfolio_file = Path(portfolio_file)
        self.portfolio_file.parent.mkdir(parents=True, exist_ok=True)
    
    def _create_empty_portfolio(self) -> Dict:
        """Create empty portfolio structure"""
        return {
            "schema_version": self.SCHEMA_VERSION,
            "last_updated": datetime.now().isoformat(),
            "accounts": {
                "betashares": {
                    "account_id": "",
                    "currency": "AUD",
                    "cash": 0.00,
                    "positions": [],
                    "total_market_value": 0.00,
                    "total_value": 0.00
                },
                "interactive_brokers": {
                    "account_id": "",
                    "currency": "USD",
                    "cash": 0.00,
                    "positions": [],
                    "total_market_value": 0.00,
                    "total_value": 0.00
                }
            },
            "total_value_aud": 0.00,
            "fx_rate_aud_usd": 0.65
        }
    
    def read(self) -> Dict:
        """
        Read portfolio state from file
        
        Returns:
            dict: Portfolio state
        """
        if not self.portfolio_file.exists():
            # Create empty portfolio if file doesn't exist
            portfolio = self._create_empty_portfolio()
            self._write_atomic(portfolio)
            return portfolio
        
        try:
            with open(self.portfolio_file, 'r', encoding='utf-8') as f:
                portfolio = json.load(f)
            return portfolio
        except json.JSONDecodeError as e:
            print(f"Error: Invalid JSON in portfolio file: {e}", file=sys.stderr)
            sys.exit(3)
        except Exception as e:
            print(f"Error reading portfolio file: {e}", file=sys.stderr)
            sys.exit(3)
    
    def _write_atomic(self, portfolio: Dict) -> None:
        """
        Write portfolio state atomically to prevent corruption
        
        Args:
            portfolio: Portfolio state dictionary
        """
        # Update timestamp
        portfolio['last_updated'] = datetime.now().isoformat()
        
        # Write to temporary file first
        temp_fd, temp_path = tempfile.mkstemp(
            dir=self.portfolio_file.parent,
            prefix='.portfolio_',
            suffix='.json.tmp'
        )
        
        try:
            with os.fdopen(temp_fd, 'w', encoding='utf-8') as f:
                json.dump(portfolio, f, indent=2, ensure_ascii=False)
            
            # Atomic rename
            os.replace(temp_path, self.portfolio_file)
        except Exception as e:
            # Clean up temp file on error
            try:
                os.unlink(temp_path)
            except:
                pass
            raise e
    
    def update(
        self,
        account: str,
        symbol: str,
        quantity: float,
        price: float,
        action_type: str
    ) -> Dict:
        """
        Update portfolio after a trade
        
        Args:
            account: Account name (betashares or interactive_brokers)
            symbol: Security symbol
            quantity: Number of shares
            price: Price per share
            action_type: 'buy' or 'sell'
        
        Returns:
            dict: Updated portfolio state
        """
        portfolio = self.read()
        
        if account not in portfolio['accounts']:
            print(f"Error: Invalid account '{account}'", file=sys.stderr)
            sys.exit(1)
        
        account_data = portfolio['accounts'][account]
        currency = account_data['currency']
        
        # Calculate trade value
        trade_value = quantity * price
        
        # Find existing position
        position = None
        for pos in account_data['positions']:
            if pos['symbol'] == symbol:
                position = pos
                break
        
        if action_type == 'buy':
            if position:
                # Update existing position
                total_cost = position['total_cost'] + trade_value
                total_quantity = position['quantity'] + quantity
                position['quantity'] = total_quantity
                position['avg_cost_per_share'] = total_cost / total_quantity
                position['total_cost'] = total_cost
                position['current_price'] = price
                position['market_value'] = total_quantity * price
                position['last_updated'] = datetime.now().isoformat()
            else:
                # Create new position
                position = {
                    'symbol': symbol,
                    'name': symbol,  # Could be enhanced with actual name lookup
                    'quantity': quantity,
                    'avg_cost_per_share': price,
                    'total_cost': trade_value,
                    'current_price': price,
                    'market_value': trade_value,
                    'unrealized_gain': 0.00,
                    'unrealized_gain_pct': 0.00,
                    'allocation_pct': 0.00,
                    'last_updated': datetime.now().isoformat()
                }
                account_data['positions'].append(position)
            
            # Deduct cash
            account_data['cash'] -= trade_value
        
        elif action_type == 'sell':
            if not position:
                print(f"Error: No position found for {symbol}", file=sys.stderr)
                sys.exit(1)
            
            if position['quantity'] < quantity:
                print(f"Error: Insufficient quantity. Have {position['quantity']}, trying to sell {quantity}", file=sys.stderr)
                sys.exit(1)
            
            # Update position
            position['quantity'] -= quantity
            position['total_cost'] -= (position['avg_cost_per_share'] * quantity)
            position['current_price'] = price
            position['market_value'] = position['quantity'] * price
            position['last_updated'] = datetime.now().isoformat()
            
            # Remove position if quantity is zero
            if position['quantity'] == 0:
                account_data['positions'].remove(position)
            
            # Add cash
            account_data['cash'] += trade_value
        
        else:
            print(f"Error: Invalid action_type '{action_type}'. Must be 'buy' or 'sell'", file=sys.stderr)
            sys.exit(1)
        
        # Recalculate account totals
        self._recalculate_totals(portfolio)
        
        # Write atomically
        self._write_atomic(portfolio)
        
        return portfolio
    
    def _recalculate_totals(self, portfolio: Dict) -> None:
        """
        Recalculate all totals and allocations
        
        Args:
            portfolio: Portfolio state dictionary (modified in place)
        """
        # Calculate account totals
        for account_name, account_data in portfolio['accounts'].items():
            total_market_value = sum(pos['market_value'] for pos in account_data['positions'])
            account_data['total_market_value'] = round(total_market_value, 2)
            account_data['total_value'] = round(account_data['cash'] + total_market_value, 2)
            
            # Calculate unrealized gains for each position
            for pos in account_data['positions']:
                pos['unrealized_gain'] = round(pos['market_value'] - pos['total_cost'], 2)
                if pos['total_cost'] > 0:
                    pos['unrealized_gain_pct'] = round(
                        (pos['unrealized_gain'] / pos['total_cost']) * 100, 2
                    )
        
        # Calculate total portfolio value in AUD
        fx_rate = portfolio.get('fx_rate_aud_usd', 0.65)
        betashares_value = portfolio['accounts']['betashares']['total_value']
        ib_value_usd = portfolio['accounts']['interactive_brokers']['total_value']
        ib_value_aud = ib_value_usd / fx_rate if fx_rate > 0 else 0
        
        total_value_aud = betashares_value + ib_value_aud
        portfolio['total_value_aud'] = round(total_value_aud, 2)
        
        # Calculate allocation percentages
        if total_value_aud > 0:
            for account_data in portfolio['accounts'].values():
                for pos in account_data['positions']:
                    # Convert to AUD if needed
                    if account_data['currency'] == 'USD':
                        value_aud = pos['market_value'] / fx_rate if fx_rate > 0 else 0
                    else:
                        value_aud = pos['market_value']
                    
                    pos['allocation_pct'] = round((value_aud / total_value_aud) * 100, 2)
    
    def get_allocations(self) -> Dict:
        """
        Get current portfolio allocations
        
        Returns:
            dict: Portfolio with allocation details
        """
        portfolio = self.read()
        self._recalculate_totals(portfolio)
        self._write_atomic(portfolio)
        return portfolio


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Portfolio state manager for investment toolkit'
    )
    parser.add_argument(
        '--action',
        required=True,
        choices=['read', 'update', 'allocations'],
        help='Action to perform'
    )
    parser.add_argument(
        '--portfolio-file',
        default=PortfolioManager.DEFAULT_FILE,
        help='Portfolio state file path'
    )
    
    # Update action arguments
    parser.add_argument('--account', help='Account name (betashares or interactive_brokers)')
    parser.add_argument('--symbol', help='Security symbol')
    parser.add_argument('--quantity', type=float, help='Number of shares')
    parser.add_argument('--price', type=float, help='Price per share')
    parser.add_argument('--action-type', choices=['buy', 'sell'], help='Buy or sell')
    
    args = parser.parse_args()
    
    # Create portfolio manager
    pm = PortfolioManager(portfolio_file=args.portfolio_file)
    
    try:
        if args.action == 'read':
            portfolio = pm.read()
            print(json.dumps(portfolio, indent=2))
        
        elif args.action == 'update':
            # Validate required arguments
            required = ['account', 'symbol', 'quantity', 'price', 'action_type']
            missing = [arg for arg in required if getattr(args, arg) is None]
            if missing:
                print(f"Error: Missing required arguments for update: {', '.join(missing)}", file=sys.stderr)
                sys.exit(1)
            
            portfolio = pm.update(
                account=args.account,
                symbol=args.symbol,
                quantity=args.quantity,
                price=args.price,
                action_type=args.action_type
            )
            print(json.dumps(portfolio, indent=2))
        
        elif args.action == 'allocations':
            portfolio = pm.get_allocations()
            print(json.dumps(portfolio, indent=2))
        
        return 0
    
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    sys.exit(main())
