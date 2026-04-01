#!/bin/bash
# Demo script showing the Investment Advisory Toolkit in action

echo "🚀 Investment Advisory Toolkit - Demo"
echo "======================================"
echo ""

# Check if portfolio is initialized
if [ ! -f "data/portfolio_state.json" ]; then
    echo "📊 Initializing portfolio with demo data..."
    python3 scripts/init_portfolio.py --betashares-cash 50000 --ib-cash 30000
    echo ""
fi

echo "1️⃣  Fetching market data for AAPL..."
python3 scripts/market_data.py --symbol AAPL | jq '.price, .change_pct'
echo ""

echo "2️⃣  Running technical analysis..."
python3 scripts/technical_analysis.py --symbol AAPL | jq '.trend, .indicators.rsi_14'
echo ""

echo "3️⃣  Analyzing fundamentals and moat..."
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment | jq '.moat_assessment.overall_score'
echo ""

echo "4️⃣  Assessing risk..."
python3 scripts/risk_assessment.py --symbol AAPL --position-size | jq '.risk_metrics.volatility_annual, .position_sizing.recommended_pct'
echo ""

echo "5️⃣  Comparing broker costs..."
python3 scripts/broker_selector.py --symbol AAPL --quantity 50 --action buy --compare | jq '.recommended_broker, .rationale'
echo ""

echo "6️⃣  Getting comprehensive recommendation..."
python3 scripts/recommend.py --symbol AAPL --action analyze | jq '.action, .confidence, .rationale'
echo ""

echo "✅ Demo complete!"
echo ""
echo "Next steps:"
echo "  - Try: python3 scripts/recommend.py --symbol VAS.AX --action analyze"
echo "  - Try: python3 scripts/recommend.py --symbols 'AAPL,MSFT,GOOGL' --action compare"
echo "  - Read: COMPLETE_GUIDE.md for full documentation"
