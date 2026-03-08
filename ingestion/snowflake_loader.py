"""
snowflake_loader.py

Loads scraped financial and market data into Snowflake.

Expects data from:
  - edgar_scraper.FinancialData
  - yahoo_scraper.MarketData
"""

import os
from dataclasses import asdict
from typing import Optional

import snowflake.connector
from snowflake.connector import DictCursor

from edgar_scraper import FinancialData
from yahoo_scraper import MarketData


# ---------------------------------------------------------------------------
# Connection config
# Pull credentials from environment variables — never hardcode secrets.
# ---------------------------------------------------------------------------

SNOWFLAKE_CONFIG = {
    "account":   os.environ["SNOWFLAKE_ACCOUNT"],    # e.g. "xy12345.us-east-1"
    "user":      os.environ["SNOWFLAKE_USER"],
    "password":  os.environ["SNOWFLAKE_PASSWORD"],
    "warehouse": os.environ["SNOWFLAKE_WAREHOUSE"],
    "database":  os.environ["SNOWFLAKE_DATABASE"],
    "schema":    os.environ["SNOWFLAKE_SCHEMA"],
}

# Table names
FINANCIALS_TABLE = "EDGAR_FINANCIALS"
MARKET_TABLE     = "YAHOO_MARKET_DATA"


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------

def get_connection() -> snowflake.connector.SnowflakeConnection:
    """Open and return a Snowflake connection."""
    return snowflake.connector.connect(**SNOWFLAKE_CONFIG)


# ---------------------------------------------------------------------------
# Table setup (run once / idempotent)
# ---------------------------------------------------------------------------

CREATE_FINANCIALS_TABLE = f"""
CREATE TABLE IF NOT EXISTS {FINANCIALS_TABLE} (
    ticker                VARCHAR(10)    NOT NULL,
    cik                   VARCHAR(20)    NOT NULL,
    period                DATE,
    capex                 NUMBER(20, 2),
    operating_cash_flow   NUMBER(20, 2),
    revenue               NUMBER(20, 2),
    operating_income      NUMBER(20, 2),
    net_income            NUMBER(20, 2),
    d_and_a               NUMBER(20, 2),
    total_debt            NUMBER(20, 2),
    cash_and_equivalents  NUMBER(20, 2),
    loaded_at             TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP
);
"""

CREATE_MARKET_TABLE = f"""
CREATE TABLE IF NOT EXISTS {MARKET_TABLE} (
    ticker       VARCHAR(10)   NOT NULL,
    stock_price  NUMBER(12, 4),
    eps          NUMBER(12, 4),
    market_cap   NUMBER(20, 2),
    growth_rate  NUMBER(10, 6),
    pe_ratio     NUMBER(12, 4),
    peg_ratio    NUMBER(12, 4),
    ev_ebitda    NUMBER(12, 4),
    loaded_at    TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP
);
"""


def create_tables(conn: snowflake.connector.SnowflakeConnection) -> None:
    """Create target tables if they don't already exist."""
    with conn.cursor() as cur:
        cur.execute(CREATE_FINANCIALS_TABLE)
        cur.execute(CREATE_MARKET_TABLE)


# ---------------------------------------------------------------------------
# Loaders
# ---------------------------------------------------------------------------

def load_financials(
    conn: snowflake.connector.SnowflakeConnection,
    data: FinancialData,
) -> None:
    """Insert a single FinancialData record into Snowflake."""
    sql = f"""
        INSERT INTO {FINANCIALS_TABLE} (
            ticker, cik, period,
            capex, operating_cash_flow, revenue, operating_income,
            net_income, d_and_a, total_debt, cash_and_equivalents
        ) VALUES (
            %(ticker)s, %(cik)s, %(period)s,
            %(capex)s, %(operating_cash_flow)s, %(revenue)s, %(operating_income)s,
            %(net_income)s, %(d_and_a)s, %(total_debt)s, %(cash_and_equivalents)s
        )
    """
    with conn.cursor() as cur:
        cur.execute(sql, asdict(data))


def load_market_data(
    conn: snowflake.connector.SnowflakeConnection,
    data: MarketData,
) -> None:
    """Insert a single MarketData record into Snowflake."""
    sql = f"""
        INSERT INTO {MARKET_TABLE} (
            ticker, stock_price, eps, market_cap,
            growth_rate, pe_ratio, peg_ratio, ev_ebitda
        ) VALUES (
            %(ticker)s, %(stock_price)s, %(eps)s, %(market_cap)s,
            %(growth_rate)s, %(pe_ratio)s, %(peg_ratio)s, %(ev_ebitda)s
        )
    """
    with conn.cursor() as cur:
        cur.execute(sql, asdict(data))


def load_all(
    conn: snowflake.connector.SnowflakeConnection,
    financials: Optional[FinancialData] = None,
    market: Optional[MarketData] = None,
) -> None:
    """
    Convenience wrapper — load whichever data objects are provided.
    Commits on success, rolls back on error.
    """
    try:
        if financials:
            load_financials(conn, financials)
        if market:
            load_market_data(conn, market)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from edgar_scraper import scrape_financials
    from yahoo_scraper import scrape_market_data

    TICKER = "AAPL"
    CIK    = "320193"

    financials = scrape_financials(ticker=TICKER, cik=CIK)
    market     = scrape_market_data(ticker=TICKER)

    with get_connection() as conn:
        create_tables(conn)
        load_all(conn, financials=financials, market=market)

    print(f"Loaded data for {TICKER}")