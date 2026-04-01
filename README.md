# Investment Advisory Toolkit

## Overview

This toolkit provides Python scripts and data structures that enable an AI agent to make informed investment decisions. The agent operates within an IDE environment, executing scripts via terminal and maintaining persistent knowledge through files.

## For AI Agents: Quick Start Guide

### Your Role
You are an investment advisor AI agent with access to this toolkit. When the user asks investment questions, you should:

1. **Understand the request** - Parse what the user wants (stock suggestions, portfolio analysis, risk assessment)
2. **Gather data** - Execute relevant scripts to fetch market data, news, fundamentals
3. **Analyze** - Run analysis scripts (technical, fundamental, risk, macro)
4. **Decide** - Use broker selector and fee calculator to optimize execution
5. **Recommend** - Provide structured recommendations with rationale
6. **Log** - Record all trades and research for future reference

### Important: Python Command
**Always use `python3` to run scripts** (not `python`). All scripts require Python 3.8+ and use the `python3` command. The virtual environment and dependencies from `requirements.txt` must be installed first (see Installation section below).

### Common User Requests & Your Response Pattern

#### "Suggest me 1 stock"
```bash
# Step 1: Check macro environment
python3 scripts/macro_analysis.py --analyze

# Step 2: Fetch economic calendar for upcoming events
python3 scripts/economic_calendar.py --days 7 --impact high

# Step 3: Screen candidates (you'll need a watchlist or sector)
# For each candidate symbol:
python3 scripts/market_data.py --symbol AAPL
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment
python3 scripts/technical_analysis.py --symbol AAPL --timeframe daily
python3 scripts/risk_assessment.py --symbol AAPL

# Step 4: Compare execution costs
python3 scripts/broker_selector.py --symbol AAPL --quantity 10 --action buy --compare

# Step 5: Generate recommendation and save to research vault
python3 scripts/research_manager.py --create \
  --title "AAPL Investment Analysis $(date +%Y-%m-%d)" \
  --tags "AAPL,technology,recommendation" \
  --content "Your analysis here..."
```

#### "I have AUD 1000, where should I invest it today?"
```bash
# Step 1: Read current portfolio to understand existing positions
python3 scripts/portfolio_manager.py --action read

# Step 2: Check macro environment and news
python3 scripts/macro_analysis.py --analyze
python3 scripts/news_fetcher.py --keywords "market,economy" --days 1

# Step 3: Check FX rates (important for AUD/USD decisions)
python3 scripts/fx_optimizer.py --pair AUD/USD --analyze

# Step 4: For each candidate (ASX or US):
# ASX Example (VAS.AX - Vanguard Australian Shares)
python3 scripts/market_data.py --symbol VAS.AX
python3 scripts/fundamental_analysis.py --symbol VAS.AX
python3 scripts/risk_assessment.py --symbol VAS.AX --position-size --risk-tolerance 0.02
python3 scripts/broker_selector.py --symbol VAS.AX --quantity 11 --action buy --compare

# US Example (VOO - S&P 500 ETF)
python3 scripts/market_data.py --symbol VOO
python3 scripts/fundamental_analysis.py --symbol VOO
python3 scripts/risk_assessment.py --symbol VOO --position-size --risk-tolerance 0.02
python3 scripts/broker_selector.py --symbol VOO --quantity 3 --action buy --compare

# Step 5: Compare options and recommend based on:
# - Execution costs (fees + FX)
# - Risk metrics (volatility, drawdown)
# - Macro environment
# - Diversification needs

# Step 6: Document recommendation
python3 scripts/research_manager.py --create \
  --title "AUD 1000 Investment Recommendation $(date +%Y-%m-%d)" \
  --tags "portfolio,allocation,recommendation" \
  --content "Analysis and recommendation..."
```

#### "Should I buy or sell [SYMBOL]?"
```bash
# Step 1: Check current position
python3 scripts/portfolio_manager.py --action read

# Step 2: Fetch current data
python3 scripts/market_data.py --symbol AAPL
python3 scripts/news_fetcher.py --symbol AAPL --days 3

# Step 3: Technical analysis for entry/exit signals
python3 scripts/technical_analysis.py --symbol AAPL --timeframe daily

# Step 4: Fundamental check
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment

# Step 5: Risk assessment
python3 scripts/risk_assessment.py --symbol AAPL

# Step 6: Check if position size is appropriate
python3 scripts/risk_assessment.py --portfolio

# Step 7: Provide recommendation with rationale
```

