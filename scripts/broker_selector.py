#!/usr/bin/env python3
"""
Broker Selector

Determines optimal broker/account for trade execution by comparing
execution costs across Betashares Direct and Interactive Brokers.

Usage:
    # Select broker for a trade
    python scripts/broker_selector.py \
      --symbol VAS.AX \
      --quantity 100 \
      --action buy

    # Compare execution costs
    python scripts/broker_selector.py \
      --symbol AAPL \
      --quantity 50 \
      --action buy \
      --compare

Requirements: 10.1, 10.2, 10.3, 10.4, 10.5
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Dict


class BrokerSelector:
    """Determines optimal broker for trade execution"""
    
    def __init__(self):
        """Initialize broker selector"""
        self.scripts_dir = Path(__file__).parent
    
    def _get_fx_rate(self) -> float:
        """Get current AUD/USD rate"""
        try:
            result = subprocess.run(
                ['python3', str(self.scripts_dir / 'market_data.py'), '--fx', 'AUD/USD', '--use-cache'],
                capture_output=True,
                text=True,
                check=True
            )
            data = json.loads(result.stdout)
            return data.get('rate', 0.65)
        except:
            # Default fallback
            return 0.65
    
    def _calculate_fees(
        self,
        broker: str,
        symbol: str,
        quantity: float,
        price: float,
        fx_rate: float
    ) -> Dict:
        """Calculate fees using fee_calculator.py"""
        try:
            cmd = [
                'python3',
                str(self.scripts_dir / 'fee_calculator.py'),
                '--broker', broker,
                '--symbol', symbol,
                '--quantity', str(quantity),
                '--price', str(price)
            ]
            
            if broker == 'interactive_brokers':
                cmd.extend(['--fx-rate', str(fx_rate)])
            
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=True
            )
            return json.loads(result.stdout)
        except Exception as e:
            print(f"Error calculating fees for {broker}: {e}", file=sys.stderr)
            return None
    
    def select(
        self,
        symbol: str,
        quantity: float,
        action: str,
        compare: bool = False
    ) -> Dict:
        """
        Select optimal broker for trade
        
        Args:
            symbol: Security symbol
            quantity: Number of shares
            action: 'buy' or 'sell'
            compare: Whether to compare both brokers
        
        Returns:
            dict: Broker selection with cost comparison
        """
        # Get current FX rate
        fx_rate = self._get_fx_rate()
        
        # Get current price
        try:
            result = subprocess.run(
                ['python3', str(self.scripts_dir / 'market_data.py'), '--symbol', symbol, '--use-cache'],
                capture_output=True,
                text=True,
                check=True
            )
            market_data = json.loads(result.stdout)
            price = market_data.get('price')
            
            if not price:
                print(f"Error: Could not fetch price for {symbol}", file=sys.stderr)
                sys.exit(2)
        except Exception as e:
            print(f"Error fetching market data: {e}", file=sys.stderr)
            sys.exit(2)
        
        # Default broker selection based on symbol
        is_asx = symbol.endswith('.AX')
        default_broker = 'betashares' if is_asx else 'interactive_brokers'
        
        # Calculate costs for default broker
        default_costs = self._calculate_fees(default_broker, symbol, quantity, price, fx_rate)
        
        if not compare:
            # Just return default broker
            return {
                "schema_version": "1.0",
                "symbol": symbol,
                "quantity": quantity,
                "action": action,
                "recommended_broker": default_broker,
                "execution_costs": {
                    default_broker: default_costs['breakdown'] if default_costs else {}
                },
                "rationale": f"Default broker for {'ASX' if is_asx else 'US'} securities"
            }
        
        # Compare both brokers
        alt_broker = 'interactive_brokers' if default_broker == 'betashares' else 'betashares'
        alt_costs = self._calculate_fees(alt_broker, symbol, quantity, price, fx_rate)
        
        if not default_costs or not alt_costs:
            return {
                "schema_version": "1.0",
                "symbol": symbol,
                "quantity": quantity,
                "action": action,
                "recommended_broker": default_broker,
                "error": "Could not calculate costs for comparison"
            }
        
        # Compare total costs
        default_total = default_costs['breakdown']['total_cost']
        alt_total = alt_costs['breakdown']['total_cost']
        
        # Convert to same currency for comparison (AUD)
        if default_broker == 'interactive_brokers':
            default_total_aud = default_total / fx_rate if fx_rate > 0 else default_total
        else:
            default_total_aud = default_total
        
        if alt_broker == 'interactive_brokers':
            alt_total_aud = alt_total / fx_rate if fx_rate > 0 else alt_total
        else:
            alt_total_aud = alt_total
        
        # Select lower cost option (if difference > 0.5%)
        cost_diff_pct = abs(default_total_aud - alt_total_aud) / min(default_total_aud, alt_total_aud) * 100
        
        if cost_diff_pct > 0.5:
            recommended = default_broker if default_total_aud < alt_total_aud else alt_broker
            rationale = f"Lower execution cost by ${abs(default_total_aud - alt_total_aud):.2f} AUD ({cost_diff_pct:.1f}%)"
        else:
            recommended = default_broker
            rationale = f"Cost difference minimal ({cost_diff_pct:.1f}%), using default broker"
        
        return {
            "schema_version": "1.0",
            "symbol": symbol,
            "quantity": quantity,
            "action": action,
            "recommended_broker": recommended,
            "execution_costs": {
                "betashares": default_costs['breakdown'] if default_broker == 'betashares' else alt_costs['breakdown'],
                "interactive_brokers": default_costs['breakdown'] if default_broker == 'interactive_brokers' else alt_costs['breakdown']
            },
            "rationale": rationale,
            "fx_rate_aud_usd": fx_rate
        }


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Select optimal broker for trade execution'
    )
    parser.add_argument(
        '--symbol',
        required=True,
        help='Security symbol'
    )
    parser.add_argument(
        '--quantity',
        type=float,
        required=True,
        help='Number of shares'
    )
    parser.add_argument(
        '--action',
        required=True,
        choices=['buy', 'sell'],
        help='Trade action'
    )
    parser.add_argument(
        '--compare',
        action='store_true',
        help='Compare execution costs across both brokers'
    )
    
    args = parser.parse_args()
    
    selector = BrokerSelector()
    
    try:
        result = selector.select(
            symbol=args.symbol,
            quantity=args.quantity,
            action=args.action,
            compare=args.compare
        )
        print(json.dumps(result, indent=2))
        return 0
    
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    sys.exit(main())
