#!/usr/bin/env python3
"""
Macro Analysis — Real Data

Analyzes macroeconomic environment using REAL indicators from:
  - economic_calendar.py (Alpha Vantage indicators + Finnhub earnings + VIX)
  - yfinance (market indices, sector ETFs, gold, oil)
  - Finnhub (market news headlines)

Derives: monetary policy stance, inflation regime, growth outlook,
         yield curve signal, sector impacts, risk flags.

No mock or simulated data.

Usage:
    python3 scripts/macro_analysis.py --analyze
    python3 scripts/macro_analysis.py --sector-impact
    python3 scripts/macro_analysis.py --regime-detection
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

try:
    import yfinance as yf
    import numpy as np
except ImportError:
    print("Error: yfinance/numpy required. pip install yfinance numpy", file=sys.stderr)
    sys.exit(1)


class MacroAnalyzer:
    """Analyzes macro environment from real data sources"""

    SCHEMA_VERSION = "2.0"

    # Sector ETF proxies for real performance measurement
    SECTOR_ETFS = {
        "technology": "XLK",
        "financials": "XLF",
        "utilities": "XLU",
        "energy": "XLE",
        "healthcare": "XLV",
        "consumer_discretionary": "XLY",
        "consumer_staples": "XLP",
        "industrials": "XLI",
        "materials": "XLB",
        "real_estate": "XLRE",
        "communication": "XLC",
    }

    def __init__(self):
        self.scripts_dir = Path(__file__).parent

    def _run_econ_calendar(self, args: List[str]) -> Optional[Dict]:
        """Run economic_calendar.py and parse output"""
        try:
            cmd = ["python3", str(self.scripts_dir / "economic_calendar.py")] + args
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        except Exception as e:
            print(f"  economic_calendar.py error: {e}", file=sys.stderr)
            return None

    # ── Monetary Policy Assessment ────────────────────────────

    def _assess_monetary_policy(self, indicators: Dict) -> Dict:
        """Derive monetary policy stance from real Fed Funds rate data"""
        ff = indicators.get("federal_funds_rate", {})
        rate = ff.get("value")
        trend = ff.get("trend", "unknown")

        if rate is None:
            return {"stance": "unknown", "rate": None, "detail": "Fed Funds data unavailable"}

        # Classify stance based on actual rate level and trend
        if rate >= 5.0:
            stance = "very restrictive"
        elif rate >= 4.0:
            stance = "restrictive"
        elif rate >= 3.0:
            stance = "moderately restrictive" if trend != "declining" else "easing"
        elif rate >= 2.0:
            stance = "neutral"
        elif rate >= 1.0:
            stance = "accommodative"
        else:
            stance = "very accommodative"

        # Adjust for trend
        if trend == "declining" and "restrictive" in stance:
            detail = f"Rate at {rate}% but declining — Fed in easing cycle"
        elif trend == "rising":
            detail = f"Rate at {rate}% and rising — Fed tightening"
        else:
            detail = f"Rate at {rate}%, trend: {trend}"

        return {"stance": stance, "rate": rate, "trend": trend, "detail": detail}

    # ── Inflation Assessment ──────────────────────────────────

    def _assess_inflation(self, indicators: Dict) -> Dict:
        """Derive inflation regime from real CPI and inflation data"""
        cpi = indicators.get("cpi", {})
        inf = indicators.get("inflation_rate", {})

        cpi_trend = cpi.get("trend", "unknown")
        inf_value = inf.get("value")

        if inf_value is None and cpi_trend == "unknown":
            return {"regime": "unknown", "detail": "Inflation data unavailable"}

        # Classify regime
        if inf_value is not None:
            if inf_value > 5.0:
                regime = "high inflation"
            elif inf_value > 3.0:
                regime = "above target"
            elif inf_value > 1.5:
                regime = "near target"
            else:
                regime = "low inflation"
        else:
            regime = "CPI " + cpi_trend

        detail = f"Inflation: {inf_value}%" if inf_value else f"CPI trend: {cpi_trend}"
        return {"regime": regime, "trend": cpi_trend, "value": inf_value, "detail": detail}

    # ── Growth Outlook ────────────────────────────────────────

    def _assess_growth(self, indicators: Dict) -> Dict:
        """Derive growth outlook from GDP and unemployment"""
        gdp = indicators.get("real_gdp", {})
        unemp = indicators.get("unemployment_rate", {})
        unemp_val = unemp.get("value")
        gdp_trend = gdp.get("trend", "unknown")

        if unemp_val is not None:
            if unemp_val < 4.0:
                labor = "tight"
            elif unemp_val < 5.0:
                labor = "healthy"
            elif unemp_val < 6.5:
                labor = "softening"
            else:
                labor = "weak"
        else:
            labor = "unknown"

        # Combined outlook
        if gdp_trend == "rising" and labor in ("tight", "healthy"):
            outlook = "strong"
        elif gdp_trend == "rising":
            outlook = "moderate"
        elif gdp_trend == "stable":
            outlook = "moderate"
        elif gdp_trend == "declining" and labor in ("softening", "weak"):
            outlook = "recessionary"
        elif gdp_trend == "declining":
            outlook = "slowing"
        else:
            outlook = "uncertain"

        return {
            "outlook": outlook,
            "gdp_trend": gdp_trend,
            "unemployment": unemp_val,
            "labor_market": labor,
        }

    # ── Yield Curve Signal ────────────────────────────────────

    def _assess_yield_curve(self, indicators: Dict) -> Dict:
        """Assess yield curve shape from real treasury data"""
        spread_data = indicators.get("yield_curve_spread", {})
        t10 = indicators.get("treasury_10y", {}).get("value")
        t2 = indicators.get("treasury_2y", {}).get("value")
        spread = spread_data.get("value")

        if spread is None:
            return {"signal": "unknown", "detail": "Treasury data unavailable"}

        if spread < -0.5:
            signal = "deeply inverted — strong recession signal"
        elif spread < 0:
            signal = "inverted — recession warning"
        elif spread < 0.2:
            signal = "flat — caution"
        elif spread < 1.0:
            signal = "normal — healthy"
        else:
            signal = "steep — growth expected"

        return {
            "spread": spread,
            "signal": signal,
            "treasury_10y": t10,
            "treasury_2y": t2,
        }

    # ── VIX / Volatility Regime ───────────────────────────────

    def _assess_volatility_regime(self, vix: Dict) -> Dict:
        """Assess market volatility regime from VIX"""
        if not vix:
            return {"regime": "unknown"}

        level = vix.get("level", "unknown")
        value = vix.get("value", 0)

        regime_map = {
            "low": "complacent — low hedging, risk-on",
            "normal": "calm — balanced risk appetite",
            "elevated": "cautious — hedging demand rising",
            "high": "fearful — significant downside protection demand",
            "extreme": "panic — crisis-level volatility",
        }

        return {
            "vix": value,
            "level": level,
            "regime": regime_map.get(level, "unknown"),
            "change": vix.get("change", 0),
        }

    # ── Sector Performance (Real) ─────────────────────────────

    def _assess_sector_performance(self) -> Dict:
        """Measure real sector performance from ETF returns"""
        print("  Fetching sector ETF performance...", file=sys.stderr)
        results = {}

        for sector, etf in self.SECTOR_ETFS.items():
            try:
                ticker = yf.Ticker(etf)
                hist = ticker.history(period="1mo")
                if hist.empty or len(hist) < 2:
                    results[sector] = {"return_1m": None, "signal": "no data"}
                    continue

                ret_1m = (hist["Close"].iloc[-1] / hist["Close"].iloc[0] - 1) * 100
                ret_1m = round(float(ret_1m), 2)

                if ret_1m > 3:
                    signal = "strong positive"
                elif ret_1m > 0:
                    signal = "positive"
                elif ret_1m > -3:
                    signal = "negative"
                else:
                    signal = "strong negative"

                results[sector] = {"return_1m": ret_1m, "signal": signal, "etf": etf}
            except Exception:
                results[sector] = {"return_1m": None, "signal": "error"}

        return results

    # ── Risk Identification ───────────────────────────────────

    def _identify_risks(
        self, monetary: Dict, inflation: Dict, growth: Dict, yield_curve: Dict, vix_regime: Dict
    ) -> List[Dict]:
        """Identify macro risks from real data"""
        risks = []

        # Yield curve inversion
        if yield_curve.get("spread") is not None and yield_curve["spread"] <= 0:
            risks.append({
                "risk": f"Yield curve inverted (spread: {yield_curve['spread']}%) — historically precedes recessions by 6-18 months",
                "impact": "high",
                "affected_sectors": ["all"],
                "portfolio_implication": "Favor defensive sectors, reduce cyclical exposure",
            })

        # High VIX
        vix_val = vix_regime.get("vix", 0)
        if vix_val >= 30:
            risks.append({
                "risk": f"VIX at {vix_val} — high fear level, expect continued volatility",
                "impact": "high",
                "affected_sectors": ["all"],
                "portfolio_implication": "Reduce position sizes, consider gold/cash allocation",
            })
        elif vix_val >= 20:
            risks.append({
                "risk": f"VIX at {vix_val} — elevated uncertainty",
                "impact": "medium",
                "affected_sectors": ["all"],
                "portfolio_implication": "Monitor closely, consider hedging large positions",
            })

        # Inflation above target with rate cuts
        if inflation.get("regime") in ("above target", "high inflation") and monetary.get("trend") == "declining":
            risks.append({
                "risk": "Inflation above target while Fed is cutting rates — potential policy error",
                "impact": "high",
                "affected_sectors": ["all"],
                "portfolio_implication": "Consider inflation hedges (gold, commodities, TIPS)",
            })

        # Unemployment rising
        unemp = growth.get("unemployment")
        if unemp and unemp > 5.0:
            risks.append({
                "risk": f"Unemployment at {unemp}% — labor market weakening",
                "impact": "medium",
                "affected_sectors": ["consumer_discretionary", "financials", "real_estate"],
                "portfolio_implication": "Reduce exposure to consumer-sensitive sectors",
            })

        # Recessionary outlook
        if growth.get("outlook") == "recessionary":
            risks.append({
                "risk": "GDP declining with weak labor market — recessionary conditions",
                "impact": "high",
                "affected_sectors": ["all"],
                "portfolio_implication": "Shift to defensive: utilities, staples, gold, cash",
            })

        return risks

    # ── Main Analysis ─────────────────────────────────────────

    def analyze(self) -> Dict:
        """Full macro analysis using real data"""
        print("  Running macro analysis with real data...", file=sys.stderr)

        # Step 1: Get economic indicators
        econ_data = self._run_econ_calendar(["--all", "--days", "7"])
        indicators = econ_data.get("indicators", {}) if econ_data else {}
        vix_data = econ_data.get("vix") if econ_data else None
        earnings_data = econ_data.get("earnings_calendar", {}) if econ_data else {}

        # Step 2: Assess each macro component
        monetary = self._assess_monetary_policy(indicators)
        inflation = self._assess_inflation(indicators)
        growth = self._assess_growth(indicators)
        yield_curve = self._assess_yield_curve(indicators)
        vix_regime = self._assess_volatility_regime(vix_data)

        # Step 3: Real sector performance
        sector_performance = self._assess_sector_performance()

        # Step 4: Identify risks
        risks = self._identify_risks(monetary, inflation, growth, yield_curve, vix_regime)

        # Step 5: Regime detection
        regime_signals = []
        if yield_curve.get("spread") is not None and yield_curve["spread"] <= 0:
            regime_signals.append("inverted_yield_curve")
        if vix_data and vix_data.get("value", 0) >= 30:
            regime_signals.append("high_volatility")
        if growth.get("outlook") in ("recessionary", "slowing"):
            regime_signals.append("growth_slowdown")
        if monetary.get("trend") == "declining":
            regime_signals.append("rate_cutting_cycle")

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": datetime.now().isoformat(),
            "data_source": "Alpha Vantage + Finnhub + yfinance (all real)",
            "macro_environment": {
                "monetary_policy": monetary,
                "inflation": inflation,
                "growth": growth,
                "yield_curve": yield_curve,
                "volatility": vix_regime,
            },
            "sector_performance": sector_performance,
            "key_risks": risks,
            "regime_signals": regime_signals,
            "regime_change_detected": len(regime_signals) >= 2,
            "upcoming_earnings": {
                "count": earnings_data.get("count", 0),
                "notable": earnings_data.get("events", [])[:10],
            },
            "raw_indicators": indicators,
        }


def main():
    parser = argparse.ArgumentParser(description="Macro analysis — real data")
    parser.add_argument("--analyze", action="store_true", help="Full macro analysis")
    parser.add_argument("--sector-impact", action="store_true", help="Sector performance only")
    parser.add_argument("--regime-detection", action="store_true", help="Regime signals only")

    args = parser.parse_args()
    analyzer = MacroAnalyzer()

    try:
        result = analyzer.analyze()

        if args.sector_impact:
            print(json.dumps({"sector_performance": result["sector_performance"]}, indent=2))
        elif args.regime_detection:
            print(json.dumps({
                "regime_signals": result["regime_signals"],
                "regime_change_detected": result["regime_change_detected"],
            }, indent=2))
        else:
            print(json.dumps(result, indent=2))

        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    sys.exit(main())