#### "What's my portfolio performance?"
```bash
# Step 1: Read portfolio state
python3 scripts/portfolio_manager.py --action read

# Step 2: Get current prices for all holdings
# (Parse portfolio JSON and fetch each symbol)

# Step 3: Calculate returns, allocations, risk metrics
python3 scripts/risk_assessment.py --portfolio

# Step 4: Review trade history
# Read logs/trades/YYYY-MM.md files

# Step 5: Provide summary with insights
```

### Decision Framework

When making recommendations, always consider:

1. **Capital Preservation** (Priority #1)
   - Check max drawdown < 30% (configurable in config/risk_parameters.json)
   - Verify volatility is acceptable
   - Ensure moat score >= 6 for quality

2. **Cost Optimization**
   - Always run broker_selector.py to minimize fees
   - Consider FX costs for cross-border trades
   - Factor in bid-ask spreads

3. **Risk Management**
   - Position sizing based on risk tolerance
   - Portfolio diversification (max 10% per position, 30% per sector)
   - Correlation analysis for multi-asset portfolios

4. **Macro Context**
   - Check economic calendar for upcoming events
   - Review recent news and geopolitical risks
   - Consider regime changes (monetary/fiscal policy)

5. **Documentation**
   - Always log trades with rationale
   - Save research for future reference
   - Maintain audit trail

### Output Format for User

When providing recommendations, use this structure:

```
## Summary
[One-line bottom line: Buy/Sell/Hold + Symbol + Key Reason]

## Macro Environment
[Brief summary of current conditions, upcoming events, FX rates]

## Analysis
- **Technical**: [Trend, key levels, indicators]
- **Fundamental**: [Moat score, valuation, financial health]
- **Risk**: [Volatility, beta, max drawdown, position size]

## Actionable Recommendation
- **Action**: Buy/Sell/Hold
- **Symbol**: [TICKER]
- **Quantity**: [NUMBER] shares
- **Estimated Cost**: $[AMOUNT] [CURRENCY]

## Execution Instructions
- **Broker**: [Betashares Direct / Interactive Brokers]
- **Rationale**: [Why this broker - fee breakdown]
- **Total Execution Cost**: $[AMOUNT] ([PERCENTAGE]%)

## Risk Warnings
[Any elevated risks, volatility concerns, or macro headwinds]

## Files Updated
- Research saved to: research/YYYY-MM-DD/[filename].md
- Trade logged to: logs/trades/YYYY-MM.md (if executed)
```

## Directory Structure

```
investment-toolkit/
├── README.md                          # This file
├── AGENT_GUIDE.md                     # Detailed agent instructions
├── data/
│   ├── portfolio_state.json          # Current holdings and cash
│   ├── fx_rates_history.json         # Historical FX rates
│   └── cache/                         # Cached market data (5 min TTL)
├── research/
│   ├── YYYY-MM-DD/                    # Dated research directories
│   │   └── *.md                       # Research notes with YAML frontmatter
│   └── index.json                     # Research index for searching
├── logs/
│   ├── trades/
│   │   └── YYYY-MM.md                 # Monthly trade logs
│   └── system/
│       └── YYYY-MM-DD.log             # Daily system logs
├── scripts/
│   ├── market_data.py                 # Fetch real-time market data
│   ├── economic_calendar.py           # Fetch economic events
│   ├── news_fetcher.py                # Fetch news and geopolitical events
│   ├── technical_analysis.py          # Calculate technical indicators
│   ├── fundamental_analysis.py        # Fetch fundamentals and assess moats
│   ├── risk_assessment.py             # Calculate risk metrics
│   ├── broker_selector.py             # Determine optimal broker/account
│   ├── fee_calculator.py              # Calculate execution costs
│   ├── fx_optimizer.py                # Analyze FX conversion timing
│   ├── macro_analysis.py              # Analyze macro/geopolitical factors
│   ├── portfolio_manager.py           # Update portfolio state
│   ├── research_manager.py            # Create/search research entries
│   ├── trade_logger.py                # Log trades
│   └── logger.py                      # System logging utility
├── config/
│   ├── risk_parameters.json           # Risk thresholds and limits
│   ├── fee_schedules.json             # Broker fee structures
│   └── api_keys.json                  # API credentials (gitignored)
└── requirements.txt                   # Python dependencies
```

## Installation

```bash
# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On macOS/Linux

# Install dependencies
pip install -r requirements.txt

# Set up configuration
cp config/api_keys.json.example config/api_keys.json
# Edit api_keys.json with your API keys
```

## Configuration

### API Keys Required

Edit `config/api_keys.json`:
```json
{
  "alpha_vantage": "YOUR_KEY_HERE",
  "financial_modeling_prep": "YOUR_KEY_HERE",
  "news_api": "YOUR_KEY_HERE"
}
```

Free tier APIs:
- Alpha Vantage: https://www.alphavantage.co/support/#api-key
- Financial Modeling Prep: https://site.financialmodelingprep.com/developer/docs
- NewsAPI: https://newsapi.org/register

### Risk Parameters

Edit `config/risk_parameters.json` to adjust risk tolerance:
```json
{
  "max_position_size_pct": 10.0,
  "max_sector_concentration_pct": 30.0,
  "max_drawdown_threshold": 0.30,
  "volatility_threshold": 0.25,
  "min_moat_score": 6,
  "risk_tolerance": 0.02,
  "position_sizing_method": "fixed_fractional"
}
```

### Fee Schedules

Edit `config/fee_schedules.json` to match your broker fees:
```json
{
  "betashares": {
    "etf_brokerage": 0.00,
    "stock_brokerage": 9.90,
    "fx_spread": 0.0000
  },
  "interactive_brokers": {
    "us_stock_per_share": 0.005,
    "us_stock_min": 1.00,
    "us_stock_max_pct": 0.01,
    "fx_spread": 0.0002
  }
}
```

## Script Reference

### Portfolio Manager
```bash
python3 scripts/portfolio_manager.py --action read
python3 scripts/portfolio_manager.py --action update --account betashares --symbol VAS.AX --quantity 100 --price 85.50 --action-type buy
python3 scripts/portfolio_manager.py --action allocations
```

### Market Data
```bash
python3 scripts/market_data.py --symbol VAS.AX
python3 scripts/market_data.py --symbol AAPL
python3 scripts/market_data.py --fx AUD/USD
python3 scripts/market_data.py --symbol VAS.AX --use-cache
```

### Analysis Scripts
```bash
python3 scripts/technical_analysis.py --symbol AAPL --timeframe daily
python3 scripts/fundamental_analysis.py --symbol AAPL --moat-assessment
python3 scripts/risk_assessment.py --symbol AAPL
python3 scripts/risk_assessment.py --portfolio
```

### Decision Support
```bash
python3 scripts/broker_selector.py --symbol VAS.AX --quantity 100 --action buy
python3 scripts/fee_calculator.py --broker betashares --symbol VAS.AX --quantity 100 --price 86.20
python3 scripts/fx_optimizer.py --pair AUD/USD --analyze
```

### Information Gathering
```bash
python3 scripts/economic_calendar.py --days 7 --impact high
python3 scripts/news_fetcher.py --symbol AAPL
python3 scripts/macro_analysis.py --analyze
```

### Logging & Research
```bash
python3 scripts/trade_logger.py --action buy --symbol VAS.AX --quantity 100 --price 86.20 --account betashares --rationale "Reason" --execution-cost 2.00
python3 scripts/research_manager.py --create --title "Analysis" --tags "AAPL,tech" --content "Content here"
python3 scripts/research_manager.py --search --tags "AAPL" --from-date 2024-01-01
```

## Testing

```bash
# Run all tests
pytest tests/

# Run property-based tests
pytest tests/ -k property

# Run specific test
pytest tests/test_portfolio_manager.py
```

## Troubleshooting

### API Rate Limits
- Market data scripts cache results for 5 minutes
- If you hit rate limits, wait or upgrade to paid API tier

### File Permissions
- Ensure scripts/ directory has execute permissions
- Portfolio state file requires write access

### Missing Dependencies
```bash
pip install -r requirements.txt --upgrade
```

## License

MIT License - See LICENSE file for details
