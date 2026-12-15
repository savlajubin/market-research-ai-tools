#!/usr/bin/env python3
"""
Market Data Fetcher

Fetches real-time market data for securities using Yahoo Finance API.
Supports caching with 5-minute TTL to minimize API calls.

Usage:
    # Fetch data for ASX security
    python scripts/market_data.py --symbol VAS.AX

    # Fetch data for US security
    python scripts/market_data.py --symbol AAPL

    # Fetch FX rates
    python scripts/market_data.py --fx AUD/USD

    # Use cached data if available
    python scripts/market_data.py --symbol VAS.AX --use-cache

Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7
"""

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

try:
    import yfinance as yf
except ImportError:
    print("Error: yfinance not installed. Run: pip install yfinance", file=sys.stderr)
    sys.exit(1)

# Local import: market registry for symbol → market resolution
sys.path.insert(0, str(Path(__file__).parent))
from market_registry import resolve as resolve_market  # noqa: E402
from paths import CACHE_DIR as PROJECT_CACHE_DIR, project_path  # noqa: E402


class MarketDataFetcher:
    """Fetches real-time market data with caching"""

    SCHEMA_VERSION = "1.0"
    CACHE_DIR = str(PROJECT_CACHE_DIR)
    CACHE_TTL_SECONDS = 300  # 5 minutes

    # Explicit FX pair mappings (kept for legacy callers). Any pair not
    # listed here is resolved generically via _yf_fx_symbol() so callers
    # can request e.g. INR/USD, AUD/INR without code changes.
    FX_PAIRS = {
        "AUD/USD": "AUDUSD=X",
        "USD/AUD": "AUDUSD=X",
        "INR/USD": "INRUSD=X",
        "USD/INR": "USDINR=X",
        "AUD/INR": "AUDINR=X",
        "INR/AUD": "INRAUD=X",
    }

    @staticmethod
    def _yf_fx_symbol(pair: str) -> Optional[str]:
        """
        Generic FX-pair → yfinance symbol resolver.

        yfinance follows the convention "{BASE}{QUOTE}=X" — e.g. AUDUSD=X
        gives AUD priced in USD. We always quote forward (BASE first); if
        the user asks for an inverted pair we still fetch the same yfinance
        symbol and let fetch_fx_rate() invert.
        """
        if not pair or "/" not in pair:
            return None
        base, quote = pair.upper().split("/", 1)
        if not base.isalpha() or not quote.isalpha():
            return None
        return f"{base}{quote}=X"
    
    def __init__(self, cache_dir: str = CACHE_DIR):
        """
        Initialize market data fetcher
        
        Args:
            cache_dir: Directory for cached data
        """
        self.cache_dir = project_path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
    
    def _get_cache_file(self, symbol: str) -> Path:
        """Get cache file path for symbol"""
        safe_symbol = symbol.replace('/', '_').replace('=', '_')
        return self.cache_dir / f"{safe_symbol}.json"
    
    def _is_cache_valid(self, cache_file: Path) -> bool:
        """Check if cache file is still valid (< 5 minutes old)"""
        if not cache_file.exists():
            return False
        
        try:
            with open(cache_file, 'r') as f:
                data = json.load(f)
            
            timestamp_str = data.get('timestamp')
            if not timestamp_str:
                return False
            
            timestamp = datetime.fromisoformat(timestamp_str)
            age = datetime.now() - timestamp
            
            return age.total_seconds() < self.CACHE_TTL_SECONDS
        except:
            return False
    
    def _read_cache(self, cache_file: Path) -> Optional[Dict]:
        """Read data from cache file"""
        try:
            with open(cache_file, 'r') as f:
                return json.load(f)
        except:
            return None
    
    def _write_cache(self, cache_file: Path, data: Dict) -> None:
        """Write data to cache file"""
        try:
            with open(cache_file, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            # Cache write failure is non-fatal
            print(f"Warning: Failed to write cache: {e}", file=sys.stderr)
    
    def fetch_fx_rate(self, pair: str, use_cache: bool = False) -> Dict:
        """
        Fetch FX rate
        
        Args:
            pair: FX pair (e.g., "AUD/USD")
            use_cache: Whether to use cached data
        
        Returns:
            dict: FX rate data
        """
        # Check cache first
        cache_file = self._get_cache_file(f"FX_{pair}")
        if use_cache and self._is_cache_valid(cache_file):
            cached = self._read_cache(cache_file)
            if cached:
                return cached
        
        # Map pair to Yahoo Finance symbol
        yf_symbol = self.FX_PAIRS.get(pair) or self._yf_fx_symbol(pair)
        # The legacy mapping always points at the AUD-base symbol; for
        # USD/AUD we want to invert. Detect inversion by comparing the
        # requested pair's base to what yfinance returns.
        invert = False
        if yf_symbol:
            base = pair.split("/")[0].upper() if "/" in pair else None
            yf_base = yf_symbol[:3]
            if base and base != yf_base:
                invert = True
        if not yf_symbol:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "pair": pair,
                "timestamp": datetime.now().isoformat(),
                "error": f"Unsupported FX pair: {pair}",
                "rate": None
            }

        try:
            ticker = yf.Ticker(yf_symbol)
            hist = ticker.history(period="5d", interval="1h")
            if hist.empty:
                hist = ticker.history(period="5d")
            hist = hist.dropna(subset=["Close"])

            if hist.empty:
                raise ValueError("No data available")

            current_rate = float(hist['Close'].iloc[-1])
            as_of = hist.index[-1]

            if invert and current_rate > 0:
                current_rate = 1.0 / current_rate

            data = {
                "schema_version": self.SCHEMA_VERSION,
                "pair": pair,
                "timestamp": datetime.now().isoformat(),
                "rate": round(current_rate, 4),
                # When the quote is from (FX trades 24h on weekdays; at a
                # weekend this is Friday's close).
                "as_of": as_of.isoformat(),
                "source": f"yfinance {yf_symbol}",
            }
            
            # Write to cache
            self._write_cache(cache_file, data)
            
            return data
        
        except Exception as e:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "pair": pair,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "rate": None
            }
    
    def fetch(self, symbol: str, use_cache: bool = False) -> Dict:
        """
        Fetch market data for a security
        
        Args:
            symbol: Security symbol (e.g., "AAPL", "VAS.AX")
            use_cache: Whether to use cached data if available
        
        Returns:
            dict: Market data
        """
        # Check cache first
        cache_file = self._get_cache_file(symbol)
        if use_cache and self._is_cache_valid(cache_file):
            cached = self._read_cache(cache_file)
            if cached:
                return cached
        
        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="5d").dropna(subset=["Close"])

            if hist.empty:
                raise ValueError("No data available")

            # Latest bar. During a trading session this is the live,
            # incomplete day; otherwise the last close.
            current_price = float(hist['Close'].iloc[-1])
            volume = int(hist['Volume'].iloc[-1]) if not hist['Volume'].isna().iloc[-1] else None
            as_of_date = hist.index[-1].strftime("%Y-%m-%d")

            # Change vs the previous session's close
            if len(hist) > 1:
                prev_close = float(hist['Close'].iloc[-2])
                prev_date = hist.index[-2].strftime("%Y-%m-%d")
                change_pct = ((current_price - prev_close) / prev_close) * 100
            else:
                prev_close, prev_date, change_pct = None, None, 0.0
            
            # Determine market via the central registry — supports US,
            # ASX (.AX), NSE (.NS) and BSE (.BO).
            market_info = resolve_market(symbol)
            # Reverse-lookup the registry key for the human-facing label
            from market_registry import MARKETS as _MARKETS
            market = next(
                (k for k, v in _MARKETS.items() if v is market_info),
                "US",
            )
            
            data = {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "price": round(current_price, 2),
                "as_of_date": as_of_date,
                "previous_close": round(prev_close, 2) if prev_close is not None else None,
                "previous_close_date": prev_date,
                "change_pct": round(change_pct, 2),
                "volume": volume,
                "currency": market_info.get("currency"),
                "market": market
            }
            
            # Write to cache
            self._write_cache(cache_file, data)
            
            return data
        
        except Exception as e:
            # Return error with timestamp
            return {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
                "price": None,
                "as_of_date": None,
                "change_pct": None,
                "volume": None,
                "market": None
            }


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Fetch real-time market data'
    )
    parser.add_argument(
        '--symbol',
        help='Security symbol (e.g., AAPL, VAS.AX)'
    )
    parser.add_argument(
        '--fx',
        help='FX pair (e.g., AUD/USD)'
    )
    parser.add_argument(
        '--use-cache',
        action='store_true',
        help='Use cached data if available (< 5 min old)'
    )
    parser.add_argument(
        '--cache-dir',
        default=MarketDataFetcher.CACHE_DIR,
        help='Cache directory'
    )
    
    args = parser.parse_args()
    
    if not args.symbol and not args.fx:
        print("Error: Must specify either --symbol or --fx", file=sys.stderr)
        sys.exit(1)
    
    if args.symbol and args.fx:
        print("Error: Cannot specify both --symbol and --fx", file=sys.stderr)
        sys.exit(1)
    
    fetcher = MarketDataFetcher(cache_dir=args.cache_dir)
    
    try:
        if args.fx:
            data = fetcher.fetch_fx_rate(args.fx, use_cache=args.use_cache)
        else:
            data = fetcher.fetch(args.symbol, use_cache=args.use_cache)
        
        print(json.dumps(data, indent=2))
        
        # Exit with error code if fetch failed
        if 'error' in data:
            sys.exit(2)
        
        return 0
    
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == '__main__':
    sys.exit(main())
