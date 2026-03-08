"""
yahoo_scraper.py

Fetches market and valuation data from Yahoo Finance for a given ticker.

Fields retrieved:
  - stock_price
  - eps          (Earnings Per Share, trailing twelve months)
  - market_cap
  - growth_rate  (EPS forward growth estimate)
  - pe_ratio     (Trailing P/E)
  - peg_ratio
  - ev_ebitda    (Enterprise Value / EBITDA)
"""

import requests
from dataclasses import dataclass
from typing import Optional


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class MarketData:
    ticker: str
    stock_price: Optional[float] = None
    eps: Optional[float] = None
    market_cap: Optional[float] = None
    growth_rate: Optional[float] = None
    pe_ratio: Optional[float] = None
    peg_ratio: Optional[float] = None
    ev_ebitda: Optional[float] = None


# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------

def fetch_quote(ticker: str) -> dict:
    """Fetch raw quote/summary data for a ticker."""
    # TODO: implement data fetch (e.g. yfinance, Yahoo Finance API, or requests)
    raise NotImplementedError


def parse_market_data(raw: dict) -> dict:
    """Extract and normalize the target fields from the raw response."""
    # TODO: map raw response keys to field names
    raise NotImplementedError


# ---------------------------------------------------------------------------
# Main scraper
# ---------------------------------------------------------------------------

def scrape_market_data(ticker: str) -> MarketData:
    """
    Fetch and parse all target market/valuation fields for a ticker.

    Args:
        ticker: Stock ticker symbol (e.g. "AAPL").

    Returns:
        MarketData populated with the latest values.
    """
    raw = fetch_quote(ticker)
    parsed = parse_market_data(raw)

    return MarketData(
        ticker=ticker,
        stock_price=parsed.get("stock_price"),
        eps=parsed.get("eps"),
        market_cap=parsed.get("market_cap"),
        growth_rate=parsed.get("growth_rate"),
        pe_ratio=parsed.get("pe_ratio"),
        peg_ratio=parsed.get("peg_ratio"),
        ev_ebitda=parsed.get("ev_ebitda"),
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    result = scrape_market_data(ticker="AAPL")
    print(result)