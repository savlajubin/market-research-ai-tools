#!/usr/bin/env python3
"""
News Fetcher — Real Data Only

Fetches news from:
  - NewsAPI.org: General/financial news (requires API key)
  - Finnhub: Market news and company news (requires API key)

No mock/fallback data. Errors clearly if no API key configured.

Usage:
    python3 scripts/news_fetcher.py --symbol AAPL
    python3 scripts/news_fetcher.py --keywords "federal reserve,interest rates"
    python3 scripts/news_fetcher.py --sector technology --days 3
    python3 scripts/news_fetcher.py --market-news

API Keys Required (config/api_keys.json):
    - newsapi.api_key (free: https://newsapi.org/)
    - finnhub.api_key (free: https://finnhub.io/)
    At least one must be configured.
"""

import argparse
import json
import sys
import requests
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

# Local import: market registry for symbol → market resolution
sys.path.insert(0, str(Path(__file__).parent))
from market_registry import resolve as resolve_market, strip_suffix  # noqa: E402
from redact import redact  # noqa: E402


class NewsFetcher:
    """Fetches real news from NewsAPI and Finnhub"""

    SCHEMA_VERSION = "2.0"

    # NewsAPI 'domains' bias per market — used for symbol-specific queries.
    # All listed domains are English-language and free to query.
    REGIONAL_DOMAINS = {
        "NSE": "moneycontrol.com,livemint.com,business-standard.com,economictimes.indiatimes.com,thehindubusinessline.com",
        "BSE": "moneycontrol.com,livemint.com,business-standard.com,economictimes.indiatimes.com,thehindubusinessline.com",
        "ASX": "afr.com,smh.com.au,theaustralian.com.au,abc.net.au",
        # US deliberately omitted — NewsAPI's default English pool is already US-heavy
    }

    def __init__(self):
        config = self._load_config()
        self.newsapi_key = config.get("newsapi", {}).get("api_key")
        self.finnhub_key = config.get("finnhub", {}).get("api_key")

        if self.newsapi_key in (None, "", "YOUR_NEWSAPI_KEY_HERE"):
            self.newsapi_key = None
        if self.finnhub_key in (None, "", "YOUR_FINNHUB_KEY_HERE"):
            self.finnhub_key = None

        if not self.newsapi_key and not self.finnhub_key:
            print(
                "ERROR: No news API keys configured.\n"
                "  Add at least one to config/api_keys.json:\n"
                "  - newsapi.api_key (free: https://newsapi.org/)\n"
                "  - finnhub.api_key (free: https://finnhub.io/)",
                file=sys.stderr,
            )
            sys.exit(1)

    def _load_config(self) -> Dict:
        config_path = Path(__file__).parent.parent / "config" / "api_keys.json"
        if config_path.exists():
            with open(config_path, "r") as f:
                return json.load(f)
        return {}

    # ── NewsAPI ───────────────────────────────────────────────

    def _fetch_newsapi(self, query: str, days: int = 3, domains: str = None) -> List[Dict]:
        """Fetch from NewsAPI.org.

        Args:
            query:   Search query string.
            days:    How many days back to search.
            domains: Optional comma-separated NewsAPI 'domains' filter.
                     Used to bias regional searches (e.g. Indian press
                     for .NS/.BO symbols).
        """
        if not self.newsapi_key:
            return []

        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        params = {
            "q": query,
            "from": from_date,
            "sortBy": "relevancy",
            "language": "en",
            "pageSize": 15,
            "apiKey": self.newsapi_key,
        }
        if domains:
            params["domains"] = domains

        try:
            resp = requests.get(
                "https://newsapi.org/v2/everything", params=params, timeout=15
            )
            resp.raise_for_status()
            data = resp.json()

            articles = []
            for a in data.get("articles", []):
                if not a.get("title"):
                    continue
                articles.append({
                    "title": a["title"],
                    "source": a.get("source", {}).get("name", "Unknown"),
                    "url": a.get("url", ""),
                    "published": a.get("publishedAt", ""),
                    "summary": (a.get("description") or "")[:300],
                    "provider": "NewsAPI",
                })
            return articles

        except Exception as e:
            print(f"  NewsAPI error: {redact(e)}", file=sys.stderr)
            return []

    # ── Finnhub News ──────────────────────────────────────────

    def _fetch_finnhub_market_news(self) -> List[Dict]:
        """Fetch general market news from Finnhub"""
        if not self.finnhub_key:
            return []

        try:
            resp = requests.get(
                "https://finnhub.io/api/v1/news",
                params={"category": "general", "token": self.finnhub_key},
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()

            articles = []
            for a in data[:15]:
                dt = datetime.fromtimestamp(a.get("datetime", 0))
                articles.append({
                    "title": a.get("headline", ""),
                    "source": a.get("source", "Unknown"),
                    "url": a.get("url", ""),
                    "published": dt.isoformat(),
                    "summary": (a.get("summary") or "")[:300],
                    "category": a.get("category", ""),
                    "provider": "Finnhub",
                })
            return articles

        except Exception as e:
            print(f"  Finnhub market news error: {redact(e)}", file=sys.stderr)
            return []

    def _fetch_finnhub_company_news(self, symbol: str, days: int = 7) -> List[Dict]:
        """Fetch company-specific news from Finnhub.

        Note: Finnhub's free-tier company-news endpoint reliably covers
        US tickers only. For NSE/BSE (India) we still call it with the
        bare ticker, but most queries return empty — NewsAPI is the
        primary India source (handled by the caller).
        """
        if not self.finnhub_key:
            return []

        from_date = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        to_date = datetime.now().strftime("%Y-%m-%d")

        # Strip any registered market suffix (.AX, .NS, .BO, …) — Finnhub
        # only understands bare tickers.
        fh_symbol = strip_suffix(symbol)

        try:
            resp = requests.get(
                "https://finnhub.io/api/v1/company-news",
                params={
                    "symbol": fh_symbol,
                    "from": from_date,
                    "to": to_date,
                    "token": self.finnhub_key,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()

            articles = []
            for a in data[:15]:
                dt = datetime.fromtimestamp(a.get("datetime", 0))
                articles.append({
                    "title": a.get("headline", ""),
                    "source": a.get("source", "Unknown"),
                    "url": a.get("url", ""),
                    "published": dt.isoformat(),
                    "summary": (a.get("summary") or "")[:300],
                    "provider": "Finnhub",
                })
            return articles

        except Exception as e:
            print(f"  Finnhub company news error: {redact(e)}", file=sys.stderr)
            return []

    # ── Sentiment Scoring ─────────────────────────────────────

    def _score_sentiment(self, articles: List[Dict]) -> Dict:
        """Basic keyword-based sentiment scoring on article titles/summaries"""
        if not articles:
            return {"score": 0, "label": "neutral", "sample_size": 0}

        POSITIVE = {
            "surge", "rally", "gain", "rise", "jump", "soar", "record", "boom",
            "upgrade", "beat", "strong", "growth", "bullish", "optimistic", "recovery",
        }
        NEGATIVE = {
            "fall", "drop", "crash", "plunge", "decline", "loss", "fear", "war",
            "recession", "inflation", "crisis", "downgrade", "miss", "bearish", "slump",
            "tariff", "sanctions", "threat", "risk", "weak", "sell-off", "selloff",
        }

        pos_count = 0
        neg_count = 0
        total = len(articles)

        for a in articles:
            text = (a.get("title", "") + " " + a.get("summary", "")).lower()
            words = set(text.split())
            pos_count += len(words & POSITIVE)
            neg_count += len(words & NEGATIVE)

        total_signals = pos_count + neg_count
        if total_signals == 0:
            score = 0
        else:
            score = round((pos_count - neg_count) / total_signals, 2)

        if score > 0.3:
            label = "bullish"
        elif score > 0.1:
            label = "slightly bullish"
        elif score > -0.1:
            label = "neutral"
        elif score > -0.3:
            label = "slightly bearish"
        else:
            label = "bearish"

        return {
            "score": score,
            "label": label,
            "positive_signals": pos_count,
            "negative_signals": neg_count,
            "sample_size": total,
        }

    # ── Public API ────────────────────────────────────────────

    def fetch(
        self,
        symbol: str = None,
        keywords: str = None,
        sector: str = None,
        days: int = 3,
        market_news: bool = False,
    ) -> Dict:
        """
        Fetch news articles from real APIs.

        Args:
            symbol: Stock symbol (fetches company news)
            keywords: Comma-separated search keywords
            sector: Sector name
            days: How many days back
            market_news: Fetch general market headlines

        Returns:
            dict: Articles with sentiment analysis
        """
        articles = []
        sources_used = []

        if market_news:
            # General market news from Finnhub
            fh_articles = self._fetch_finnhub_market_news()
            articles.extend(fh_articles)
            if fh_articles:
                sources_used.append("Finnhub")

        if symbol:
            # Resolve the symbol's market so we can bias news queries
            # (Finnhub, NewsAPI domains) to the right region.
            from market_registry import MARKETS as _MARKETS
            market_info = resolve_market(symbol)
            market_key = next(
                (k for k, v in _MARKETS.items() if v is market_info),
                "US",
            )
            bare_symbol = strip_suffix(symbol)

            # Company-specific news from Finnhub. Free tier reliably covers
            # US only, but we still call it for a chance at coverage.
            fh_company = self._fetch_finnhub_company_news(symbol, days)
            articles.extend(fh_company)
            if fh_company:
                sources_used.append("Finnhub (company)")

            # NewsAPI search: use the bare ticker for the query, and bias
            # to regional domains when the market has them registered
            # (Indian press for .NS/.BO, Australian press for .AX).
            domains = self.REGIONAL_DOMAINS.get(market_key)
            newsapi = self._fetch_newsapi(f"{bare_symbol} stock", days, domains=domains)
            articles.extend(newsapi)
            if newsapi:
                sources_used.append(
                    f"NewsAPI ({market_key})" if domains else "NewsAPI"
                )

        elif keywords:
            query = keywords.replace(",", " OR ")
            newsapi = self._fetch_newsapi(query, days)
            articles.extend(newsapi)
            if newsapi:
                sources_used.append("NewsAPI")

            # Also get market news for context
            fh_articles = self._fetch_finnhub_market_news()
            articles.extend(fh_articles)
            if fh_articles:
                sources_used.append("Finnhub")

        elif sector:
            newsapi = self._fetch_newsapi(f"{sector} sector stocks market", days)
            articles.extend(newsapi)
            if newsapi:
                sources_used.append("NewsAPI")

        # Deduplicate by title
        seen_titles = set()
        unique_articles = []
        for a in articles:
            title_key = a["title"].lower().strip()[:80]
            if title_key not in seen_titles:
                seen_titles.add(title_key)
                unique_articles.append(a)

        # Sort by published date (newest first)
        unique_articles.sort(key=lambda a: a.get("published", ""), reverse=True)

        # Sentiment analysis
        sentiment = self._score_sentiment(unique_articles)

        return {
            "schema_version": self.SCHEMA_VERSION,
            "timestamp": datetime.now().isoformat(),
            "data_sources": sources_used,
            "query": {"symbol": symbol, "keywords": keywords, "sector": sector, "days": days},
            "article_count": len(unique_articles),
            "sentiment": sentiment,
            "articles": unique_articles,
        }


def main():
    parser = argparse.ArgumentParser(description="News fetcher — real data only")
    parser.add_argument("--symbol", help="Stock symbol")
    parser.add_argument("--keywords", help="Comma-separated keywords")
    parser.add_argument("--sector", help="Sector name")
    parser.add_argument("--days", type=int, default=3, help="Days back to fetch")
    parser.add_argument("--market-news", action="store_true", help="General market news")

    args = parser.parse_args()

    if not any([args.symbol, args.keywords, args.sector, args.market_news]):
        args.market_news = True

    fetcher = NewsFetcher()

    try:
        result = fetcher.fetch(
            symbol=args.symbol,
            keywords=args.keywords,
            sector=args.sector,
            days=args.days,
            market_news=args.market_news,
        )
        print(json.dumps(result, indent=2))
        return 0

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc(file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    sys.exit(main())
