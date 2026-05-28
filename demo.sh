#!/bin/bash
# Demo script showing the Investment Advisory Toolkit in action.
# Covers all three supported markets: US, ASX, and India (NSE).

echo "🚀 Investment Advisory Toolkit - Demo"
echo "======================================"
echo ""

# Check if portfolio is initialized
if [ ! -f "data/portfolio_state.json" ]; then
    echo "📊 Initializing portfolio with demo balances (AUD + USD + INR)..."
    python3 scripts/init_portfolio.py \
        --betashares-cash 50000 \
        --ib-cash 30000 \
        --zerodha-cash 200000
    echo ""
fi

echo "1️⃣  Fetching market data — US (AAPL), ASX (VAS.AX), India (RELIANCE.NS)..."
python3 scripts/market_data.py --symbol AAPL          | jq '.market, .price, .change_pct'
python3 scripts/market_data.py --symbol VAS.AX        | jq '.market, .price, .change_pct'
python3 scripts/market_data.py --symbol RELIANCE.NS   | jq '.market, .price, .change_pct'
echo ""

echo "2️⃣  Running technical analysis..."
python3 scripts/technical_analysis.py --symbol AAPL | jq '.trend, .indicators.rsi_14'
echo ""

echo "3️⃣  Analyzing fundamentals and moat..."
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment \
    | jq '.moat_assessment.overall_score'
echo ""

echo "4️⃣  Assessing risk (benchmark auto-selected per market)..."
python3 scripts/risk_assessment.py --symbol AAPL --position-size \
    | jq '.risk_metrics.volatility_annual, .position_sizing.recommended_pct'
python3 scripts/risk_assessment.py --symbol RELIANCE.NS --position-size \
    | jq '.risk_metrics.volatility_annual, .position_sizing.recommended_pct'
echo ""

echo "5️⃣  Spot-checking FX rates (informational — trades stay in native currency)..."
python3 scripts/market_data.py --fx AUD/USD | jq '.pair, .rate'
python3 scripts/market_data.py --fx AUD/INR | jq '.pair, .rate'
echo ""

echo "6️⃣  Getting comprehensive recommendation..."
python3 scripts/recommend.py --symbol AAPL --action analyze \
    | jq '.action, .confidence, .market, .currency, .rationale'
echo ""

echo "✅ Demo complete!"
echo ""
echo "Next steps:"
echo "  - Try: python3 scripts/recommend.py --symbol VAS.AX --action analyze"
echo "  - Try: python3 scripts/recommend.py --symbol ATGL.NS --action analyze"
echo "  - Try: python3 scripts/recommend.py --symbols 'AAPL,VAS.AX,NIFTYBEES.NS' --action compare"
echo "  - Read: README.md for full documentation"
