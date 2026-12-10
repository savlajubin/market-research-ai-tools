#!/usr/bin/env python3
"""
Technical Analysis

Calculates technical indicators including moving averages, RSI, MACD,
and identifies support/resistance levels.

Usage:
    python scripts/technical_analysis.py --symbol AAPL --timeframe daily
    python scripts/technical_analysis.py --symbol VAS.AX --indicators sma,rsi,macd

Requirements: 7.1, 7.2, 7.3, 7.4, 7.5
"""

import argparse
import json
import sys
from datetime import datetime
from typing import Dict, List, Optional

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
except ImportError:
    print("Error: Required packages not installed. Run: pip install yfinance pandas numpy", file=sys.stderr)
    sys.exit(1)


class TechnicalAnalyzer:
    """Performs technical analysis on securities"""
    
    SCHEMA_VERSION = "1.1"
    
    def __init__(self):
        """Initialize technical analyzer"""
        pass
    
    def _calculate_rsi(self, prices: pd.Series, period: int = 14) -> float:
        """Calculate RSI"""
        delta = prices.diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        
        rs = gain / loss
        rsi = 100 - (100 / (1 + rs))
        return float(rsi.iloc[-1]) if not pd.isna(rsi.iloc[-1]) else 50.0
    
    def _calculate_macd(self, prices: pd.Series) -> Dict:
        """Calculate MACD"""
        exp1 = prices.ewm(span=12, adjust=False).mean()
        exp2 = prices.ewm(span=26, adjust=False).mean()
        macd_line = exp1 - exp2
        signal_line = macd_line.ewm(span=9, adjust=False).mean()
        histogram = macd_line - signal_line
        
        return {
            "macd_line": round(float(macd_line.iloc[-1]), 2),
            "signal_line": round(float(signal_line.iloc[-1]), 2),
            "histogram": round(float(histogram.iloc[-1]), 2)
        }
    
    # Per-timeframe settings: bars needed on each side to confirm a swing
    # pivot, and the price band (fraction) within which pivots cluster
    # into one level.
    PIVOT_WINDOW = {"daily": 5, "weekly": 3, "monthly": 2}
    CLUSTER_TOL = {"daily": 0.015, "weekly": 0.025, "monthly": 0.04}
    MAX_LEVELS_PER_SIDE = 6

    def _find_pivots(self, hist: pd.DataFrame, k: int) -> List[Dict]:
        """Swing highs/lows: a bar whose High (Low) is the extreme of the
        k bars either side. The last k bars can never qualify, so a level
        can't be manufactured out of today's price."""
        highs, lows = hist["High"].values, hist["Low"].values
        pivots = []
        for i in range(k, len(hist) - k):
            window_h = highs[i - k:i + k + 1]
            window_l = lows[i - k:i + k + 1]
            if highs[i] == window_h.max():
                pivots.append({"price": float(highs[i]), "date": hist.index[i], "kind": "high"})
            if lows[i] == window_l.min():
                pivots.append({"price": float(lows[i]), "date": hist.index[i], "kind": "low"})
        return pivots

    def _cluster_levels(self, pivots: List[Dict], tol: float) -> List[Dict]:
        """Group pivots within `tol` of the cluster's lowest price into one
        level (anchored, so clusters cannot chain upward indefinitely)."""
        levels = []
        cluster: List[Dict] = []
        for p in sorted(pivots, key=lambda x: x["price"]):
            if cluster and p["price"] > cluster[0]["price"] * (1 + tol):
                levels.append(cluster)
                cluster = []
            cluster.append(p)
        if cluster:
            levels.append(cluster)

        out = []
        for c in levels:
            prices = [p["price"] for p in c]
            dates = [p["date"] for p in c]
            out.append({
                "price": round(float(np.median(prices)), 2),
                "touches": len(c),
                "last_touch": max(dates).strftime("%Y-%m-%d"),
                "first_touch": min(dates).strftime("%Y-%m-%d"),
            })
        return out

    def _price_levels(self, hist: pd.DataFrame, timeframe: str, spot: float) -> Dict:
        """Clustered swing-pivot levels, split into support (below spot) and
        resistance (above spot), nearest-first. `tested_*` keeps only levels
        touched at least twice — the subset that stays stable run to run."""
        k = self.PIVOT_WINDOW.get(timeframe, 5)
        tol = self.CLUSTER_TOL.get(timeframe, 0.015)
        levels = self._cluster_levels(self._find_pivots(hist, k), tol)

        resistance = sorted((l for l in levels if l["price"] > spot), key=lambda l: l["price"])
        support = sorted((l for l in levels if l["price"] < spot), key=lambda l: -l["price"])
        for l in resistance + support:
            l["distance_pct"] = round((l["price"] / spot - 1) * 100, 2)

        n = self.MAX_LEVELS_PER_SIDE
        return {
            "method": f"swing pivots (±{k} bars), clustered within {tol:.1%}",
            "resistance": resistance[:n],
            "support": support[:n],
            "tested_resistance": [l for l in resistance if l["touches"] >= 2][:n],
            "tested_support": [l for l in support if l["touches"] >= 2][:n],
            "clear_air_above": len(resistance) == 0,
            "period_high": round(float(hist["High"].max()), 2),
            "period_low": round(float(hist["Low"].min()), 2),
        }

    def _classify_trend(self, sma_50: float, sma_200: Optional[float], current_price: float) -> str:
        """Classify trend based on moving averages"""
        if sma_200 is None:
            # Not enough history for a 200-bar average: judge on SMA50 alone
            return "bullish" if current_price > sma_50 else "bearish" if current_price < sma_50 else "neutral"
        if sma_50 > sma_200 and current_price > sma_50:
            return "bullish"
        elif sma_50 < sma_200 and current_price < sma_50:
            return "bearish"
        else:
            return "neutral"
    
    def analyze(
        self,
        symbol: str,
        timeframe: str = "daily",
        indicators: List[str] = None
    ) -> Dict:
        """
        Perform technical analysis
        
        Args:
            symbol: Security symbol
            timeframe: Timeframe (daily, weekly, monthly)
            indicators: List of indicators to calculate
        
        Returns:
            dict: Technical analysis results
        """
        if indicators is None:
            indicators = ['sma', 'rsi', 'macd']
        
        try:
            # Fetch historical data
            ticker = yf.Ticker(symbol)
            
            # Determine period based on timeframe. Each window holds 200+
            # bars so SMA200 is real rather than a copy of SMA50.
            if timeframe == "weekly":
                hist = ticker.history(period="5y", interval="1wk")
            elif timeframe == "monthly":
                hist = ticker.history(period="max", interval="1mo")
            else:  # daily
                hist = ticker.history(period="2y", interval="1d")
            hist = hist.dropna(subset=["Close", "High", "Low"])
            
            if hist.empty:
                raise ValueError("No historical data available")
            
            prices = hist['Close']
            current_price = float(prices.iloc[-1])
            
            result = {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timeframe": timeframe,
                "timestamp": datetime.now().isoformat(),
                "current_price": round(current_price, 2),
                "indicators": {}
            }
            
            # Calculate indicators
            if 'sma' in indicators:
                sma_50 = float(prices.rolling(window=50).mean().iloc[-1])
                sma_200 = float(prices.rolling(window=200).mean().iloc[-1]) if len(prices) >= 200 else None

                result['indicators']['sma_50'] = round(sma_50, 2)
                # None (not a copy of SMA50) when history is too short
                result['indicators']['sma_200'] = round(sma_200, 2) if sma_200 is not None else None
                
                # Classify trend
                result['trend'] = self._classify_trend(sma_50, sma_200, current_price)
            
            if 'rsi' in indicators:
                result['indicators']['rsi_14'] = round(self._calculate_rsi(prices), 2)
            
            if 'macd' in indicators:
                result['indicators']['macd'] = self._calculate_macd(prices)
            
            # Clustered swing-pivot levels
            levels = self._price_levels(hist, timeframe, current_price)
            result['levels'] = levels
            # Legacy flat lists (nearest two each side) for older consumers
            result['support_levels'] = [l['price'] for l in levels['support'][:2]]
            result['resistance_levels'] = [l['price'] for l in levels['resistance'][:2]]
            
            return result
        
        except Exception as e:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "error": str(e)
            }


def main():
    """Command-line interface"""
    parser = argparse.ArgumentParser(
        description='Technical analysis for securities'
    )
    parser.add_argument(
        '--symbol',
        required=True,
        help='Security symbol'
    )
    parser.add_argument(
        '--timeframe',
        default='daily',
        choices=['daily', 'weekly', 'monthly'],
        help='Timeframe for analysis'
    )
    parser.add_argument(
        '--indicators',
        default='sma,rsi,macd',
        help='Comma-separated list of indicators'
    )
    
    args = parser.parse_args()
    
    indicators = [i.strip() for i in args.indicators.split(',')]
    
    analyzer = TechnicalAnalyzer()
    
    try:
        result = analyzer.analyze(
            symbol=args.symbol,
            timeframe=args.timeframe,
            indicators=indicators
        )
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
