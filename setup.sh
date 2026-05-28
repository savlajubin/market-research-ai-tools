#!/bin/bash
# Setup script for Investment Advisory Toolkit

echo "🚀 Setting up Investment Advisory Toolkit..."

# Check Python version
if ! command -v python3 &> /dev/null; then
    echo "❌ Error: Python 3 is required but not installed"
    exit 1
fi

PYTHON_VERSION=$(python3 --version | cut -d' ' -f2 | cut -d'.' -f1,2)
echo "✅ Found Python $PYTHON_VERSION"

# Create virtual environment
echo "📦 Creating virtual environment..."
python3 -m venv venv

# Activate virtual environment
echo "🔧 Activating virtual environment..."
source venv/bin/activate

# Install dependencies
echo "📥 Installing dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

# Set up API keys
if [ ! -f "config/api_keys.json" ]; then
    echo "🔑 Creating API keys file..."
    cp config/api_keys.json.example config/api_keys.json
    echo "⚠️  Please edit config/api_keys.json with your API keys"
else
    echo "✅ API keys file already exists"
fi

# Make scripts executable
echo "🔧 Making scripts executable..."
chmod +x scripts/*.py

# Smoke-test the registry — proves imports + scripts dir wiring work
echo "🧪 Testing market registry..."
python3 scripts/market_registry.py AAPL VAS.AX RELIANCE.NS > /dev/null \
    && echo "   registry OK" \
    || echo "   ⚠️  registry test failed — check Python install"

echo ""
echo "✅ Setup complete!"
echo ""
echo "Next steps:"
echo "1. Edit config/api_keys.json with your API keys"
echo "2. Activate the virtual environment: source venv/bin/activate"
echo "3. Read README.md and AGENT_GUIDE.md for usage instructions"
echo ""
echo "To test the toolkit:"
echo "  python3 scripts/market_data.py --symbol AAPL"
echo "  python3 scripts/market_data.py --symbol RELIANCE.NS"
echo ""
