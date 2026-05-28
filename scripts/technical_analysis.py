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
from typing import Dict, List

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
except ImportError:
    print("Error: Required packages not installed. Run: pip install yfinance pandas numpy", file=sys.stderr)
    sys.exit(1)


class TechnicalAnalyzer:
    """Performs technical analysis on securities"""
    
    SCHEMA_VERSION = "1.0"
    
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
    
    def _find_support_resistance(self, prices: pd.Series) -> tuple:
        """Find support and resistance levels"""
        recent_prices = prices.tail(50)
        
        # Simple approach: use recent highs/lows
        resistance = [
            round(float(recent_prices.max()), 2),
            round(float(recent_prices.quantile(0.9)), 2)
        ]
        
        support = [
            round(float(recent_prices.min()), 2),
            round(float(recent_prices.quantile(0.1)), 2)
        ]
        
        return sorted(set(support)), sorted(set(resistance), reverse=True)
    
    def _classify_trend(self, sma_50: float, sma_200: float, current_price: float) -> str:
        """Classify trend based on moving averages"""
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
            
            # Determine period based on timeframe
            if timeframe == "weekly":
                hist = ticker.history(period="2y", interval="1wk")
            elif timeframe == "monthly":
                hist = ticker.history(period="5y", interval="1mo")
            else:  # daily
                hist = ticker.history(period="1y", interval="1d")
            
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
                sma_200 = float(prices.rolling(window=200).mean().iloc[-1]) if len(prices) >= 200 else sma_50
                
                result['indicators']['sma_50'] = round(sma_50, 2)
                result['indicators']['sma_200'] = round(sma_200, 2)
                
                # Classify trend
                result['trend'] = self._classify_trend(sma_50, sma_200, current_price)
            
            if 'rsi' in indicators:
                result['indicators']['rsi_14'] = round(self._calculate_rsi(prices), 2)
            
            if 'macd' in indicators:
                result['indicators']['macd'] = self._calculate_macd(prices)
            
            # Find support/resistance
            support, resistance = self._find_support_resistance(prices)
            result['support_levels'] = support
            result['resistance_levels'] = resistance
            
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
