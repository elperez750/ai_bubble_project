"""
edgar_scraper.py

Fetches financial data from the SEC EDGAR API for a given company (by CIK).

Fields retrieved:
  - capex               (Capital Expenditures)
  - operating_cash_flow (Net Cash from Operating Activities)
  - revenue             (Revenues / Net Sales)
  - operating_income    (Operating Income / Loss)
  - net_income          (Net Income / Loss)
  - d_and_a             (Depreciation & Amortization)
  - total_debt          (Long-term + Short-term Debt)
  - cash_and_equivalents

EDGAR Company Facts API:
  https://data.sec.gov/api/xbrl/companyfacts/CIK{CIK}.json
"""

import requests
from dataclasses import dataclass, field
from typing import Optional


EDGAR_BASE_URL = "https://data.sec.gov/api/xbrl/companyfacts"

# Required by SEC — identify your app and contact info
HEADERS = {
    "User-Agent": "ai_bubble_project elperez750@gmail.com",
    "Accept-Encoding": 'gzip, deflate',
    "Host": 'www.sec.gov'
}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class FinancialData:
    ticker: str
    cik: str
    period: str                          # e.g. "2023-12-31"
    capex: Optional[float] = None
    operating_cash_flow: Optional[float] = None
    revenue: Optional[float] = None
    operating_income: Optional[float] = None
    net_income: Optional[float] = None
    d_and_a: Optional[float] = None      # Depreciation & Amortization
    total_debt: Optional[float] = None
    cash_and_equivalents: Optional[float] = None


# ---------------------------------------------------------------------------
# EDGAR concept tag mappings
# XBRL us-gaap concept names used by most filers.
# Some companies use custom tags — extend as needed.
# ---------------------------------------------------------------------------

CONCEPT_MAP = {
    "capex":                 ["PaymentsToAcquirePropertyPlantAndEquipment"],
    "operating_cash_flow":   ["NetCashProvidedByUsedInOperatingActivities"],
    "revenue":               ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                               "SalesRevenueNet"],
    "operating_income":      ["OperatingIncomeLoss"],
    "net_income":            ["NetIncomeLoss"],
    "d_and_a":               ["DepreciationDepletionAndAmortization",
                               "DepreciationAndAmortization"],
    "total_debt":            ["LongTermDebt", "DebtCurrent"],  # summed
    "cash_and_equivalents":  ["CashAndCashEquivalentsAtCarryingValue",
                               "CashCashEquivalentsAndShortTermInvestments"],
}


# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------

def fetch_company_facts(cik: str) -> dict:
    """Download the full XBRL company facts JSON from EDGAR."""

    # CIK must be zero-padded to 10 digits
    cik_padded = cik.zfill(10)
    url = f"{EDGAR_BASE_URL}/CIK{cik_padded}.json"
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    return response.json()


def get_concept_values(facts: dict, concept: str, unit: str = "USD") -> list[dict]:
    """
    Return all reported values for a single us-gaap concept.

    Each entry looks like:
      {"end": "2023-12-31", "val": 1234567, "form": "10-K", ...}
    """
    try:
        return facts["facts"]["us-gaap"][concept]["units"][unit]
    except KeyError:
        return []


def latest_annual_value(facts: dict, concepts: list[str]) -> Optional[float]:
    """
    Try each concept in order; return the most recent 10-K annual value found.
    Returns None if nothing found.
    """
    for concept in concepts:
        entries = get_concept_values(facts, concept)
        annual = [e for e in entries if e.get("form") == "10-K"]
        if annual:
            # Sort by period end date descending, take the latest
            annual.sort(key=lambda x: x["end"], reverse=True)
            return float(annual[0]["val"])
    return None


def sum_latest_annual(facts: dict, concepts: list[str]) -> Optional[float]:
    """
    Sum the latest annual values across multiple concepts (e.g. total_debt).
    Returns None only if ALL concepts are missing.
    """
    total = None
    for concept in concepts:
        entries = get_concept_values(facts, concept)
        annual = [e for e in entries if e.get("form") == "10-K"]
        if annual:
            annual.sort(key=lambda x: x["end"], reverse=True)
            value = float(annual[0]["val"])
            total = (total or 0.0) + value
    return total


# ---------------------------------------------------------------------------
# Main scraper
# ---------------------------------------------------------------------------

def scrape_financials(ticker: str, cik: str) -> FinancialData:
    """
    Fetch and parse all target financial fields for a company.

    Args:
        ticker: Stock ticker symbol (for labeling only).
        cik:    SEC Central Index Key (numeric string, with or without leading zeros).

    Returns:
        FinancialData populated with the latest annual figures.
    """

    # This will make the call to the api using the cik and return the full company facts JSON, which we can then parse for the relevant fields
    facts = fetch_company_facts(cik)

    # Determine the period end date from net income (most reliably filed)
    period = "unknown"
    net_income_entries = []
    for concept in CONCEPT_MAP["net_income"]:
        entries = get_concept_values(facts, concept)
        annual = [e for e in entries if e.get("form") == "10-K"]
        if annual:
            annual.sort(key=lambda x: x["end"], reverse=True)
            period = annual[0]["end"]
            break

    return FinancialData(
        ticker=ticker,
        cik=cik,
        period=period,
        capex=latest_annual_value(facts, CONCEPT_MAP["capex"]),
        operating_cash_flow=latest_annual_value(facts, CONCEPT_MAP["operating_cash_flow"]),
        revenue=latest_annual_value(facts, CONCEPT_MAP["revenue"]),
        operating_income=latest_annual_value(facts, CONCEPT_MAP["operating_income"]),
        net_income=latest_annual_value(facts, CONCEPT_MAP["net_income"]),
        d_and_a=latest_annual_value(facts, CONCEPT_MAP["d_and_a"]),
        total_debt=sum_latest_annual(facts, CONCEPT_MAP["total_debt"]),
        cash_and_equivalents=latest_annual_value(facts, CONCEPT_MAP["cash_and_equivalents"]),
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Example: Apple Inc. — CIK 320193


    # We would have our loop here for all of the CIK for the companies
    result = scrape_financials(ticker="AAPL", cik="320193")
    print(result)
