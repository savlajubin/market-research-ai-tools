#!/usr/bin/env python3
"""
Risk Assessment — Enhanced

Calculates risk metrics including volatility, beta, maximum drawdown,
position sizing, AND portfolio-level correlation matrix.

Enhancements over v1:
  - Real portfolio correlation matrix (--portfolio)
  - Diversification ratio
  - Concentration risk scoring
  - Sector exposure analysis
  - Drawdown currently in progress

Usage:
    python3 scripts/risk_assessment.py --symbol AAPL
    python3 scripts/risk_assessment.py --symbol AAPL --position-size --risk-tolerance 0.02
    python3 scripts/risk_assessment.py --portfolio
    python3 scripts/risk_assessment.py --correlations AAPL,MSFT,GOOG,VGS.AX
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
    print("Error: yfinance, pandas, numpy required.", file=sys.stderr)
    sys.exit(1)

# Local import: market registry for benchmark resolution
sys.path.insert(0, str(Path(__file__).parent))
from market_registry import resolve as resolve_market  # noqa: E402


class RiskAssessor:
    """Enhanced risk assessment with portfolio correlation"""

    SCHEMA_VERSION = "2.0"
    RISK_PARAMS_FILE = Path(__file__).parent.parent / "config" / "risk_parameters.json"
    PORTFOLIO_FILE = Path(__file__).parent.parent / "data" / "portfolio_state.json"

    def __init__(self):
        self.risk_params = self._load_risk_params()

    def _load_risk_params(self) -> Dict:
        try:
            with open(self.RISK_PARAMS_FILE, "r") as f:
                return json.load(f)
        except Exception:
            return {
                "max_drawdown_threshold": 0.30,
                "volatility_threshold": 0.25,
                "risk_tolerance": 0.02,
                "max_position_size_pct": 10.0,
                "max_sector_concentration_pct": 30.0,
            }

    def _load_portfolio(self) -> Optional[Dict]:
        try:
            with open(self.PORTFOLIO_FILE, "r") as f:
                return json.load(f)
        except Exception:
            return None

    # ── Core risk metrics ─────────────────────────────────────

    def _calculate_volatility(self, returns: pd.Series) -> float:
        return float(returns.std() * np.sqrt(252))

    def _calculate_beta(self, returns: pd.Series, market_returns: pd.Series) -> float:
        covariance = returns.cov(market_returns)
        market_variance = market_returns.var()
        return float(covariance / market_variance) if market_variance != 0 else 1.0

    def _calculate_max_drawdown(self, prices: pd.Series) -> float:
        cumulative = (1 + prices.pct_change()).cumprod()
        running_max = cumulative.expanding().max()
        drawdown = (cumulative - running_max) / running_max
        return float(drawdown.min())

    def _recommended_position_pct(self, volatility: float) -> float:
        """Volatility-tiered position size cap, % of portfolio."""
        max_pos = self.risk_params.get("max_position_size_pct", 10.0)
        if volatility > 0.30:
            return 2.0
        if volatility > 0.25:
            return 3.0
        if volatility > 0.20:
            return 5.0
        return min(8.0, max_pos)

    def _calculate_current_drawdown(self, prices: pd.Series) -> float:
        """How far below the peak we currently are"""
        if prices.empty:
            return 0.0
        peak = prices.max()
        current = prices.iloc[-1]
        return float((current - peak) / peak) if peak > 0 else 0.0

    def _calculate_sharpe_ratio(self, returns: pd.Series, risk_free_rate: float = 0.04) -> float:
        excess_returns = returns.mean() * 252 - risk_free_rate
        volatility = self._calculate_volatility(returns)
        return float(excess_returns / volatility) if volatility != 0 else 0.0

    def _calculate_var(self, returns: pd.Series, confidence: float = 0.95) -> float:
        return float(returns.quantile(1 - confidence))

    def _calculate_sortino_ratio(self, returns: pd.Series, risk_free_rate: float = 0.04) -> float:
        """Sortino ratio — penalizes only downside volatility"""
        excess_return = returns.mean() * 252 - risk_free_rate
        downside = returns[returns < 0]
        downside_vol = downside.std() * np.sqrt(252) if len(downside) > 0 else 0.001
        return float(excess_return / downside_vol)

    def _generate_warnings(self, metrics: Dict) -> list:
        warnings = []
        volatility = metrics.get("volatility_annual", 0)
        max_drawdown = abs(metrics.get("max_drawdown", 0))

        if volatility > self.risk_params.get("volatility_threshold", 0.25):
            warnings.append({
                "severity": "medium",
                "message": f"Volatility ({volatility:.1%}) above {self.risk_params['volatility_threshold']:.0%} threshold",
                "mitigation": "Consider smaller position size or hedging",
            })

        if max_drawdown > self.risk_params.get("max_drawdown_threshold", 0.30):
            warnings.append({
                "severity": "high",
                "message": f"Max drawdown ({max_drawdown:.1%}) exceeds {self.risk_params['max_drawdown_threshold']:.0%} threshold",
                "mitigation": "High risk of significant losses. Consider avoiding or using stop-loss",
            })

        return warnings

    # ── Single security assessment ────────────────────────────

    def assess_security(
        self, symbol: str, position_size: bool = False, risk_tolerance: float = None
    ) -> Dict:
        if risk_tolerance is None:
            risk_tolerance = self.risk_params.get("risk_tolerance", 0.02)

        try:
            ticker = yf.Ticker(symbol)
            hist = ticker.history(period="2y", interval="1d")

            if hist.empty:
                raise ValueError("No historical data available")

            prices = hist["Close"]
            returns = prices.pct_change().dropna()

            # Market benchmark — resolved via the registry so .NS/.BO
            # symbols compare against ^NSEI/^BSESN, .AX against ^AXJO,
            # everything else against ^GSPC.
            market_symbol = resolve_market(symbol)["benchmark"]
            market = yf.Ticker(market_symbol)
            market_hist = market.history(period="2y", interval="1d")
            market_returns = market_hist["Close"].pct_change().dropna()

            # Align dates
            common_dates = returns.index.intersection(market_returns.index)
            returns_aligned = returns.loc[common_dates]
            market_returns_aligned = market_returns.loc[common_dates]

            # Compute metrics
            volatility = self._calculate_volatility(returns_aligned)
            beta = self._calculate_beta(returns_aligned, market_returns_aligned)
            max_drawdown = self._calculate_max_drawdown(prices)
            current_drawdown = self._calculate_current_drawdown(prices)
            sharpe = self._calculate_sharpe_ratio(returns_aligned)
            sortino = self._calculate_sortino_ratio(returns_aligned)
            var_95 = self._calculate_var(returns_aligned)

            peak_idx = prices.idxmax()
            risk_metrics = {
                "volatility_annual": round(volatility, 4),
                "beta": round(beta, 2),
                "max_drawdown": round(max_drawdown, 4),
                "current_drawdown": round(current_drawdown, 4),
                # Peak the drawdown is measured from (2-year window)
                "peak_close": round(float(prices.max()), 2),
                "peak_date": peak_idx.strftime("%Y-%m-%d"),
                "drawdown_window": "2y",
                "sharpe_ratio": round(sharpe, 2),
                "sortino_ratio": round(sortino, 2),
                "var_95": round(var_95, 4),
            }

            # Drawdown probabilities (volatility-based heuristic)
            drawdown_prob = {
                "10_pct": round(min(volatility * 2, 0.5), 2),
                "20_pct": round(min(volatility, 0.3), 2),
                "30_pct": round(min(volatility * 0.5, 0.15), 2),
            }

            rec = self._recommended_position_pct(volatility)
            result = {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "risk_metrics": risk_metrics,
                "drawdown_probability": drawdown_prob,
                "recommended_position_pct": rec,
            }

            if position_size:
                result["position_sizing"] = {
                    "recommended_pct": rec,
                    "max_position_pct": self.risk_params.get("max_position_size_pct", 10.0),
                }

            result["warnings"] = self._generate_warnings(risk_metrics)
            return result

        except Exception as e:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "symbol": symbol,
                "timestamp": datetime.now().isoformat(),
                "error": str(e),
            }

    # ── Correlation Matrix ────────────────────────────────────

    @staticmethod
    def weekly_returns(price_data: Dict[str, pd.Series]) -> pd.DataFrame:
        """Week-ending-Friday returns for each series.

        Daily returns can't be compared across exchanges: the ASX closes
        before New York opens, so "the same day" is two different news
        days and ACN vs an ASX ETF showed ~0 correlation purely from the
        time-zone offset. Weekly bars absorb that offset."""
        weekly = {}
        for sym, series in price_data.items():
            s = series.copy()
            if getattr(s.index, "tz", None) is not None:
                s.index = s.index.tz_localize(None)
            weekly[sym] = s.resample("W-FRI").last()
        return pd.DataFrame(weekly).pct_change().dropna(how="any")

    def calculate_correlations(self, symbols: List[str], period: str = "2y") -> Dict:
        """Correlation matrix for a list of symbols, from weekly returns
        (see weekly_returns for why not daily)."""
        print(f"  Fetching price data for {len(symbols)} symbols...", file=sys.stderr)

        price_data = {}
        for sym in symbols:
            try:
                ticker = yf.Ticker(sym)
                hist = ticker.history(period=period, interval="1d")
                if not hist.empty:
                    price_data[sym] = hist["Close"]
            except Exception as e:
                print(f"  Skipping {sym}: {e}", file=sys.stderr)

        if len(price_data) < 2:
            return {"error": "Need at least 2 symbols with data"}

        returns_df = self.weekly_returns(price_data)

        if returns_df.empty:
            return {"error": "No overlapping data for correlation"}

        # Correlation matrix
        corr_matrix = returns_df.corr()

        # Format as nested dict
        corr_dict = {}
        for sym1 in corr_matrix.index:
            corr_dict[sym1] = {}
            for sym2 in corr_matrix.columns:
                corr_dict[sym1][sym2] = round(float(corr_matrix.loc[sym1, sym2]), 3)

        # Find highest and lowest correlations (excluding self)
        pairs = []
        seen = set()
        for s1 in corr_matrix.index:
            for s2 in corr_matrix.columns:
                if s1 != s2 and (s2, s1) not in seen:
                    seen.add((s1, s2))
                    pairs.append((s1, s2, float(corr_matrix.loc[s1, s2])))

        pairs.sort(key=lambda x: x[2])
        lowest = pairs[0] if pairs else None
        highest = pairs[-1] if pairs else None

        # Diversification ratio (equal weights over the symbols that
        # actually returned data — some may have been skipped above)
        n = returns_df.shape[1]
        individual_vols = returns_df.std() * np.sqrt(52)
        weights = np.ones(n) / n
        weighted_vol_sum = float(np.dot(weights, individual_vols.values))
        portfolio_vol = float(np.sqrt(weights @ (returns_df.cov().values * 52) @ weights))
        div_ratio = weighted_vol_sum / portfolio_vol if portfolio_vol > 0 else 1.0

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": datetime.now().isoformat(),
            "symbols": list(price_data.keys()),
            "skipped": [s for s in symbols if s not in price_data],
            "period": period,
            "frequency": "weekly returns (W-FRI)",
            "observations": int(returns_df.shape[0]),
            "correlation_matrix": corr_dict,
            "highlights": {
                "most_correlated": {"pair": f"{highest[0]}/{highest[1]}", "correlation": round(highest[2], 3)} if highest else None,
                "least_correlated": {"pair": f"{lowest[0]}/{lowest[1]}", "correlation": round(lowest[2], 3)} if lowest else None,
            },
            "diversification_ratio": round(div_ratio, 3),
            "diversification_quality": (
                "excellent" if div_ratio > 1.5
                else "good" if div_ratio > 1.2
                else "moderate" if div_ratio > 1.1
                else "poor — high correlation"
            ),
        }

    # ── Portfolio Risk ────────────────────────────────────────

    def assess_portfolio(self) -> Dict:
        """Assess portfolio-level risk using real positions from portfolio_state.json"""
        portfolio = self._load_portfolio()
        if not portfolio:
            return {"error": "Cannot read data/portfolio_state.json"}

        # Collect positions and value them live, in AUD. The state file's
        # market_value is stale and in each account's own currency, so
        # summing it mixed AUD with USD.
        fx_cache: Dict[str, Optional[float]] = {"AUD": 1.0}

        def aud_per(ccy: str) -> Optional[float]:
            if ccy not in fx_cache:
                try:
                    h = yf.Ticker(f"AUD{ccy}=X").history(period="5d")["Close"].dropna()
                    fx_cache[ccy] = 1.0 / float(h.iloc[-1]) if not h.empty else None
                except Exception:
                    fx_cache[ccy] = None
            return fx_cache[ccy]

        all_positions = []
        unpriced = []
        for account_name, account in portfolio.get("accounts", {}).items():
            ccy = account.get("currency", "AUD")
            for pos in account.get("positions", []):
                qty = pos.get("quantity") or 0
                if qty <= 0:
                    continue
                try:
                    h = yf.Ticker(pos["symbol"]).history(period="5d")["Close"].dropna()
                    price = float(h.iloc[-1]) if not h.empty else None
                except Exception:
                    price = None
                rate = aud_per(ccy)
                if price is None or rate is None:
                    unpriced.append(pos["symbol"])
                    continue
                all_positions.append({
                    "symbol": pos["symbol"],
                    "market_value": round(qty * price * rate, 2),
                    "account": account_name,
                })

        if not all_positions:
            return {
                "schema_version": self.SCHEMA_VERSION,
                "timestamp": datetime.now().isoformat(),
                "message": "No priced positions in portfolio",
                "unpriced": unpriced,
                "positions": [],
            }

        symbols = [p["symbol"] for p in all_positions]
        total_value = sum(p["market_value"] for p in all_positions)

        # Concentration check
        concentrations = []
        for p in sorted(all_positions, key=lambda x: -x["market_value"]):
            pct = (p["market_value"] / total_value * 100) if total_value > 0 else 0
            concentrations.append({
                "symbol": p["symbol"],
                "value_aud": p["market_value"],
                "allocation_pct": round(pct, 1),
                "account": p["account"],
            })

        # Correlation matrix
        corr_data = self.calculate_correlations(symbols) if len(symbols) >= 2 else None

        # Individual risk for each position
        position_risks = []
        for sym in symbols:
            risk = self.assess_security(sym)
            if "error" not in risk:
                position_risks.append({
                    "symbol": sym,
                    "volatility": risk["risk_metrics"]["volatility_annual"],
                    "beta": risk["risk_metrics"]["beta"],
                    "max_drawdown": risk["risk_metrics"]["max_drawdown"],
                    "sharpe": risk["risk_metrics"]["sharpe_ratio"],
                })

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": datetime.now().isoformat(),
            "positions_count": len(all_positions),
            "total_equity_value_aud": round(total_value, 2),
            "unpriced": unpriced,
            "concentration": concentrations,
            "position_risks": position_risks,
            "correlation": corr_data,
        }


def main():
    parser = argparse.ArgumentParser(description="Risk assessment — enhanced")
    parser.add_argument("--symbol", help="Security symbol")
    parser.add_argument("--portfolio", action="store_true", help="Portfolio risk assessment")
    parser.add_argument("--correlations", help="Comma-separated symbols for correlation matrix")
    parser.add_argument("--position-size", action="store_true", help="Calculate position sizing")
    parser.add_argument("--risk-tolerance", type=float, help="Risk tolerance (0.01-0.05)")

    args = parser.parse_args()

    if not args.symbol and not args.portfolio and not args.correlations:
        print("Error: Must specify --symbol, --portfolio, or --correlations", file=sys.stderr)
        sys.exit(1)

    assessor = RiskAssessor()

    try:
        if args.correlations:
            symbols = [s.strip() for s in args.correlations.split(",")]
            result = assessor.calculate_correlations(symbols)
        elif args.portfolio:
            result = assessor.assess_portfolio()
        else:
            result = assessor.assess_security(
                symbol=args.symbol,
                position_size=args.position_size,
                risk_tolerance=args.risk_tolerance,
            )

        print(json.dumps(result, indent=2))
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
