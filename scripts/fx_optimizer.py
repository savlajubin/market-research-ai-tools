#!/usr/bin/env python3
"""
FX Optimizer

Analyzes FX conversion timing and costs, comparing current rates to historical
averages to identify favorable conversion opportunities.

Usage:
    # Get current FX rates
    python scripts/fx_optimizer.py --pair AUD/USD

    # Analyze FX opportunity
    python scripts/fx_optimizer.py --pair AUD/USD --analyze

    # Historical comparison
    python scripts/fx_optimizer.py --pair AUD/USD --compare-history --days 30

Requirements: 12.1, 12.2, 12.3, 12.4, 12.5
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List


class FXOptimizer:
    """Analyzes FX conversion timing and costs"""
    
    SCHEMA_VERSION = "1.0"
    HISTORY_FILE = "data/fx_rates_history.json"
    
    def __init__(self, history_file: str = HISTORY_FILE):
        """
        Initialize FX optimizer
        
        Args:
            history_file: Path to FX rates history JSON
        """
        self.history_file = Path(history_file)
        self.history_file.parent.mkdir(parents=True, exist_ok=True)
        self.scripts_dir = Path(__file__).parent
    
    def _load_history(self) -> Dict:
        """Load FX rates history"""
        if not self.history_file.exists():
            return {
                "schema_version": self.SCHEMA_VERSION,
                "pair": "AUD/USD",
                "rates": []
            }
        
        try:
            with open(self.history_file, 'r') as f:
                return json.load(f)
        except:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "pair": "AUD/USD",
                "rates": []
            }
    
    def _save_history(self, history: Dict) -> None:
        """Save FX rates history"""
        with open(self.history_file, 'w') as f:
            json.dump(history, f, indent=2)
    
    def _get_current_rate(self, pair: str) -> Dict:
        """Get current FX rate from market_data.py"""
        try:
            result = subprocess.run(
                ['python3', str(self.scripts_dir / 'market_data.py'), '--fx', pair],
                capture_output=True,
                text=True,
                check=True
            )
            return json.loads(result.stdout)
        except Exception as e:
            return {"error": str(e)}
    
    def _add_to_history(self, rate_data: Dict) -> None:
        """Add current rate to history"""
        history = self._load_history()
        
        # Add new rate
        history['rates'].append({
            'timestamp': datetime.now().isoformat(),
            'rate': rate_data.get('rate'),
            'bid': rate_data.get('bid'),
            'ask': rate_data.get('ask')
        })
        
        # Keep only last 90 days
        cutoff = datetime.now() - timedelta(days=90)
        history['rates'] = [
            r for r in history['rates']
            if datetime.fromisoformat(r['timestamp']) > cutoff
        ]
        
        self._save_history(history)
    
    def _calculate_statistics(self, days: int = 30) -> Dict:
        """Calculate historical statistics"""
        history = self._load_history()
        
        if not history['rates']:
            return {
                'avg': None,
                'min': None,
                'max': None,
                'count': 0
            }
        
        # Filter by days
        cutoff = datetime.now() - timedelta(days=days)
        recent_rates = [
            r['rate'] for r in history['rates']
            if r['rate'] and datetime.fromisoformat(r['timestamp']) > cutoff
        ]
        
        if not recent_rates:
            return {
                'avg': None,
                'min': None,
                'max': None,
                'count': 0
            }
        
        return {
            'avg': round(sum(recent_rates) / len(recent_rates), 4),
            'min': round(min(recent_rates), 4),
            'max': round(max(recent_rates), 4),
            'count': len(recent_rates)
        }
    
    def analyze(self, pair: str, days: int = 30) -> Dict:
        """
        Analyze FX opportunity
        
        Args:
            pair: FX pair (e.g., "AUD/USD")
            days: Number of days for historical comparison
        
        Returns:
            dict: Analysis with opportunity flag
        """
        # Get current rate
        current = self._get_current_rate(pair)
        
        if 'error' in current:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "pair": pair,
                "timestamp": datetime.now().isoformat(),
                "error": current['error']
            }
        
        # Add to history
        self._add_to_history(current)
        
        # Get historical stats
        stats = self._calculate_statistics(days)
        
        # Calculate comparison
        current_rate = current.get('rate', 0)
        avg_rate = stats.get('avg')
        
        if avg_rate and current_rate:
            diff_pct = ((current_rate - avg_rate) / avg_rate) * 100
            
            # Flag opportunity if >2% better than average
            opportunity_flag = abs(diff_pct) > 2.0
            
            if diff_pct > 0:
                recommendation = f"Current rate is {diff_pct:.2f}% above {days}-day average. "
                if opportunity_flag:
                    recommendation += "GOOD time to convert AUD to USD."
                else:
                    recommendation += "Near average, no significant advantage."
            else:
                recommendation = f"Current rate is {abs(diff_pct):.2f}% below {days}-day average. "
                if opportunity_flag:
                    recommendation += "POOR time to convert AUD to USD. Consider waiting."
                else:
                    recommendation += "Near average, no significant disadvantage."
        else:
            diff_pct = 0
            opportunity_flag = False
            recommendation = "Insufficient historical data for comparison."
        
        return {
            "schema_version": self.SCHEMA_VERSION,
            "pair": pair,
            "timestamp": datetime.now().isoformat(),
            "current_rate": {
                "bid": current.get('bid'),
                "ask": current.get('ask'),
                "mid": current.get('rate'),
                "spread_pct": current.get('spread_pct', 0.04)
            },
            "historical_comparison": {
                f"avg_{days}d": avg_rate,
                f"min_{days}d": stats.get('min'),
                f"max_{days}d": stats.get('max'),
                "current_vs_avg_pct": round(diff_pct, 2),
                "data_points": stats.get('count')
            },
            "opportunity_flag": opportunity_flag,
            "recommendation": recommendation
        }


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='FX conversion timing optimizer'
    )
    parser.add_argument(
        '--pair',
        default='AUD/USD',
        help='FX pair (default: AUD/USD)'
    )
    parser.add_argument(
        '--analyze',
        action='store_true',
        help='Analyze FX opportunity'
    )
    parser.add_argument(
        '--compare-history',
        action='store_true',
        help='Compare to historical rates'
    )
    parser.add_argument(
        '--days',
        type=int,
        default=30,
        help='Number of days for historical comparison'
    )
    
    args = parser.parse_args()
    
    optimizer = FXOptimizer()
    
    try:
        if args.analyze or args.compare_history:
            result = optimizer.analyze(args.pair, days=args.days)
        else:
            # Just get current rate
            result = optimizer._get_current_rate(args.pair)
        
        print(json.dumps(result, indent=2))
        
        if 'error' in result:
            sys.exit(2)
        
        return 0
    
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    sys.exit(main())
