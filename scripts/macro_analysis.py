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

# Local import: market registry for region-specific sector ETFs
sys.path.insert(0, str(Path(__file__).parent))
from market_registry import MARKETS  # noqa: E402


class MacroAnalyzer:
    """Analyzes macro environment from real data sources"""

    SCHEMA_VERSION = "2.0"

    # Default sector ETF proxies (US SPDRs) — used as the global macro
    # gauge. Override per-region by passing `region` to assess() / analyze().
    SECTOR_ETFS = MARKETS["US"]["sector_etfs"]

    def __init__(self):
        self.scripts_dir = Path(__file__).parent

    def _run_econ_calendar(self, args: List[str]) -> Optional[Dict]:
        """Run economic_calendar.py and parse output"""
        try:
            cmd = [sys.executable, str(self.scripts_dir / "economic_calendar.py")] + args
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        except Exception as e:
            print(f"  economic_calendar.py error: {e}", file=sys.stderr)
            return None

    # ── Region normalization ──────────────────────────────────

    @staticmethod
    def _macro_region(region: str) -> str:
        """Map a market-registry key (US/ASX/NSE/BSE) onto the macro
        region that economic_calendar.py serves (US/AU/IN). Each maps
        to its own data pipeline."""
        r = (region or "US").upper()
        if r in ("IN", "NSE", "BSE"):
            return "IN"
        if r in ("AU", "ASX"):
            return "AU"
        return "US"

    # ── Monetary Policy Assessment ────────────────────────────

    def _assess_monetary_policy(self, indicators: Dict, region: str = "US") -> Dict:
        """Derive monetary policy stance from policy-rate data.

        Each region has its own central-bank rate key + neutral-rate
        baseline — applying a single threshold scale across countries
        gives wildly wrong reads (e.g. Indian 5% would look "neutral"
        on US thresholds when it's actually moderately accommodative
        for India).
        """
        if region == "IN":
            rate_data = indicators.get("repo_rate", {})
            authority = "RBI"
            # Indian neutral rate is roughly 5–6% historically
            thresholds = {"very_restrictive": 7.5, "restrictive": 6.5,
                          "moderate": 5.5, "neutral": 4.5, "accommodative": 3.5}
        elif region == "AU":
            rate_data = indicators.get("cash_rate", {})
            authority = "RBA"
            # Australian neutral cash rate is roughly 3% (RBA estimate ~2.5–3.5%)
            thresholds = {"very_restrictive": 5.0, "restrictive": 4.0,
                          "moderate": 3.5, "neutral": 2.5, "accommodative": 1.5}
        else:
            rate_data = indicators.get("federal_funds_rate", {})
            authority = "Fed"
            # US neutral rate is roughly 2.5%
            thresholds = {"very_restrictive": 5.0, "restrictive": 4.0,
                          "moderate": 3.0, "neutral": 2.0, "accommodative": 1.0}

        rate = rate_data.get("value")
        trend = rate_data.get("trend", "unknown")

        if rate is None:
            return {
                "stance": "unknown",
                "authority": authority,
                "rate": None,
                "detail": f"{authority} rate data unavailable",
            }

        if rate >= thresholds["very_restrictive"]:
            stance = "very restrictive"
        elif rate >= thresholds["restrictive"]:
            stance = "restrictive"
        elif rate >= thresholds["moderate"]:
            stance = "moderately restrictive" if trend != "declining" else "easing"
        elif rate >= thresholds["neutral"]:
            stance = "neutral"
        elif rate >= thresholds["accommodative"]:
            stance = "accommodative"
        else:
            stance = "very accommodative"

        if trend == "declining" and "restrictive" in stance:
            detail = f"Rate at {rate}% but declining — {authority} in easing cycle"
        elif trend == "rising":
            detail = f"Rate at {rate}% and rising — {authority} tightening"
        else:
            detail = f"Rate at {rate}%, trend: {trend}"

        out = {
            "stance": stance,
            "authority": authority,
            "rate": rate,
            "trend": trend,
            "detail": detail,
            "as_of": rate_data.get("as_of") or rate_data.get("date"),
            "source": rate_data.get("source"),
        }
        for k in ("effective_since", "last_change_pp", "moves_last_12m", "net_change_12m_pp"):
            if rate_data.get(k) is not None:
                out[k] = rate_data[k]
        return out

    # ── Inflation Assessment ──────────────────────────────────

    def _assess_inflation(self, indicators: Dict, region: str = "US") -> Dict:
        """Derive inflation regime from real CPI and inflation data.

        Region-aware target bands: US Fed targets 2%, RBI targets 4% (±2%).
        """
        cpi = indicators.get("cpi", {})
        inf = indicators.get("inflation_rate", {})

        cpi_trend = cpi.get("trend", "unknown")
        inf_value = inf.get("value")

        if inf_value is None and cpi_trend == "unknown":
            return {"regime": "unknown", "detail": "Inflation data unavailable"}

        # Region-specific thresholds
        if region == "IN":
            # RBI tolerance band: 2–6%, target 4%
            high, above, near_low, low = 7.0, 6.0, 2.0, 2.0
            anchor = "RBI band 2–6%, target 4%"
        elif region == "AU":
            # RBA target band: 2–3%
            high, above, near_low, low = 4.0, 3.0, 2.0, 2.0
            anchor = "RBA target 2–3%"
        else:
            # Fed target: 2%
            high, above, near_low, low = 5.0, 3.0, 1.5, 1.5
            anchor = "Fed target 2%"

        if inf_value is not None:
            if inf_value > high:
                regime = "high inflation"
            elif inf_value > above:
                regime = "above target"
            elif inf_value > near_low:
                regime = "near target"
            else:
                regime = "low inflation"
        else:
            regime = "CPI " + cpi_trend

        detail = (
            f"Inflation: {inf_value}% ({anchor})"
            if inf_value is not None
            else f"CPI trend: {cpi_trend} ({anchor})"
        )
        result = {
            "regime": regime,
            "trend": cpi_trend,
            "value": inf_value,
            "anchor": anchor,
            "detail": detail,
        }

        # When RBA-specific measures are available, surface them so the
        # agent can reason about underlying vs headline vs monthly. The
        # monthly indicator is volatile; the trimmed mean is what RBA
        # actually targets policy on.
        if inf.get("date"):
            result["as_of"] = inf.get("period") or inf.get("date")

        # When RBA-specific measures are available, surface them so the
        # agent can reason about underlying vs headline. The trimmed mean
        # is what the RBA sets policy on; monthly prints are noisier.
        if region == "AU":
            extras = {}
            dates = {}
            for key, label in (("cpi_trimmed_mean", "trimmed_mean"),
                               ("cpi_trimmed_mean_quarterly", "trimmed_mean_quarterly"),
                               ("cpi_quarterly", "quarterly_headline")):
                m = indicators.get(key, {})
                if m.get("value") is not None:
                    extras[label] = m["value"]
                    dates[label] = m.get("period") or m.get("date")
            if extras:
                result["extra_measures"] = extras
                result["extra_measure_dates"] = dates
                src = (inf.get("source") or "")
                if src.startswith("RBA"):
                    result["note"] = (
                        f"Primary value is {src} (ABS monthly CPI unavailable this run)."
                    )
                else:
                    result["note"] = (
                        "Primary value is ABS monthly all-groups CPI. The RBA sets "
                        "policy on the trimmed mean (extra_measures.trimmed_mean)."
                    )

        return result

    # ── Growth Outlook ────────────────────────────────────────

    def _assess_growth(self, indicators: Dict, region: str = "US") -> Dict:
        """Derive growth outlook from GDP and unemployment.

        Unemployment is only reliably available for the US and AU on the
        free tier — for India the assessment falls back to GDP trend alone.
        """
        gdp = indicators.get("real_gdp", {})
        unemp = indicators.get("unemployment_rate", {})
        unemp_val = unemp.get("value")
        gdp_trend = gdp.get("trend", "unknown")
        gdp_unit = gdp.get("unit", "")
        gdp_value = gdp.get("value")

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

        # Region-aware GDP YoY% thresholds. Mature economies (US/AU) have
        # a much lower trend rate than emerging India, so the same level
        # signals different things.
        if gdp_unit == "% YoY" and gdp_value is not None:
            if region == "IN":
                # India trend ~6-7%, anything below 3% is slowing
                if gdp_value > 6:
                    outlook = "strong"
                elif gdp_value > 3:
                    outlook = "moderate"
                elif gdp_value > 0:
                    outlook = "slowing"
                else:
                    outlook = "recessionary"
            else:
                # US/AU trend ~2-3%
                if gdp_value > 3:
                    outlook = "strong"
                elif gdp_value > 1.5:
                    outlook = "moderate"
                elif gdp_value > 0:
                    outlook = "slowing"
                else:
                    outlook = "recessionary"

        out = {
            "outlook": outlook,
            "gdp_trend": gdp_trend,
            "gdp_value": gdp_value,
            "gdp_unit": gdp_unit,
            "gdp_as_of": gdp.get("period") or gdp.get("date"),
            "unemployment": unemp_val,
            "unemployment_as_of": unemp.get("period") or unemp.get("date"),
            "unemployment_trend": unemp.get("trend"),
            "labor_market": labor,
        }
        if gdp.get("qoq_pct") is not None:
            out["gdp_qoq_pct"] = gdp["qoq_pct"]
        return out

    # ── Yield Curve Signal ────────────────────────────────────

    def _assess_yield_curve(self, indicators: Dict) -> Dict:
        """Assess yield curve shape from real bond/treasury data.

        Works for any region that populates `yield_curve_spread` in
        the indicators dict — currently US (via Alpha Vantage Treasury
        2Y/10Y) and AU (via RBA F2 govt bonds 2Y/10Y). India has no
        yield-curve data on the free tier so it falls through to
        'unavailable'.
        """
        spread_data = indicators.get("yield_curve_spread", {})
        t10 = (
            indicators.get("treasury_10y", {}).get("value")
            or indicators.get("gov_10y", {}).get("value")
        )
        t2 = (
            indicators.get("treasury_2y", {}).get("value")
            or indicators.get("govt_bonds", {}).get("2y", {}).get("value")
        )
        spread = spread_data.get("value")

        if spread is None:
            return {
                "signal": "unavailable",
                "detail": "Yield-curve data not available for this region",
            }

        # AU's spread_data already includes a "signal" string from rba_data;
        # honour it when present so the AU phrasing comes through.
        signal = spread_data.get("signal")
        if not signal:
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
            "long_yield_10y": t10,
            "short_yield_2y": t2,
            "source": spread_data.get("source", "Alpha Vantage / Treasury"),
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

    def _assess_sector_performance(self, region: str = "US") -> Dict:
        """Measure real sector performance from ETF returns.

        Args:
            region: Market key from market_registry.MARKETS (US/ASX/NSE/BSE).
                    Falls back to US sectors if the region has no
                    sector ETFs registered.
        """
        market = MARKETS.get(region.upper())
        sectors = (market or MARKETS["US"]).get("sector_etfs") or self.SECTOR_ETFS
        if not sectors:
            sectors = self.SECTOR_ETFS

        print(f"  Fetching sector ETF performance ({region})...", file=sys.stderr)
        results = {}

        for sector, etf in sectors.items():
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

    def analyze(self, region: str = "US") -> Dict:
        """Full macro analysis using real data.

        Region routing: US/ASX → Alpha Vantage indicators (Fed, CPI, GDP).
        IN / NSE / BSE → FRED for India CPI / repo rate / GDP. ASX has
        no dedicated free macro provider so the US backdrop is used.
        """
        macro_region = self._macro_region(region)
        print(
            f"  Running macro analysis with real data "
            f"(symbol-region={region}, macro-region={macro_region})...",
            file=sys.stderr,
        )

        # Step 1: Get economic indicators for the macro region
        econ_data = self._run_econ_calendar([
            "--all", "--days", "7", "--region", macro_region,
        ])
        indicators = econ_data.get("indicators", {}) if econ_data else {}
        vix_data = econ_data.get("vix") if econ_data else None
        earnings_data = econ_data.get("earnings_calendar", {}) if econ_data else {}

        # Step 2: Assess each macro component (region-aware)
        monetary = self._assess_monetary_policy(indicators, region=macro_region)
        inflation = self._assess_inflation(indicators, region=macro_region)
        growth = self._assess_growth(indicators, region=macro_region)
        yield_curve = self._assess_yield_curve(indicators)
        vix_regime = self._assess_volatility_regime(vix_data)

        # Step 3: Real sector performance for the chosen (symbol) region
        sector_performance = self._assess_sector_performance(region)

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

        # Data quality summary — explicit so consumers can detect when
        # an indicator is missing rather than silently treating it as
        # "neutral/unknown". For non-US regions especially, missing data
        # must NEVER be filled in with US figures — surfacing the gaps
        # here is the contract.
        data_quality = {
            "monetary_policy": "ok" if monetary.get("rate") is not None else "missing",
            "inflation":       "ok" if inflation.get("value") is not None else "missing",
            "growth":          "ok" if growth.get("gdp_value") is not None or growth.get("unemployment") is not None else "missing",
            "yield_curve":     "ok" if yield_curve.get("spread") is not None else "missing",
            "volatility":      "ok" if vix_regime.get("vix") is not None else "missing",
        }
        missing_signals = [k for k, v in data_quality.items() if v == "missing"]

        # Pull region-specific economic calendar events too. For non-US
        # regions this is where you find upcoming RBA decisions, RBI
        # meetings, AU CPI prints, etc.
        upcoming_events = econ_data.get("economic_calendar", {}) if econ_data else {}

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": datetime.now().isoformat(),
            "region": region,
            "macro_region": macro_region,
            "data_source": (
                "FRED + Finnhub + yfinance (India macro)" if macro_region == "IN"
                else "RBA + ABS + FRED + Finnhub + yfinance (Australia macro)" if macro_region == "AU"
                else "Alpha Vantage + Finnhub + yfinance (US macro)"
            ),
            "data_quality": data_quality,
            "missing_signals": missing_signals,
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
            "upcoming_economic_events": {
                "country": macro_region,
                "count": upcoming_events.get("count", 0),
                "events": upcoming_events.get("events", [])[:15],
                "status": upcoming_events.get("status", "unknown"),
                "feed_covers_to": upcoming_events.get("feed_covers_to"),
                "next_central_bank_decision": upcoming_events.get("next_central_bank_decision"),
                "notes": upcoming_events.get("notes", []),
            },
            "held_earnings": {
                "symbols": earnings_data.get("symbols", []),
                "events": earnings_data.get("events", []),
            },
            "raw_indicators": indicators,
        }


def main():
    parser = argparse.ArgumentParser(description="Macro analysis — real data")
    parser.add_argument("--analyze", action="store_true", help="Full macro analysis")
    parser.add_argument("--sector-impact", action="store_true", help="Sector performance only")
    parser.add_argument("--regime-detection", action="store_true", help="Regime signals only")
    parser.add_argument(
        "--region",
        default="US",
        choices=["US", "ASX", "NSE", "BSE"],
        help="Region for sector-ETF performance (default: US — uses XL* SPDRs)",
    )

    args = parser.parse_args()
    analyzer = MacroAnalyzer()

    try:
        result = analyzer.analyze(region=args.region)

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
