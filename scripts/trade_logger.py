#!/usr/bin/env python3
"""
Trade Logger

Logs executed trades to monthly Markdown files with complete details.

Usage:
    python scripts/trade_logger.py \
      --action buy \
      --symbol VAS.AX \
      --quantity 100 \
      --price 86.20 \
      --account betashares \
      --rationale "Increasing Australian equity exposure" \
      --execution-cost 2.00

Requirements: 3.1, 3.2, 3.3, 3.4, 3.5
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

# Local import: market registry for broker-aware currency / display
sys.path.insert(0, str(Path(__file__).parent))
from paths import LOGS_DIR as LOGS_ROOT, project_path  # noqa: E402
from market_registry import market_for_broker  # noqa: E402


# Display names for the trade log header. Keys are broker identifiers
# from market_registry.MARKETS. Add new brokers here as they appear.
_BROKER_DISPLAY = {
    "betashares":          "Betashares Direct",
    "interactive_brokers": "Interactive Brokers",
    "zerodha":             "Zerodha",
}


def _broker_currency(account: str) -> str:
    """Resolve a broker key to its native currency via the registry."""
    market = market_for_broker(account)
    if market:
        return market["currency"]
    # Fallback for unknown brokers — log entry will still be readable
    return "USD"


def _broker_display(account: str) -> str:
    """Human-readable name for log entries."""
    return _BROKER_DISPLAY.get(account, account.replace("_", " ").title())


class TradeLogger:
    """Logs trades to monthly Markdown files"""
    
    LOGS_DIR = str(LOGS_ROOT / "trades")
    
    def __init__(self, logs_dir: str = LOGS_DIR):
        """
        Initialize trade logger
        
        Args:
            logs_dir: Directory for trade logs
        """
        self.logs_dir = project_path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
    
    def _get_log_file(self, date: Optional[datetime] = None) -> Path:
        """Get log file for given date (defaults to today)"""
        if date is None:
            date = datetime.now()
        
        month_str = date.strftime('%Y-%m')
        return self.logs_dir / f"{month_str}.md"
    
    def _ensure_log_file(self, log_file: Path) -> None:
        """Ensure log file exists with header"""
        if not log_file.exists():
            month_name = datetime.strptime(log_file.stem, '%Y-%m').strftime('%B %Y')
            with open(log_file, 'w', encoding='utf-8') as f:
                f.write(f"# Trade Log - {month_name}\n\n")
    
    def log_trade(
        self,
        action: str,
        symbol: str,
        quantity: float,
        price: float,
        account: str,
        rationale: str,
        execution_cost: float,
        risk_assessment: Optional[str] = None,
        macro_context: Optional[str] = None
    ) -> Dict:
        """
        Log a trade
        
        Args:
            action: 'buy' or 'sell'
            symbol: Security symbol
            quantity: Number of shares
            price: Price per share
            account: Account name
            rationale: Investment rationale
            execution_cost: Total execution cost
            risk_assessment: Optional risk assessment
            macro_context: Optional macro context
        
        Returns:
            dict: Log entry metadata
        """
        now = datetime.now()
        log_file = self._get_log_file(now)
        self._ensure_log_file(log_file)
        
        # Calculate trade value
        trade_value = quantity * price
        cost_pct = (execution_cost / trade_value * 100) if trade_value > 0 else 0
        
        # Determine currency + display name from the broker registry
        currency = _broker_currency(account)
        account_display = _broker_display(account)
        
        # Create log entry
        entry = f"\n## {now.strftime('%Y-%m-%d %H:%M:%S')} - {action.upper()} {symbol}\n\n"
        entry += f"- **Account**: {account_display}\n"
        entry += f"- **Quantity**: {quantity:,.0f}\n"
        entry += f"- **Price**: ${price:,.2f} {currency}\n"
        entry += f"- **Total Value**: ${trade_value:,.2f} {currency}\n"
        entry += f"- **Execution Cost**: ${execution_cost:,.2f} ({cost_pct:.3f}%)\n"
        entry += f"- **Rationale**: {rationale}\n"
        
        if risk_assessment:
            entry += f"- **Risk Assessment**: {risk_assessment}\n"
        
        if macro_context:
            entry += f"- **Macro Context**: {macro_context}\n"
        
        entry += "\n---\n"
        
        # Append to log file
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write(entry)
        
        return {
            'timestamp': now.isoformat(),
            'action': action,
            'symbol': symbol,
            'quantity': quantity,
            'price': price,
            'account': account,
            'log_file': str(log_file)
        }
    
    def query(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        symbol: Optional[str] = None,
        account: Optional[str] = None
    ) -> List[Dict]:
        """
        Query trade history
        
        Args:
            from_date: From date (YYYY-MM-DD)
            to_date: To date (YYYY-MM-DD)
            symbol: Filter by symbol
            account: Filter by account
        
        Returns:
            list: Matching trade entries
        """
        results = []
        
        # Get all log files
        log_files = sorted(self.logs_dir.glob('*.md'))
        
        for log_file in log_files:
            # Check date range
            file_date = log_file.stem  # YYYY-MM format
            if from_date and file_date < from_date[:7]:
                continue
            if to_date and file_date > to_date[:7]:
                continue
            
            # Parse log file
            with open(log_file, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Simple parsing (could be enhanced)
            entries = content.split('## ')[1:]  # Skip header
            
            for entry in entries:
                lines = entry.split('\n')
                if not lines:
                    continue
                
                # Parse header
                header = lines[0]
                parts = header.split(' - ')
                if len(parts) < 2:
                    continue
                
                timestamp_str = parts[0].strip()
                action_symbol = parts[1].strip()
                
                # Extract symbol
                entry_symbol = action_symbol.split()[-1] if action_symbol else ''
                
                # Apply filters
                if symbol and entry_symbol != symbol:
                    continue
                
                # Extract account by reverse-mapping the display name
                # back to a broker key. Falls through gracefully if the
                # log was written by an older version of the toolkit.
                entry_account = None
                for line in lines:
                    if '**Account**:' in line:
                        for broker_key, display in _BROKER_DISPLAY.items():
                            if display in line:
                                entry_account = broker_key
                                break
                        break
                
                if account and entry_account != account:
                    continue
                
                results.append({
                    'timestamp': timestamp_str,
                    'action_symbol': action_symbol,
                    'symbol': entry_symbol,
                    'account': entry_account,
                    'log_file': str(log_file)
                })
        
        return results


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Trade logger for investment toolkit'
    )
    parser.add_argument(
        '--log',
        action='store_true',
        help='Log a trade'
    )
    parser.add_argument(
        '--query',
        action='store_true',
        help='Query trade history'
    )
    
    # Log arguments
    parser.add_argument('--action', choices=['buy', 'sell'], help='Trade action')
    parser.add_argument('--symbol', help='Security symbol')
    parser.add_argument('--quantity', type=float, help='Number of shares')
    parser.add_argument('--price', type=float, help='Price per share')
    parser.add_argument('--account', help='Account name')
    parser.add_argument('--rationale', help='Investment rationale')
    parser.add_argument('--execution-cost', type=float, help='Execution cost')
    parser.add_argument('--risk-assessment', help='Risk assessment')
    parser.add_argument('--macro-context', help='Macro context')
    
    # Query arguments
    parser.add_argument('--from-date', help='From date (YYYY-MM-DD)')
    parser.add_argument('--to-date', help='To date (YYYY-MM-DD)')
    
    args = parser.parse_args()
    
    logger = TradeLogger()
    
    try:
        if args.log or (args.action and args.symbol):
            # Log mode
            required = ['action', 'symbol', 'quantity', 'price', 'account', 'rationale', 'execution_cost']
            missing = [arg for arg in required if getattr(args, arg.replace('-', '_')) is None]
            if missing:
                print(f"Error: Missing required arguments: {', '.join(missing)}", file=sys.stderr)
                sys.exit(1)
            
            result = logger.log_trade(
                action=args.action,
                symbol=args.symbol,
                quantity=args.quantity,
                price=args.price,
                account=args.account,
                rationale=args.rationale,
                execution_cost=args.execution_cost,
                risk_assessment=args.risk_assessment,
                macro_context=args.macro_context
            )
            print(json.dumps(result, indent=2))
        
        elif args.query:
            # Query mode
            results = logger.query(
                from_date=args.from_date,
                to_date=args.to_date,
                symbol=args.symbol,
                account=args.account
            )
            print(json.dumps(results, indent=2))
        
        else:
            print("Error: Must specify --log or --query", file=sys.stderr)
            sys.exit(1)
        
        return 0
    
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    sys.exit(main())
