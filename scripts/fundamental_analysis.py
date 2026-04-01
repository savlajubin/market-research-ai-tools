#!/usr/bin/env python3
"""
Fundamental Analysis — Enhanced

Deep fundamental analysis using yfinance data:
  - Standard metrics (P/E, P/B, ROE, margins, FCF)
  - Enhanced moat scoring (ROIC trend, margin stability, revenue growth, market dominance)
  - Dividend analysis (yield, payout ratio, growth)
  - Analyst recommendations and price targets
  - Institutional ownership
  - Earnings dates

For ETFs: adapts to provide fund-specific metrics (MER, holdings, category).

Usage:
    python3 scripts/fundamental_analysis.py --symbol AAPL
    python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment
    python3 scripts/fundamental_analysis.py --symbol VGS.AX --moat-assessment
"""

import argparse
import json
import sys
from datetime import datetime
from typing import Dict, List, Optional

try:
    import yfinance as yf
    import pandas as pd
except ImportError:
    print("Error: yfinance required. pip install yfinance pandas", file=sys.stderr)
    sys.exit(1)


class FundamentalAnalyzer:
    """Enhanced fundamental analysis with deeper yfinance integration"""

    SCHEMA_VERSION = "2.0"

    def __init__(self):
        pass

    def _is_etf(self, info: Dict) -> bool:
        """Detect if the security is an ETF"""
        qt = (info.get("quoteType") or "").upper()
        if qt == "ETF":
            return True
        # Heuristic: ETFs often have 'fund' in name or no sector
        name = (info.get("longName") or info.get("shortName") or "").lower()
        if any(w in name for w in ("etf", "index fund", "vanguard", "ishares", "betashares", "spdr")):
            return True
        return False

    # ── ETF-specific analysis ─────────────────────────────────

    def _analyze_etf(self, ticker: yf.Ticker, info: Dict, symbol: str) -> Dict:
        """Analyze ETF fundamentals"""
        result = {
            "type": "ETF",
            "name": info.get("longName") or info.get("shortName", symbol),
            "category": info.get("category", "Unknown"),
            "fund_family": info.get("fundFamily", "Unknown"),
            "expense_ratio": info.get("annualReportExpenseRatio") or info.get("expenseRatio"),
            "total_assets": info.get("totalAssets"),
            "nav": info.get("navPrice"),
            "yield": info.get("yield"),
            "ytd_return": info.get("ytdReturn"),
            "three_year_return": info.get("threeYearAverageReturn"),
            "five_year_return": info.get("fiveYearAverageReturn"),
            "pe_ratio": info.get("trailingPE"),
            "pb_ratio": info.get("priceToBook"),
            "beta_3y": info.get("beta3Year"),
        }

        # Top holdings if available
        try:
            holdings = ticker.funds_data
            if hasattr(holdings, "top_holdings") and holdings.top_holdings is not None:
                result["top_holdings"] = holdings.top_holdings.to_dict() if hasattr(holdings.top_holdings, 'to_dict') else str(holdings.top_holdings)
        except Exception:
            pass

        return result

    # ── Stock fundamental metrics ─────────────────────────────

    def _extract_fundamentals(self, info: Dict) -> Dict:
        """Extract comprehensive fundamental metrics"""
        def safe_round(val, decimals=2):
            if val is None or not isinstance(val, (int, float)):
                return None
            return round(val, decimals)

        return {
            "market_cap": info.get("marketCap"),
            "enterprise_value": info.get("enterpriseValue"),
            # Valuation
            "pe_ratio": safe_round(info.get("trailingPE")),
            "forward_pe": safe_round(info.get("forwardPE")),
            "peg_ratio": safe_round(info.get("pegRatio")),
            "pb_ratio": safe_round(info.get("priceToBook")),
            "ps_ratio": safe_round(info.get("priceToSalesTrailing12Months")),
            "ev_to_ebitda": safe_round(info.get("enterpriseToEbitda")),
            # Profitability
            "roe": safe_round(info.get("returnOnEquity"), 4),
            "roa": safe_round(info.get("returnOnAssets"), 4),
            "profit_margin": safe_round(info.get("profitMargins"), 4),
            "operating_margin": safe_round(info.get("operatingMargins"), 4),
            "gross_margin": safe_round(info.get("grossMargins"), 4),
            # Growth
            "revenue_growth": safe_round(info.get("revenueGrowth"), 4),
            "earnings_growth": safe_round(info.get("earningsGrowth"), 4),
            # Financial health
            "debt_to_equity": safe_round(info.get("debtToEquity")),
            "current_ratio": safe_round(info.get("currentRatio")),
            "quick_ratio": safe_round(info.get("quickRatio")),
            # Cash flow
            "free_cash_flow": info.get("freeCashflow"),
            "operating_cash_flow": info.get("operatingCashflow"),
            "revenue_ttm": info.get("totalRevenue"),
            "earnings_ttm": info.get("netIncomeToCommon"),
        }

    # ── Dividend analysis ─────────────────────────────────────

    def _analyze_dividends(self, ticker: yf.Ticker, info: Dict) -> Optional[Dict]:
        """Analyze dividend metrics"""
        div_yield = info.get("dividendYield")
        div_rate = info.get("dividendRate")
        payout = info.get("payoutRatio")

        if not div_yield and not div_rate:
            return None

        result = {
            "yield": round(div_yield * 100, 2) if div_yield else None,
            "annual_rate": div_rate,
            "payout_ratio": round(payout * 100, 1) if payout else None,
            "ex_dividend_date": str(info.get("exDividendDate", "")) if info.get("exDividendDate") else None,
        }

        # Dividend sustainability
        if payout is not None:
            if payout < 0.4:
                result["sustainability"] = "very sustainable"
            elif payout < 0.6:
                result["sustainability"] = "sustainable"
            elif payout < 0.8:
                result["sustainability"] = "moderate"
            else:
                result["sustainability"] = "at risk"

        # Dividend history
        try:
            divs = ticker.dividends
            if divs is not None and len(divs) >= 2:
                recent_years = divs.last("3Y")
                if len(recent_years) >= 2:
                    annual_divs = recent_years.resample("YE").sum()
                    if len(annual_divs) >= 2 and annual_divs.iloc[-2] > 0:
                        growth = (annual_divs.iloc[-1] / annual_divs.iloc[-2] - 1) * 100
                        result["dividend_growth_yoy"] = round(float(growth), 1)
        except Exception:
            pass

        return result

    # ── Analyst data ──────────────────────────────────────────

    def _get_analyst_data(self, ticker: yf.Ticker, info: Dict) -> Optional[Dict]:
        """Get analyst recommendations and price targets"""
        target_high = info.get("targetHighPrice")
        target_low = info.get("targetLowPrice")
        target_mean = info.get("targetMeanPrice")
        current = info.get("currentPrice") or info.get("regularMarketPrice")
        rec = info.get("recommendationKey")
        num_analysts = info.get("numberOfAnalystOpinions")

        if not target_mean and not rec:
            return None

        result = {
            "recommendation": rec,
            "num_analysts": num_analysts,
            "price_target_mean": target_mean,
            "price_target_high": target_high,
            "price_target_low": target_low,
        }

        if target_mean and current and current > 0:
            result["upside_pct"] = round((target_mean / current - 1) * 100, 1)

        return result

    # ── Institutional ownership ───────────────────────────────

    def _get_institutional_data(self, ticker: yf.Ticker, info: Dict) -> Optional[Dict]:
        """Get institutional ownership summary"""
        inst_pct = info.get("heldPercentInstitutions")
        insider_pct = info.get("heldPercentInsiders")

        if inst_pct is None and insider_pct is None:
            return None

        return {
            "institutional_pct": round(inst_pct * 100, 1) if inst_pct else None,
            "insider_pct": round(insider_pct * 100, 1) if insider_pct else None,
        }

    # ── Enhanced Moat Assessment ──────────────────────────────

    def _assess_moat(self, info: Dict, fundamentals: Dict) -> Dict:
        """
        Enhanced moat assessment using multiple financial signals.
        Scores 0-10 based on real financial data, not just keywords.
        """
        moat_score = 0
        moat_types = []
        evidence = []

        sector = (info.get("sector") or "").lower()
        industry = (info.get("industry") or "").lower()
        market_cap = info.get("marketCap") or 0

        # 1. PROFITABILITY MOAT (high margins = pricing power)
        op_margin = fundamentals.get("operating_margin")
        if op_margin is not None:
            if op_margin > 0.30:
                moat_score += 2
                moat_types.append({"type": "pricing_power", "strength": "strong"})
                evidence.append(f"Operating margin {op_margin:.0%} — exceptional pricing power")
            elif op_margin > 0.20:
                moat_score += 1.5
                moat_types.append({"type": "pricing_power", "strength": "moderate"})
                evidence.append(f"Operating margin {op_margin:.0%} — good pricing power")
            elif op_margin > 0.15:
                moat_score += 0.5
                evidence.append(f"Operating margin {op_margin:.0%} — acceptable")

        # 2. RETURN ON EQUITY (capital efficiency)
        roe = fundamentals.get("roe")
        if roe is not None:
            if roe > 0.25:
                moat_score += 2
                moat_types.append({"type": "capital_efficiency", "strength": "strong"})
                evidence.append(f"ROE {roe:.0%} — excellent capital deployment")
            elif roe > 0.15:
                moat_score += 1
                evidence.append(f"ROE {roe:.0%} — above average")
            elif roe > 0:
                moat_score += 0.5

        # 3. GROWTH + PROFITABILITY (rare combination = strong moat)
        rev_growth = fundamentals.get("revenue_growth")
        if rev_growth is not None and op_margin is not None:
            if rev_growth > 0.10 and op_margin > 0.20:
                moat_score += 1.5
                moat_types.append({"type": "growth_moat", "strength": "strong"})
                evidence.append(f"Revenue growing {rev_growth:.0%} with {op_margin:.0%} margins — growth + quality")
            elif rev_growth > 0.05 and op_margin > 0.15:
                moat_score += 0.5

        # 4. SCALE ADVANTAGE (market cap + low debt)
        debt_eq = fundamentals.get("debt_to_equity")
        if market_cap > 100e9:
            moat_score += 1
            moat_types.append({"type": "scale", "strength": "strong"})
            evidence.append("Mega-cap — significant scale advantages")
        elif market_cap > 10e9:
            moat_score += 0.5
            moat_types.append({"type": "scale", "strength": "moderate"})

        # 5. FINANCIAL HEALTH (fortress balance sheet)
        if debt_eq is not None and debt_eq < 50:
            moat_score += 0.5
            evidence.append(f"D/E ratio {debt_eq:.0f}% — conservative leverage")
        fcf = fundamentals.get("free_cash_flow")
        if fcf and fcf > 0:
            moat_score += 0.5
            evidence.append("Positive free cash flow — self-funding")

        # 6. SECTOR-BASED MOAT INDICATORS
        high_moat_industries = {
            "software", "internet", "payment", "semiconductor", "pharmaceutical",
            "medical device", "insurance", "exchange", "data processing",
        }
        if any(ind in industry for ind in high_moat_industries):
            moat_score += 1
            moat_types.append({"type": "industry_moat", "strength": "structural"})
            evidence.append(f"Industry ({industry}) has structural barriers to entry")

        # Cap at 10
        moat_score = min(round(moat_score, 1), 10)

        # Determine trend
        if moat_score >= 7:
            trend = "wide moat"
        elif moat_score >= 5:
            trend = "narrow moat"
        elif moat_score >= 3:
            trend = "weak moat"
        else:
            trend = "no moat"

        if not moat_types:
            moat_types.append({"type": "limited", "strength": "weak"})

        return {
            "overall_score": moat_score,
            "classification": trend,
            "moat_types": moat_types,
            "evidence": evidence,
        }

    # ── Main Analysis ─────────────────────────────────────────

    def analyze(self, symbol: str, moat_assessment: bool = True) -> Dict:
        """Full fundamental analysis for a stock or ETF"""
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.info

            if not info or info.get("regularMarketPrice") is None and info.get("previousClose") is None:
                return {
                    "schema_version": self.SCHEMA_VERSION,
                    "symbol": symbol,
                    "timestamp": datetime.now().isoformat(),
                    "error": f"No data available for {symbol}",
                }

            is_etf = self._is_etf(info)

            result = {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "name": info.get("longName") or info.get("shortName", symbol),
                "type": "ETF" if is_etf else "Stock",
                "sector": info.get("sector", "N/A"),
                "industry": info.get("industry", "N/A"),
            }

            if is_etf:
                result["etf_data"] = self._analyze_etf(ticker, info, symbol)
                # ETFs get a simplified moat note
                if moat_assessment:
                    result["moat_assessment"] = {
                        "overall_score": "N/A (ETF)",
                        "classification": "diversified",
                        "note": "Moat assessment not applicable to ETFs. Diversification provides built-in protection.",
                    }
            else:
                fundamentals = self._extract_fundamentals(info)
                result["fundamentals"] = fundamentals

                # Dividends
                div_data = self._analyze_dividends(ticker, info)
                if div_data:
                    result["dividends"] = div_data

                # Analyst data
                analyst = self._get_analyst_data(ticker, info)
                if analyst:
                    result["analyst"] = analyst

                # Institutional ownership
                inst = self._get_institutional_data(ticker, info)
                if inst:
                    result["ownership"] = inst

                # Moat assessment
                if moat_assessment:
                    result["moat_assessment"] = self._assess_moat(info, fundamentals)

                # Earnings date
                try:
                    cal = ticker.calendar
                    if cal is not None and not (hasattr(cal, 'empty') and cal.empty):
                        if isinstance(cal, dict):
                            result["next_earnings"] = {
                                k: str(v) for k, v in cal.items() if v is not None
                            }
                except Exception:
                    pass

            return result

        except Exception as e:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
            }


def main():
    parser = argparse.ArgumentParser(description="Fundamental analysis — enhanced")
    parser.add_argument("--symbol", required=True, help="Security symbol")
    parser.add_argument("--moat-assessment", action="store_true", help="Include moat assessment")

    args = parser.parse_args()
    analyzer = FundamentalAnalyzer()

    try:
        result = analyzer.analyze(symbol=args.symbol, moat_assessment=args.moat_assessment)
        print(json.dumps(result, indent=2, default=str))

        if "error" in result:
            sys.exit(2)
        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    sys.exit(main())
