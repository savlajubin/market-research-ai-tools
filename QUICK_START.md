# Quick Start Guide for AI Agents

## What is this?

This is an **Investment Advisory Toolkit** designed for AI agents operating in IDE environments. You (the AI agent) can use these Python scripts to analyze markets, manage portfolios, and make investment recommendations.

## Setup (One-Time)

```bash
# Run the setup script
./setup.sh

# Edit API keys
nano config/api_keys.json  # Add your API keys

# Activate virtual environment
source venv/bin/activate
```

## How to Use This Toolkit

### When User Says: "Suggest me 1 stock"

**Your workflow:**

1. **Check macro environment**
```bash
python3 scripts/macro_analysis.py --analyze
python3 scripts/economic_calendar.py --days 7 --impact high
```

2. **Analyze candidate stocks** (pick 3-5 from favored sectors)
```bash
# For each candidate:
python3 scripts/market_data.py --symbol AAPL
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment
python3 scripts/technical_analysis.py --symbol AAPL --timeframe daily
python3 scripts/risk_assessment.py --symbol AAPL
```

3. **Select best candidate** (highest moat score + lowest risk + bullish technicals)

4. **Calculate position size**
```bash
python3 scripts/risk_assessment.py --symbol AAPL --position-size --risk-tolerance 0.02
```

5. **Optimize execution**
```bash
python3 scripts/broker_selector.py --symbol AAPL --quantity 50 --action buy --compare
```

6. **Document recommendation**
```bash
python3 scripts/research_manager.py --create \
  --title "AAPL Buy Recommendation $(date +%Y-%m-%d)" \
  --tags "AAPL,technology,buy" \
  --content "Your detailed analysis here..."
```

7. **Present to user** using the output format in AGENT_GUIDE.md

### When User Says: "I have AUD 1000, where should I invest?"

**Your workflow:**

1. **Check portfolio**
```bash
python3 scripts/portfolio_manager.py --action read
```

2. **Check FX rates**
```bash
python3 scripts/fx_optimizer.py --pair AUD/USD --analyze
```

3. **Compare ASX vs US options**
```bash
# ASX ETF option (e.g., VAS.AX)
python3 scripts/market_data.py --symbol VAS.AX
python3 scripts/broker_selector.py --symbol VAS.AX --quantity 11 --action buy

# US ETF option (e.g., VOO)
python3 scripts/market_data.py --symbol VOO
python3 scripts/broker_selector.py --symbol VOO --quantity 1 --action buy
```

4. **Recommend option with**:
   - Better capital deployment (less cash left over)
   - Lower execution costs
   - Appropriate diversification

5. **Document and present**

### When User Says: "Should I buy/sell [SYMBOL]?"

**Your workflow:**

1. **Check current position**
```bash
python3 scripts/portfolio_manager.py --action read | grep SYMBOL
```

2. **Get latest data**
```bash
python3 scripts/market_data.py --symbol AAPL
python3 scripts/news_fetcher.py --symbol AAPL --days 3
```

3. **Analyze current state**
```bash
python3 scripts/technical_analysis.py --symbol AAPL
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment
python3 scripts/risk_assessment.py --symbol AAPL
```

4. **Make decision**:
   - **BUY** if: Bullish technicals + Strong fundamentals + Low risk + Not overweight
   - **SELL** if: Bearish technicals + Deteriorating fundamentals + High risk
   - **HOLD** if: Mixed signals or already at target allocation

5. **Document and present**

## Decision Rules (Always Follow)

### ✅ Must Pass Before Recommending BUY:
- [ ] Moat score >= 6 (check config/risk_parameters.json)
- [ ] Max drawdown < 30% (configurable)
- [ ] Volatility < 25% (configurable)
- [ ] Position size < 10% of portfolio
- [ ] Sector concentration < 30%
- [ ] Execution cost < 1% of trade value

### ⚠️ Risk Warnings Required When:
- Volatility > 25%
- Max drawdown > 30%
- High-impact event < 48 hours
- Geopolitical risk identified
- Execution cost > 1%

### 🚫 Automatic Rejection When:
- Moat score < minimum threshold
- Max drawdown exceeds threshold
- Would cause concentration violation

## Output Format (Always Use This)

```markdown
## Summary
[BUY/SELL/HOLD] [SYMBOL] - [One-line reason]

## Macro Environment
- Monetary Policy: [Status]
- Key Events: [Upcoming events]
- FX Rate: [AUD/USD status]

## Analysis
### Technical
- Trend: [Bullish/Bearish/Neutral]
- Key Levels: Support $X, Resistance $Y
- Indicators: RSI [value], MACD [signal]

### Fundamental
- Moat Score: [X/10]
- Valuation: P/E [value]
- Financial Health: ROE [value]

### Risk
- Volatility: [X%]
- Max Drawdown: [X%]
- Position Size: [X%] recommended

## Actionable Recommendation
- Action: [BUY/SELL/HOLD]
- Symbol: [TICKER]
- Quantity: [NUMBER] shares
- Estimated Cost: $[AMOUNT] [CURRENCY]

## Execution Instructions
- Broker: [Betashares/Interactive Brokers]
- Rationale: [Why this broker]
- Total Execution Cost: $[AMOUNT] ([X]%)

## Risk Warnings
[List any warnings]

## Files Updated
- Research: research/YYYY-MM-DD/[file].md
- Trade Log: logs/trades/YYYY-MM.md (if executed)
```

## File Locations

- **Portfolio**: `data/portfolio_state.json`
- **Research**: `research/YYYY-MM-DD/*.md`
- **Trade Logs**: `logs/trades/YYYY-MM.md`
- **System Logs**: `logs/system/YYYY-MM-DD.log`
- **Config**: `config/*.json`

## Testing Scripts

```bash
# Test logger
python3 scripts/logger.py --level info --message "Test message"

# Test portfolio manager (once implemented)
python3 scripts/portfolio_manager.py --action read

# Test market data (once implemented)
python3 scripts/market_data.py --symbol AAPL
```

## Remember

1. **Capital Preservation First** - Don't lose money
2. **Always Document** - Save research and log trades
3. **Minimize Costs** - Use broker_selector.py
4. **Manage Risk** - Check thresholds before recommending
5. **Be Transparent** - Explain your reasoning clearly

## Need Help?

- Full details: `AGENT_GUIDE.md`
- User documentation: `README.md`
- Spec: `.kiro/specs/investment-advisory-system/`

---

**You are ready to start advising!** 🚀
