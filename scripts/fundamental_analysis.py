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
from pathlib import Path
from typing import Dict, List, Optional

try:
    import yfinance as yf
    import pandas as pd
    import numpy as np
except ImportError:
    print("Error: yfinance required. pip install yfinance pandas numpy", file=sys.stderr)
    sys.exit(1)


sys.path.insert(0, str(Path(__file__).resolve().parent))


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
            "yield_pct": round(info["yield"] * 100, 2) if info.get("yield") else None,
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
            "yield": self._dividend_yield_pct(info),
            "yield_unit": "% (annual rate ÷ price)",
            "annual_rate": div_rate,
            "payout_ratio": round(payout * 100, 1) if payout else None,
            "ex_dividend_date": self._epoch_to_date(info.get("exDividendDate")),
        }
        try:
            cal = ticker.calendar
            if isinstance(cal, dict) and cal.get("Dividend Date"):
                result["last_or_next_payment_date"] = str(cal["Dividend Date"])
        except Exception:
            pass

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
                recent_years = divs[divs.index >= divs.index[-1] - pd.DateOffset(years=3)]
                if len(recent_years) >= 2:
                    annual_divs = recent_years.resample("YE").sum()
                    if len(annual_divs) >= 2 and annual_divs.iloc[-2] > 0:
                        growth = (annual_divs.iloc[-1] / annual_divs.iloc[-2] - 1) * 100
                        result["dividend_growth_yoy"] = round(float(growth), 1)
        except Exception:
            pass

        return result

    @staticmethod
    def _epoch_to_date(value) -> Optional[str]:
        """yfinance returns some dates as epoch seconds; give ISO dates."""
        if value in (None, ""):
            return None
        try:
            return datetime.utcfromtimestamp(int(value)).strftime("%Y-%m-%d")
        except (TypeError, ValueError, OverflowError):
            return str(value)

    @staticmethod
    def _dividend_yield_pct(info: Dict) -> Optional[float]:
        """Dividend yield in percent (2.86 means 2.86%).

        yfinance changed `dividendYield` from a fraction to a percent, which
        made the old `× 100` report 286%. Compute it from the annual rate
        and price instead, so it is right whichever convention applies."""
        rate = info.get("dividendRate")
        price = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose")
        if rate and price:
            return round(rate / price * 100, 2)
        trailing = info.get("trailingAnnualDividendYield")  # still a fraction
        if trailing:
            return round(trailing * 100, 2)
        return None

    # ── Earnings: next date and recent track record ───────────

    @staticmethod
    def _earnings_timing(ts) -> str:
        hour = ts.hour
        if hour < 9 or (hour == 9 and ts.minute < 30):
            return "before US market open"
        if hour >= 16:
            return "after US market close"
        return "during US market hours"

    def _earnings(self, ticker: yf.Ticker) -> Optional[Dict]:
        """Next earnings date (with time zone and Sydney time) and the last
        8 reported quarters' estimate vs actual.

        Uses get_earnings_dates (timestamped, US Eastern). `ticker.calendar`
        gives a bare date that can be a day off in Australian terms — ACN's
        17 Dec 08:00 ET report appeared there as 18 Dec."""
        out: Dict = {}
        try:
            ed = ticker.get_earnings_dates(limit=12)
        except Exception:
            ed = None
        if ed is not None and not ed.empty:
            now = pd.Timestamp.now(tz=ed.index.tz)
            future = ed[ed.index > now - pd.Timedelta(hours=12)].sort_index()
            if not future.empty:
                ts = future.index[0]
                row = future.iloc[0]
                est = row.get("EPS Estimate")
                try:
                    sydney = ts.tz_convert("Australia/Sydney")
                    sydney_str = sydney.strftime("%a %d %b %Y %H:%M %Z")
                except Exception:
                    sydney_str = None
                out["next"] = {
                    "date_us": ts.strftime("%Y-%m-%d"),
                    "time_us": ts.strftime("%H:%M %Z"),
                    "weekday_us": ts.strftime("%A"),
                    "timing": self._earnings_timing(ts),
                    "datetime_sydney": sydney_str,
                    "days_away": max(0, (ts.normalize() - now.normalize()).days),
                    "eps_estimate": round(float(est), 2) if pd.notna(est) else None,
                    "source": "yfinance get_earnings_dates",
                }
            past = ed[ed["Reported EPS"].notna()].sort_index(ascending=False).head(8)
            try:
                closes = ticker.history(period="3y", interval="1d")["Close"].dropna()
            except Exception:
                closes = pd.Series(dtype=float)
            quarters = []
            for ts, r in past.iterrows():
                quarters.append({
                    "date": ts.strftime("%Y-%m-%d"),
                    "eps_estimate": round(float(r["EPS Estimate"]), 2) if pd.notna(r["EPS Estimate"]) else None,
                    "eps_actual": round(float(r["Reported EPS"]), 2),
                    "surprise_pct": round(float(r["Surprise(%)"]), 2) if pd.notna(r.get("Surprise(%)")) else None,
                    "price_reaction_pct": self.earnings_reaction(closes, ts),
                })
            if quarters:
                surprises = [q["surprise_pct"] for q in quarters if q["surprise_pct"] is not None]
                moves = [q["price_reaction_pct"] for q in quarters if q["price_reaction_pct"] is not None]
                out["recent_quarters"] = quarters
                out["beat_count"] = sum(1 for x in surprises if x > 0)
                out["quarters_counted"] = len(surprises)
                out["median_surprise_pct"] = round(float(np.median(surprises)), 2) if surprises else None
                if moves:
                    out["reaction"] = {
                        "median_abs_move_pct": round(float(np.median(np.abs(moves))), 2),
                        "largest_drop_pct": round(min(moves), 2),
                        "largest_rise_pct": round(max(moves), 2),
                        "up_count": sum(1 for m in moves if m > 0),
                        "quarters": len(moves),
                        "note": "One-session move on the report: close before the release to close after it.",
                    }

        try:
            cal = ticker.calendar
        except Exception:
            cal = None
        if isinstance(cal, dict):
            nxt = out.setdefault("next", {"source": "yfinance calendar (date only)"})
            if "date_us" not in nxt and cal.get("Earnings Date"):
                d = cal["Earnings Date"]
                d = d[0] if isinstance(d, (list, tuple)) and d else d
                nxt["date_us"] = str(d)
            for k_src, k_out in (("Earnings Average", "eps_estimate"), ("Earnings Low", "eps_low"),
                                 ("Earnings High", "eps_high"), ("Revenue Average", "revenue_estimate")):
                v = cal.get(k_src)
                if v is not None and nxt.get(k_out) is None:
                    nxt[k_out] = round(float(v), 2) if k_out.startswith("eps") else v
        return out or None

    @staticmethod
    def earnings_reaction(closes: pd.Series, ts) -> Optional[float]:
        """% move across the earnings release. Before the open, compare that
        day's close with the prior close; after the close, the next day's
        close with that day's."""
        if closes is None or closes.empty:
            return None
        idx = closes.index
        day = ts.normalize()
        if getattr(idx, "tz", None) is None and getattr(day, "tz", None) is not None:
            day = day.tz_localize(None)
        elif getattr(idx, "tz", None) is not None:
            day = day.tz_convert(idx.tz) if day.tz is not None else day.tz_localize(idx.tz)
        before_open = ts.hour < 9 or (ts.hour == 9 and ts.minute < 30)
        on_or_after = closes[idx.normalize() >= day.normalize()]
        before = closes[idx.normalize() < day.normalize()]
        if on_or_after.empty or before.empty:
            return None
        if before_open:
            prev, post = before.iloc[-1], on_or_after.iloc[0]
        else:
            if len(on_or_after) < 2:
                return None
            prev, post = on_or_after.iloc[0], on_or_after.iloc[1]
        return round((float(post) / float(prev) - 1) * 100, 2)

    @staticmethod
    def merge_action_cache(symbol: str, actions: Optional[pd.DataFrame],
                           cache_dir: Optional[Path] = None) -> Optional[pd.DataFrame]:
        """Union this response with every analyst action seen before.

        Yahoo serves this table from inconsistent backends: one call ran to
        11 Dec, the next stopped at 26 Oct. Keeping what was already seen
        stops a patchy response from erasing recent actions."""
        from paths import CACHE_DIR
        path = (cache_dir or CACHE_DIR) / f"analyst_actions_{symbol}.json"
        def flat(df):
            df = df.copy()
            idx = pd.DatetimeIndex(df.index)
            df.index = idx.tz_localize(None) if idx.tz is not None else idx
            df.index.name = "GradeDate"
            return df.reset_index()

        frames = []
        if actions is not None and not actions.empty:
            frames.append(flat(actions))
        if path.exists():
            try:
                cached = pd.read_json(path, orient="split")
                cached["GradeDate"] = pd.to_datetime(cached["GradeDate"])
                frames.append(cached)
            except (ValueError, KeyError):
                pass
        if not frames:
            return actions
        merged = (pd.concat(frames, ignore_index=True)
                  .drop_duplicates(subset=["GradeDate", "Firm"])
                  .sort_values("GradeDate", ascending=False))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            merged.to_json(path, orient="split", date_format="iso", index=False)
        except OSError:
            pass
        return merged.set_index("GradeDate")

    @staticmethod
    def rating_changes(recs: Optional[pd.DataFrame], actions: Optional[pd.DataFrame],
                       today: Optional[pd.Timestamp] = None, days: int = 30) -> Optional[Dict]:
        """Rating mix now vs three months ago, and each firm's rating or
        target change in the last `days` days."""
        out: Dict = {}
        cols = ["strongBuy", "buy", "hold", "sell", "strongSell"]
        if recs is not None and not recs.empty and "period" in recs.columns:
            by = recs.set_index("period")
            def mix(period):
                if period not in by.index:
                    return None
                row = {c: int(by.loc[period, c]) for c in cols if c in by.columns}
                total = sum(row.values())
                row["buy_share_pct"] = round((row.get("strongBuy", 0) + row.get("buy", 0)) / total * 100, 1) if total else None
                return row
            out["rating_mix"] = {"now": mix("0m"), "three_months_ago": mix("-3m")}

        if actions is not None and not actions.empty:
            today = today if today is not None else pd.Timestamp.now()
            if today.tzinfo is not None:
                today = today.tz_localize(None)
            idx = pd.DatetimeIndex(actions.index)
            if idx.tz is not None:
                idx = idx.tz_localize(None)
            recent = actions[idx >= today - pd.Timedelta(days=days)]
            items, target_moves = [], []
            for ts, r in recent.sort_index(ascending=False).iterrows():
                cur, prior = r.get("currentPriceTarget"), r.get("priorPriceTarget")
                item = {
                    "date": pd.Timestamp(ts).strftime("%Y-%m-%d"),
                    "firm": r.get("Firm"),
                    "action": r.get("Action"),
                    "from_grade": r.get("FromGrade") or None,
                    "to_grade": r.get("ToGrade"),
                    "target_from": float(prior) if pd.notna(prior) and prior else None,
                    "target_to": float(cur) if pd.notna(cur) and cur else None,
                }
                if item["target_from"] and item["target_to"]:
                    target_moves.append(item["target_to"] / item["target_from"] - 1)
                items.append(item)
            out["recent_actions"] = {
                "days": days,
                "count": len(items),
                "upgrades": sum(1 for i in items if i["action"] == "up"),
                "downgrades": sum(1 for i in items if i["action"] == "down"),
                "initiations": sum(1 for i in items if i["action"] == "init"),
                "target_raises": sum(1 for m in target_moves if m > 0),
                "target_cuts": sum(1 for m in target_moves if m < 0),
                "median_target_change_pct": round(float(np.median(target_moves)) * 100, 1) if target_moves else None,
                "items": items,
            }
        return out or None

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

        try:
            actions = self.merge_action_cache(ticker.ticker, ticker.upgrades_downgrades)
            changes = self.rating_changes(ticker.recommendations, actions)
        except Exception:
            changes = None
        if changes:
            result.update(changes)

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

    # ── Long-term view (multi-year consensus EPS) ─────────────

    @staticmethod
    def _num(val) -> Optional[float]:
        try:
            f = float(val)
            return None if pd.isna(f) else f
        except (TypeError, ValueError):
            return None

    def _fiscal_year_ends(self, info: Dict) -> Dict[str, Optional[str]]:
        """Map yfinance estimate periods (0y, +1y) to fiscal year-end dates.
        `nextFiscalYearEnd` is the end of the current (0y) fiscal year."""
        def to_ts(epoch):
            try:
                return pd.Timestamp(int(epoch), unit="s")
            except (TypeError, ValueError):
                return None

        nxt = to_ts(info.get("nextFiscalYearEnd"))
        if nxt is None:
            last = to_ts(info.get("lastFiscalYearEnd"))
            nxt = last + pd.DateOffset(years=1) if last is not None else None
        if nxt is None:
            return {"0y": None, "+1y": None}
        return {
            "0y": nxt.strftime("%Y-%m-%d"),
            "+1y": (nxt + pd.DateOffset(years=1)).strftime("%Y-%m-%d"),
        }

    def _historical_pe(self, ticker: yf.Ticker) -> Optional[Dict]:
        """P/E at each reported fiscal year-end: closing price on that date
        divided by that year's EPS. Uses the reported Diluted EPS row when
        yfinance has it; otherwise net income to common ÷ the average of
        opening and closing share counts (an approximation, flagged)."""
        try:
            inc = ticker.income_stmt
            if inc is None or inc.empty:
                return None
            bal = ticker.balance_sheet
            hist = ticker.history(period="10y", interval="1d", auto_adjust=False)
            if hist.empty:
                return None
            closes = hist["Close"]
            closes.index = closes.index.tz_localize(None)

            def row(df, *names):
                for n in names:
                    if df is not None and n in df.index:
                        return df.loc[n]
                return None

            eps_row = row(inc, "Diluted EPS", "Basic EPS")
            ni_row = row(inc, "Net Income Common Stockholders", "Net Income")
            sh_row = row(bal, "Ordinary Shares Number", "Share Issued")

            fy_dates = sorted(inc.columns)
            years = []
            methods = set()
            for i, fy in enumerate(fy_dates):
                eps = self._num(eps_row.get(fy)) if eps_row is not None else None
                if eps is not None:
                    methods.add("reported diluted EPS")
                else:
                    ni = self._num(ni_row.get(fy)) if ni_row is not None else None
                    sh = self._num(sh_row.get(fy)) if sh_row is not None else None
                    prev = self._num(sh_row.get(fy_dates[i - 1])) if (sh_row is not None and i > 0) else None
                    if ni is None or not sh:
                        continue
                    eps = ni / ((sh + prev) / 2 if prev else sh)
                    methods.add("net income ÷ avg shares (approx.)")
                if eps <= 0:
                    continue
                px = closes[closes.index <= pd.Timestamp(fy)]
                if px.empty:
                    continue
                price = float(px.iloc[-1])
                years.append({
                    "fiscal_year_end": pd.Timestamp(fy).strftime("%Y-%m-%d"),
                    "eps": round(eps, 2),
                    "price": round(price, 2),
                    "pe": round(price / eps, 1),
                })

            if not years:
                return None
            return {
                "by_fiscal_year": years,
                "median": round(float(np.median([y["pe"] for y in years])), 1),
                "years_covered": len(years),
                "eps_method": ", ".join(sorted(methods)),
            }
        except Exception as e:
            print(f"  historical P/E unavailable: {e}", file=sys.stderr)
            return None

    def _long_term_view(self, ticker: yf.Ticker, info: Dict) -> Optional[Dict]:
        """Longest-dated analyst data: consensus EPS per fiscal year, its
        revision trend, and what the furthest year's EPS is worth at (a)
        today's trailing multiple and (b) the stock's own historical median
        multiple. These are derived values, NOT published price targets."""
        try:
            est = ticker.earnings_estimate
        except Exception:
            est = None
        if est is None or est.empty:
            return None

        fy_end = self._fiscal_year_ends(info)
        eps_consensus = []
        for period in ("0y", "+1y"):
            if period not in est.index:
                continue
            r = est.loc[period]
            avg = self._num(r.get("avg"))
            if avg is None:
                continue
            growth = self._num(r.get("growth"))
            eps_consensus.append({
                "period": period,
                "fiscal_year_end": fy_end.get(period),
                "avg": round(avg, 2),
                "low": round(self._num(r.get("low")) or avg, 2),
                "high": round(self._num(r.get("high")) or avg, 2),
                "growth_pct": round(growth * 100, 1) if growth is not None else None,
                "num_analysts": int(self._num(r.get("numberOfAnalysts")) or 0),
            })
        if not eps_consensus:
            return None
        far = eps_consensus[-1]

        # Revision trend on the furthest year (earliest signal of a
        # strengthening/weakening long-term case)
        revision_90d = None
        try:
            trend = ticker.eps_trend
            if trend is not None and far["period"] in trend.index:
                cur = self._num(trend.loc[far["period"]].get("current"))
                ago = self._num(trend.loc[far["period"]].get("90daysAgo"))
                if cur is not None and ago:
                    revision_90d = round((cur / ago - 1) * 100, 2)
        except Exception:
            pass

        revisions_30d = None
        try:
            rev = ticker.eps_revisions
            if rev is not None and far["period"] in rev.index:
                r = rev.loc[far["period"]]
                revisions_30d = {
                    "up": int(self._num(r.get("upLast30days")) or 0),
                    "down": int(self._num(r.get("downLast30days")) or 0),
                }
        except Exception:
            pass

        ltg = None
        try:
            ge = ticker.growth_estimates
            if ge is not None and "LTG" in ge.index:
                v = self._num(ge.loc["LTG"].get("stockTrend"))
                ltg = round(v * 100, 1) if v is not None else None
        except Exception:
            pass

        hist_pe = self._historical_pe(ticker)
        trailing_pe = self._num(info.get("trailingPE"))

        def valued(pe: Optional[float]) -> Optional[Dict]:
            if not pe:
                return None
            return {
                "pe": round(pe, 2),
                "low": round(far["low"] * pe, 2),
                "avg": round(far["avg"] * pe, 2),
                "high": round(far["high"] * pe, 2),
            }

        value = {
            "far_fiscal_year_end": far["fiscal_year_end"],
            "far_period": far["period"],
            "at_current_pe": valued(trailing_pe),
            "at_historical_median_pe": valued(hist_pe["median"]) if hist_pe else None,
        }

        return {
            "eps_consensus": eps_consensus,
            "eps_revision_90d_pct": revision_90d,
            "eps_revisions_30d": revisions_30d,
            "ltg_5y_pct": ltg,
            "historical_pe": hist_pe,
            "value_at_far_eps": value,
            "note": (
                "Derived: furthest consensus EPS × a multiple. Not a published "
                "price target. at_historical_median_pe is a re-rating case, "
                "not a forecast."
            ),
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

                # Long-term view (multi-year consensus EPS + what it's worth)
                long_term = self._long_term_view(ticker, info)
                if long_term:
                    result["long_term"] = long_term

                # Earnings: next date (time-zone aware) + track record
                earnings = self._earnings(ticker)
                if earnings:
                    result["earnings"] = earnings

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
