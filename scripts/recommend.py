#!/usr/bin/env python3
"""
Investment Recommendation Engine — Enhanced

Comprehensive analysis combining:
  - Market data (yfinance)
  - Technical analysis (SMA, RSI, MACD)
  - Fundamental analysis with enhanced moat scoring
  - Risk assessment with Sortino ratio
  - Macro environment (REAL: Fed Funds, VIX, yield curve, sector performance)
  - News sentiment (REAL: NewsAPI + Finnhub)

Symbol routing is market-aware: .AX → ASX (^AXJO benchmark), .NS / .BO →
India (^NSEI / ^BSESN), everything else → US (^GSPC). See
scripts/market_registry.py for the full mapping.

Usage:
    python3 scripts/recommend.py --symbol AAPL --action analyze
    python3 scripts/recommend.py --symbol VAS.AX --amount 10000 --action recommend
    python3 scripts/recommend.py --symbol ATGL.NS --action analyze
    python3 scripts/recommend.py --symbols "AAPL,VGS.AX,GOLD.AX" --action compare
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List

# Local import: market registry to route per-symbol macro region
sys.path.insert(0, str(Path(__file__).parent))
from market_registry import resolve as resolve_market, MARKETS  # noqa: E402


class RecommendationEngine:
    """Generates recommendations using all toolkit components including macro + news"""

    def __init__(self):
        self.scripts_dir = Path(__file__).parent

    def _run_script(self, script_name: str, args: List[str]) -> Dict:
        """Run a toolkit script and return JSON output"""
        try:
            cmd = [sys.executable, str(self.scripts_dir / script_name)] + args
            result = subprocess.run(cmd, capture_output=True, text=True, check=True)
            return json.loads(result.stdout)
        except subprocess.CalledProcessError as e:
            return {"error": f"Script failed: {e.stderr[:200]}"}
        except json.JSONDecodeError:
            return {"error": "Invalid JSON output"}
        except Exception as e:
            return {"error": str(e)}

    def analyze_symbol(self, symbol: str) -> Dict:
        """Comprehensive analysis of a symbol including macro and sentiment"""
        print(f"  Analyzing {symbol}...", file=sys.stderr)

        # Resolve symbol → market region for macro / default broker info
        market_info = resolve_market(symbol)
        region = next(
            (k for k, v in MARKETS.items() if v is market_info),
            "US",
        )
        default_broker = market_info["default_broker"]
        local_currency = market_info["currency"]

        # 1. Market data
        print("  [1/6] Market data...", file=sys.stderr)
        market_data = self._run_script("market_data.py", ["--symbol", symbol, "--use-cache"])
        if "error" in market_data:
            return {"symbol": symbol, "error": f"Market data unavailable: {market_data['error']}"}

        # 2. Technical analysis
        print("  [2/6] Technical analysis...", file=sys.stderr)
        technical = self._run_script("technical_analysis.py", ["--symbol", symbol])

        # 3. Fundamental + moat
        print("  [3/6] Fundamentals & moat...", file=sys.stderr)
        fundamental = self._run_script("fundamental_analysis.py", ["--symbol", symbol, "--moat-assessment"])

        # 4. Risk assessment
        print("  [4/6] Risk assessment...", file=sys.stderr)
        risk = self._run_script("risk_assessment.py", ["--symbol", symbol, "--position-size"])

        # 5. Macro environment (real data) — region-aware sector ETFs
        print(f"  [5/6] Macro environment (region={region})...", file=sys.stderr)
        macro = self._run_script("macro_analysis.py", ["--analyze", "--region", region])

        # 6. News sentiment (real data, region-biased domains)
        print("  [6/6] News sentiment...", file=sys.stderr)
        news = self._run_script("news_fetcher.py", ["--symbol", symbol, "--days", "3"])

        # Generate recommendation
        return self._generate_recommendation(
            symbol=symbol,
            region=region,
            default_broker=default_broker,
            local_currency=local_currency,
            market_data=market_data,
            technical=technical,
            fundamental=fundamental,
            risk=risk,
            macro=macro,
            news=news,
        )

    def _generate_recommendation(
        self, symbol: str, region: str, default_broker: str, local_currency: str,
        market_data: Dict, technical: Dict,
        fundamental: Dict, risk: Dict, macro: Dict, news: Dict,
    ) -> Dict:
        """Generate recommendation integrating all data sources"""

        price = market_data.get("price", 0)
        trend = technical.get("trend", "neutral")

        # Moat — handle both stocks and ETFs
        moat_data = fundamental.get("moat_assessment", {})
        moat_score = moat_data.get("overall_score", 0)
        is_etf = fundamental.get("type") == "ETF"
        if is_etf:
            moat_score = 7  # ETFs get default "good" — diversification IS the moat

        # Risk metrics
        risk_metrics = risk.get("risk_metrics", {})
        volatility = risk_metrics.get("volatility_annual", 0)
        max_drawdown = abs(risk_metrics.get("max_drawdown", 0))
        current_drawdown = abs(risk_metrics.get("current_drawdown", 0))
        sharpe = risk_metrics.get("sharpe_ratio", 0)
        sortino = risk_metrics.get("sortino_ratio", 0)
        warnings = risk.get("warnings", [])
        recommended_pct = risk.get("position_sizing", {}).get("recommended_pct", 5.0)

        # Macro signals
        macro_env = macro.get("macro_environment", {})
        monetary_stance = macro_env.get("monetary_policy", {}).get("stance", "unknown")
        vix_level = macro_env.get("volatility", {}).get("level", "normal")
        vix_value = macro_env.get("volatility", {}).get("vix", 0)
        yield_signal = macro_env.get("yield_curve", {}).get("signal", "unknown")
        regime_signals = macro.get("regime_signals", [])
        macro_risks = macro.get("key_risks", [])

        # News sentiment
        sentiment = news.get("sentiment", {})
        sentiment_score = sentiment.get("score", 0)
        sentiment_label = sentiment.get("label", "neutral")

        # ── Decision Logic ──────────────────────────────────

        action = "HOLD"
        confidence = "medium"
        rationale = []
        score = 0  # -10 to +10 scoring

        # Moat factor
        if moat_score >= 7:
            score += 3
            rationale.append(f"Strong moat ({moat_score}/10)")
        elif moat_score >= 5:
            score += 1
            rationale.append(f"Moderate moat ({moat_score}/10)")
        else:
            score -= 3
            rationale.append(f"Weak moat ({moat_score}/10) — capital at risk")

        # Technical factor
        if trend == "bullish":
            score += 2
            rationale.append("Bullish technical trend")
        elif trend == "bearish":
            score -= 1
            rationale.append("Bearish trend (but may be good entry for long-term)")

        # Valuation (if stock)
        if not is_etf:
            pe = fundamental.get("fundamentals", {}).get("pe_ratio")
            if pe and pe < 15:
                score += 1
                rationale.append(f"Attractively valued (P/E {pe})")
            elif pe and pe > 35:
                score -= 1
                rationale.append(f"Expensive valuation (P/E {pe})")

            # Analyst consensus
            analyst_rec = fundamental.get("analyst", {}).get("recommendation", "")
            upside = fundamental.get("analyst", {}).get("upside_pct", 0)
            if analyst_rec in ("buy", "strongBuy") and upside > 10:
                score += 1
                rationale.append(f"Analysts say {analyst_rec} — {upside}% upside")

        # Risk factor
        if volatility > 0.30:
            score -= 2
            rationale.append(f"HIGH volatility ({volatility:.1%})")
        elif volatility > 0.25:
            score -= 1
            rationale.append(f"Elevated volatility ({volatility:.1%})")

        if max_drawdown > 0.30:
            score -= 2
            rationale.append(f"Excessive drawdown risk ({max_drawdown:.1%})")

        # Macro factor
        if vix_value >= 30:
            score -= 1
            rationale.append(f"VIX at {vix_value} — fear elevated")
        if "inverted_yield_curve" in regime_signals:
            score -= 1
            rationale.append("Yield curve inverted — recession risk")
        if monetary_stance in ("easing", "accommodative", "very accommodative"):
            score += 1
            rationale.append(f"Monetary policy: {monetary_stance} — supportive")

        # Sentiment factor
        if sentiment_score < -0.3:
            score -= 1
            rationale.append(f"News sentiment bearish ({sentiment_score})")
        elif sentiment_score > 0.3:
            score += 1
            rationale.append(f"News sentiment bullish ({sentiment_score})")

        # Current drawdown opportunity
        if current_drawdown > 0.15 and moat_score >= 6:
            score += 1
            rationale.append(f"Currently {current_drawdown:.0%} below peak — potential buying opportunity")

        # ── Final Decision ──────────────────────────────────
        if score >= 4:
            action = "STRONG BUY"
            confidence = "high"
        elif score >= 2:
            action = "BUY"
            confidence = "medium" if vix_value < 25 else "low"
        elif score >= 0:
            action = "HOLD"
            confidence = "medium"
        elif score >= -2:
            action = "HOLD — CAUTION"
            confidence = "low"
        else:
            action = "AVOID"
            confidence = "high"

        # Override: reject if drawdown exceeds threshold
        if max_drawdown > self._get_param("max_drawdown_threshold", 0.30) and not is_etf:
            action = "AVOID"
            rationale.append("REJECTED: Max drawdown exceeds threshold")

        return {
            "schema_version": "2.0",
            "timestamp": datetime.now().isoformat(),
            "symbol": symbol,
            "market": region,
            "currency": local_currency,
            "action": action,
            "confidence": confidence,
            "score": score,
            "price": price,
            "analysis": {
                "technical": {
                    "trend": trend,
                    "rsi": technical.get("indicators", {}).get("rsi_14"),
                    "support": technical.get("support_levels", []),
                    "resistance": technical.get("resistance_levels", []),
                },
                "fundamental": {
                    "type": "ETF" if is_etf else "Stock",
                    "moat_score": moat_score,
                    "moat_classification": moat_data.get("classification", "N/A"),
                    "sector": fundamental.get("sector", "Unknown"),
                    "pe_ratio": fundamental.get("fundamentals", {}).get("pe_ratio") if not is_etf else fundamental.get("etf_data", {}).get("pe_ratio"),
                    "analyst": fundamental.get("analyst"),
                    "dividends": fundamental.get("dividends"),
                },
                "risk": {
                    "volatility": volatility,
                    "max_drawdown": max_drawdown,
                    "current_drawdown": current_drawdown,
                    "sharpe_ratio": sharpe,
                    "sortino_ratio": sortino,
                    "recommended_position_pct": recommended_pct,
                    "warnings": warnings,
                },
                "macro": {
                    "monetary_policy": monetary_stance,
                    "vix": vix_value,
                    "vix_level": vix_level,
                    "yield_curve": yield_signal,
                    "regime_signals": regime_signals,
                    "risk_count": len(macro_risks),
                },
                "sentiment": {
                    "score": sentiment_score,
                    "label": sentiment_label,
                    "article_count": sentiment.get("sample_size", 0),
                },
            },
            "execution": {
                "default_broker": default_broker,
                "currency": local_currency,
                "note": (
                    "Routing is market-based: ASX → Betashares (AUD), "
                    "US → Interactive Brokers (USD), NSE/BSE → Zerodha (INR). "
                    "Verify fees/charges on your broker's platform before executing."
                ),
            },
            "rationale": rationale,
        }

    def _get_param(self, key: str, default: float) -> float:
        try:
            with open(Path(__file__).parent.parent / "config" / "risk_parameters.json") as f:
                return json.load(f).get(key, default)
        except Exception:
            return default


def main():
    parser = argparse.ArgumentParser(description="Investment recommendation engine — enhanced")
    parser.add_argument("--symbol", help="Security symbol to analyze")
    parser.add_argument("--symbols", help="Comma-separated symbols to compare")
    parser.add_argument("--action", default="analyze", choices=["analyze", "recommend", "compare"])
    parser.add_argument("--amount", type=float, help="Investment amount")

    args = parser.parse_args()

    if not args.symbol and not args.symbols:
        print("Error: Must specify --symbol or --symbols", file=sys.stderr)
        sys.exit(1)

    engine = RecommendationEngine()

    try:
        if args.symbols:
            symbols = [s.strip() for s in args.symbols.split(",")]
            results = []
            for symbol in symbols:
                result = engine.analyze_symbol(symbol)
                results.append(result)

            # Sort by score (best first)
            results.sort(key=lambda r: r.get("score", -99), reverse=True)
            print(json.dumps(results, indent=2))
        else:
            result = engine.analyze_symbol(args.symbol)
            print(json.dumps(result, indent=2))

        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    sys.exit(main())
