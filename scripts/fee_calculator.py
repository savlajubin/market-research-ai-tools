#!/usr/bin/env python3
"""
Fee Calculator

Calculates execution costs based on broker fee schedules including
brokerage fees, spread costs, and FX conversion costs.

Usage:
    # Calculate fees for Betashares trade
    python scripts/fee_calculator.py \
      --broker betashares \
      --symbol VAS.AX \
      --quantity 100 \
      --price 86.20

    # Calculate fees for IB trade with FX
    python scripts/fee_calculator.py \
      --broker interactive_brokers \
      --symbol AAPL \
      --quantity 50 \
      --price 185.00 \
      --fx-rate 0.65

Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Dict


class FeeCalculator:
    """Calculates execution costs"""
    
    FEE_SCHEDULES_FILE = "config/fee_schedules.json"
    
    def __init__(self, fee_schedules_file: str = FEE_SCHEDULES_FILE):
        """
        Initialize fee calculator
        
        Args:
            fee_schedules_file: Path to fee schedules JSON
        """
        self.fee_schedules_file = Path(fee_schedules_file)
        self.fee_schedules = self._load_fee_schedules()
    
    def _load_fee_schedules(self) -> Dict:
        """Load fee schedules from config"""
        try:
            with open(self.fee_schedules_file, 'r') as f:
                return json.load(f)
        except Exception as e:
            print(f"Error loading fee schedules: {e}", file=sys.stderr)
            sys.exit(3)
    
    def calculate(
        self,
        broker: str,
        symbol: str,
        quantity: float,
        price: float,
        fx_rate: float = None
    ) -> Dict:
        """
        Calculate execution costs
        
        Args:
            broker: Broker name (betashares or interactive_brokers)
            symbol: Security symbol
            quantity: Number of shares
            price: Price per share
            fx_rate: AUD/USD rate (required for cross-border trades)
        
        Returns:
            dict: Cost breakdown
        """
        if broker not in self.fee_schedules:
            print(f"Error: Unknown broker '{broker}'", file=sys.stderr)
            sys.exit(1)
        
        schedule = self.fee_schedules[broker]
        trade_value = quantity * price
        
        # Determine currency
        if broker == "betashares":
            currency = "AUD"
        else:
            currency = "USD"
        
        # Calculate brokerage fee
        brokerage_fee = self._calculate_brokerage(broker, symbol, quantity, trade_value, schedule)
        
        # Calculate spread cost (estimate)
        spread_cost = self._calculate_spread(trade_value)
        
        # Calculate FX cost if applicable
        fx_cost = 0.0
        if fx_rate and broker == "interactive_brokers":
            # FX spread cost
            fx_spread = schedule.get('fx_spread', 0.0002)
            fx_cost = trade_value * fx_spread
        
        # Total cost
        total_cost = brokerage_fee + spread_cost + fx_cost
        cost_pct = (total_cost / trade_value * 100) if trade_value > 0 else 0
        
        return {
            "schema_version": "1.0",
            "broker": broker,
            "trade_value": round(trade_value, 2),
            "currency": currency,
            "breakdown": {
                "brokerage_fee": round(brokerage_fee, 2),
                "spread_cost": round(spread_cost, 2),
                "fx_cost": round(fx_cost, 2),
                "total_cost": round(total_cost, 2)
            },
            "cost_pct": round(cost_pct, 3)
        }
    
    def _calculate_brokerage(
        self,
        broker: str,
        symbol: str,
        quantity: float,
        trade_value: float,
        schedule: Dict
    ) -> float:
        """Calculate brokerage fee"""
        if broker == "betashares":
            # Betashares Direct offers $0 brokerage on:
            # 1. ALL ASX-listed ETFs
            # 2. ASX 300 constituent shares (450+ shares as of 2026)
            # Source: https://www.betashares.com.au/direct/ (verified 2026-03-10)
            # 
            # IMPLEMENTATION NOTE:
            # Since we don't have real-time access to ASX 300 constituents list,
            # we maintain a list of known zero-brokerage securities (ETFs + major ASX stocks).
            # 
            # For securities not in this list, we conservatively assume $9.90 brokerage.
            # Users should verify on Betashares Direct platform for specific securities.
            
            if not symbol.endswith('.AX'):
                return schedule.get('stock_brokerage', 9.90)
            
            ticker = symbol[:-3].upper()
            
            # Known zero-brokerage securities (ETFs + ASX 300 constituents)
            # This list includes major ETFs and top ASX stocks
            zero_brokerage_securities = {
                # === ETFs (All ASX-listed ETFs have $0 brokerage) ===
                # Vanguard ETFs
                'VAS', 'VGS', 'VTS', 'VAP', 'VGE', 'VDHG', 'VDGR', 'VDBA', 'VDCO',
                'VISM', 'VESG', 'VAF', 'VIF', 'VCF', 'VBND', 'VEU', 'VGAD', 'VGSD',
                # Betashares ETFs
                'A200', 'AAA', 'ASIA', 'ATEC', 'BNKS', 'CRYP', 'DBBF', 'DHHF', 'DRUG',
                'EARN', 'EINC', 'EMKT', 'ETHI', 'FAIR', 'FOOD', 'FUEL', 'GBND', 'GEAR',
                'GGUS', 'GOLD', 'HACK', 'HETH', 'HEUR', 'HGBL', 'HNDQ', 'HJPN', 'HQLT',
                'HVST', 'IIND', 'INCM', 'MNRS', 'MOAT', 'MSTR', 'MXUS', 'NDQ', 'OOO',
                'OZR', 'OZRG', 'OZRF', 'PAXX', 'QLTY', 'QRE', 'QPON', 'RBTZ', 'RARI',
                'SEMI', 'YMAX', 'UMAX', 'ZYAU', 'ZYUS',
                # iShares ETFs
                'IVV', 'IOO', 'IEM', 'IJH', 'IJR', 'IEU', 'IAA', 'IHD', 'IKO', 'ILB',
                'IOZ', 'ISA', 'IVE', 'IVW', 'IXI', 'IXJ',
                # SPDR ETFs
                'STW', 'SFY', 'SYI', 'SPY',
                # VanEck ETFs
                'MVA', 'MVB', 'MVE', 'MVR', 'MVS', 'MVW', 'QUAL',
                # Other ETFs
                'CORE', 'SELF', 'DZZR', 'ESGI', 'ETPMAG', 'ETPMPM', 'FANG', 'GOAT',
                'REIT', 'ROBO', 'TECH', 'WIRE', 'YANK', 'ZOZI',
                
                # === ASX 300 Constituent Shares (Major companies) ===
                # ASX Top 20
                'BHP', 'CBA', 'CSL', 'NAB', 'WBC', 'ANZ', 'WES', 'MQG', 'FMG', 'RIO',
                'WDS', 'GMG', 'WOW', 'TLS', 'TCL', 'COL', 'WTC', 'QBE', 'SCG', 'STO',
                # ASX 21-50
                'RMD', 'ALL', 'AMC', 'AMP', 'APA', 'ASX', 'BEN', 'BXB', 'CAR', 'CPU',
                'DXS', 'EVN', 'IAG', 'IEL', 'ILU', 'JHX', 'LLC', 'MGR', 'MIN', 'NCM',
                'NXT', 'ORG', 'ORI', 'QAN', 'REA', 'RHC', 'S32', 'SEK', 'SGP', 'SHL',
                # ASX 51-100 (sample - add more as needed)
                'A2M', 'ABC', 'AGL', 'ALD', 'ALX', 'ARB', 'AWC', 'AZJ', 'BLD', 'BOQ',
                'BPT', 'BSL', 'BWP', 'CHC', 'CIA', 'CIP', 'CLW', 'CMW', 'CNI', 'COH',
                'CQR', 'CTD', 'CWY', 'DMP', 'DOW', 'DRR', 'EDV', 'ELD', 'EVT', 'FLT',
                'GNC', 'GPT', 'GQG', 'GUD', 'HLS', 'HMC', 'HUB', 'IFL', 'IGO', 'ING',
                'IPL', 'JBH', 'JHG', 'LNK', 'LOV', 'LTR', 'LYC', 'MAH', 'MFG', 'MGX',
                'MND', 'MPL', 'MTS', 'MVF', 'NHF', 'NST', 'NWL', 'ORA', 'OSH', 'OZL',
                'PDL', 'PLS', 'PME', 'PMV', 'PNI', 'PPT', 'PRU', 'PTM', 'RFF', 'RRL',
                'RWC', 'SAR', 'SBM', 'SDF', 'SGM', 'SGR', 'SIQ', 'SKI', 'SLC', 'SOL',
                'SPK', 'SUN', 'SVW', 'TAH', 'TPG', 'TWE', 'URW', 'VCX', 'VEA', 'WHC',
                'WOR', 'WPL', 'XRO', 'Z1P',
            }
            
            if ticker in zero_brokerage_securities:
                return schedule.get('etf_brokerage', 0.0)
            else:
                # Not in known list - assume $9.90 brokerage
                # NOTE: This may be incorrect for:
                # - Newly listed ETFs
                # - ASX 300 constituents not in our list
                # - Stocks added to zero-brokerage list after this code was written
                # Users should verify on Betashares Direct platform
                return schedule.get('stock_brokerage', 9.90)
        
        elif broker == "interactive_brokers":
            # Tiered pricing: $0.005 per share, min $1.00, max 1% of trade value
            per_share = schedule.get('us_stock_per_share', 0.005)
            min_fee = schedule.get('us_stock_min', 1.00)
            max_pct = schedule.get('us_stock_max_pct', 0.01)
            
            fee = quantity * per_share
            fee = max(fee, min_fee)
            fee = min(fee, trade_value * max_pct)
            
            return fee
        
        return 0.0
    
    def _calculate_spread(self, trade_value: float) -> float:
        """Estimate spread cost (typically 0.05% for liquid stocks)"""
        spread_pct = 0.05 / 100  # 0.05%
        return trade_value * spread_pct


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Calculate execution costs'
    )
    parser.add_argument(
        '--broker',
        required=True,
        choices=['betashares', 'interactive_brokers'],
        help='Broker name'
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
        '--price',
        type=float,
        required=True,
        help='Price per share'
    )
    parser.add_argument(
        '--fx-rate',
        type=float,
        help='AUD/USD exchange rate (for cross-border trades)'
    )
    
    args = parser.parse_args()
    
    calculator = FeeCalculator()
    
    try:
        result = calculator.calculate(
            broker=args.broker,
            symbol=args.symbol,
            quantity=args.quantity,
            price=args.price,
            fx_rate=args.fx_rate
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
