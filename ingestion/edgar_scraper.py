"""
edgar_scraper.py

================================================================================
WHAT THIS FILE DOES
================================================================================
This script pulls historical financial data for US-listed companies directly
from the SEC's free public API (EDGAR). It collects 8 key financial metrics
for each company across a range of fiscal years and returns them as structured
Python objects that can then be loaded into a database like Snowflake.

You give it a ticker, a CIK (SEC company ID), and a year range — it handles
the rest.

================================================================================
HOW THE EDGAR API WORKS (what you need to know to scale this)
================================================================================
EDGAR exposes financial data through a concept called "Company Facts". Every
public company that files with the SEC has a unique ID called a CIK (Central
Index Key). Using that CIK you can hit a single endpoint that returns ALL of
a company's reported financial data in one JSON blob.

  Endpoint:
    GET https://data.sec.gov/api/xbrl/companyfacts/CIK{10-digit-CIK}.json

  Example (Apple):
    https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json

  Important rules:
    - The CIK must be zero-padded to exactly 10 digits (e.g. "320193" → "0000320193")
    - The SEC requires a User-Agent header identifying your app + email address.
      If you omit it, your requests will be blocked (HTTP 403).
    - No API key needed — this is a free, public endpoint.
    - Rate limit: ~10 requests/second. Be respectful, especially when looping
      over many tickers.

  What the response looks like (simplified):
    {
      "cik": 320193,
      "entityName": "Apple Inc.",
      "facts": {
        "us-gaap": {
          "NetIncomeLoss": {
            "units": {
              "USD": [
                { "end": "2023-09-30", "val": 96995000000, "form": "10-K",
                  "fp": "FY", "fy": 2023, "filed": "2023-11-03" },
                { "end": "2022-09-24", "val": 99803000000, "form": "10-K",
                  "fp": "FY", "fy": 2022, ... },
                ... (every quarter and annual filing ever submitted)
              ]
            }
          },
          "Revenues": { ... },
          ... (hundreds of other concepts)
        }
      }
    }

  Key fields in each data entry:
    - "end"   : The period end date (e.g. "2023-12-31")
    - "val"   : The reported value in USD (raw number, not in millions)
    - "form"  : The SEC filing type ("10-K" = annual, "10-Q" = quarterly)
    - "fp"    : Fiscal period ("FY" = full year, "Q1"/"Q2"/"Q3"/"Q4" = quarters)
    - "fy"    : The fiscal year integer (e.g. 2023)
    - "filed" : Date the filing was submitted to the SEC

  We filter on form="10-K" AND fp="FY" to get annual figures only and avoid
  double-counting quarterly filings.

================================================================================
XBRL CONCEPT TAGS — what they are and why there are multiple per field
================================================================================
The financial data is tagged using a standard called XBRL (eXtensible Business
Reporting Language). Each financial line item has a standardized tag name under
the "us-gaap" namespace (US Generally Accepted Accounting Principles).

The problem: not every company uses the same tag for the same concept.
For example, "revenue" might be tagged as:
  - "Revenues"                                            (older filers)
  - "RevenueFromContractWithCustomerExcludingAssessedTax" (post-2018 ASC 606 standard)
  - "SalesRevenueNet"                                     (legacy tag)

That's why CONCEPT_MAP has a list of fallback tags per field. The scraper tries
them in order and uses the first one that has data.

If you add a new company and a field comes back as None, it usually means that
company uses a non-standard or custom tag. You can look it up by searching the
company's 10-K filing on https://efts.sec.gov/LATEST/search-index?q= or by
inspecting the raw facts JSON for that company's CIK.

================================================================================
SCALING TO OTHER COUNTRIES
================================================================================
EDGAR only covers US-listed companies (SEC filers). For non-US companies you
will need a different data source. Some options:
  - UK/EU: XBRL filings via national registrars (Companies House for UK)
  - Global: Commercial APIs like Refinitiv, FactSet, or free ones like
    Financial Modeling Prep (FMP) or Alpha Vantage
  - The FinancialData dataclass below is source-agnostic — you can reuse it
    from a different scraper and point the same Snowflake loader at it.
  - The "data_source" field on FinancialData is set to "EDGAR" automatically.
    For other scrapers, override that field so you know in Snowflake where
    each row came from.

================================================================================
FILE STRUCTURE
================================================================================
  HEADERS          — HTTP headers sent with every request (User-Agent required by SEC)
  CONCEPT_MAP      — Maps our field names to lists of XBRL tag fallbacks
  FinancialData    — Dataclass that holds one company's data for one fiscal year
  fetch_company_facts()  — Makes the HTTP request to EDGAR, returns raw JSON
  get_concept_values()   — Drills into the JSON to find all values for one tag
  latest_annual_value()  — Picks the right annual value for a given fiscal year
  sum_latest_annual()    — Special handler for total_debt (tries aggregate first,
                           then falls back to summing sub-components)
  scrape_financials()    — Orchestrates everything; returns a list of FinancialData
                           objects, one per fiscal year in the requested range
"""

import requests
from dataclasses import dataclass, field
from typing import List, Optional



EDGAR_BASE_URL = "https://data.sec.gov/api/xbrl/companyfacts"

# Required by SEC — identify your app and contact info
HEADERS = {
    "User-Agent": "ai_bubble_project elperez750@gmail.com",
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------
# One instance of FinancialData represents a single company for a single fiscal
# year. scrape_financials() returns a list of these — one per year in the range.
#
# All dollar fields are raw USD (not in millions/billions). They will be None
# if the company didn't file that concept for that year — this is expected and
# not a bug (see d_and_a note in CONCEPT_MAP below).
#
# data_source is set automatically to "EDGAR" and cannot be changed at
# construction time (init=False). This is useful later in Snowflake so you know
# which scraper produced each row.
# ---------------------------------------------------------------------------


@dataclass
class FinancialData:
    company_name: str
    data_source: str = field(default="EDGAR", init=False)
    ticker: str
    cik: str
    period: str  # e.g. "2023-12-31"
    capex: Optional[float] = None
    operating_cash_flow: Optional[float] = None
    revenue: Optional[float] = None
    operating_income: Optional[float] = None
    net_income: Optional[float] = None
    d_and_a: Optional[float] = None  # Depreciation & Amortization
    total_debt: Optional[float] = None
    cash_and_equivalents: Optional[float] = None
    fiscal_year: int = None


# ---------------------------------------------------------------------------
# XBRL concept tag mappings
# ---------------------------------------------------------------------------
# Each key is one of our target fields. The value is an ordered list of XBRL
# us-gaap tag names to try. The scraper always tries them left-to-right and
# stops at the first one that has data for the requested year.
#
# Why multiple tags per field?
#   SEC reporting standards have changed over time, and different companies
#   use different tags for the same economic concept. Having fallbacks means
#   we capture data from more companies without writing company-specific logic.
#
# When adding a new company:
#   If a field is unexpectedly None, open the raw EDGAR facts JSON for that
#   company's CIK and search for keywords related to the concept. Add any new
#   tag names you find to the relevant list here — it will then work for that
#   company AND any others that happen to use the same tag.
#
# Field-by-field notes:
#   capex             — Reported as a cash outflow (positive number). Three tag
#                       variants cover different accounting presentation styles.
#   operating_cash_flow — Usually a single standard tag; well-adopted across filers.
#   revenue           — Most variable field. Post-2018 companies moved to the
#                       long "RevenueFromContract..." tag due to ASC 606 changes.
#   operating_income  — Generally consistent. Negative values = operating loss.
#   net_income        — Most reliably filed concept; used as the anchor to
#                       detect the latest period in scrape_financials().
#   d_and_a           — Google (GOOG/GOOGL) did not file a discrete D&A concept
#                       before 2023 — those years will be None. This is a known
#                       gap in the source data, not a scraper bug.
#   total_debt        — Uses sum_latest_annual() instead of latest_annual_value()
#                       because some companies report a single "LongTermDebt" total
#                       while others split it into current and non-current portions.
#                       The function tries the aggregate tag first, then sums the
#                       two sub-components as a fallback.
#   cash_and_equivalents — Second tag includes short-term investments for companies
#                          that report them bundled with cash.
# ---------------------------------------------------------------------------

CONCEPT_MAP = {
    "capex": {
        "default": [
            "PaymentsToAcquireProductiveAssets",

            "PaymentsToAcquirePropertyPlantAndEquipment",
            "CapitalExpenditures",
        ],

       
        "EQIX": [
            "PaymentsToAcquireRealEstate",
          "PaymentsToAcquireOtherPropertyPlantAndEquipment",
          

        ],
        "DLR": [
            "PaymentsToAcquireRealEstate",
            "PaymentsToDevelopRealEstateAssets",
            "PaymentsToAcquireRealEstateHeldForInvestment",
        ],
    },
    "total_debt": {
        "default": ["LongTermDebt",  "LongTermDebtNoncurrent"],
        "ORCL": ["LongTermNotesPayable", "LongTermDebt"],
        "IRM": [
            "LongTermDebtAndCapitalLeaseObligations",
            "DebtAndCapitalLeaseObligations",
        ],
        "MU": ['LongTermDebtAndCapitalLeaseObligations', 'DebtCurrent'],
        "DLR": ['SeniorNotes', 'LineOfCredit', 'SecuredDebt', 'UnsecuredDebt'],
        "AVGO": ["LongTermDebtAndCapitalLeaseObligations", "DebtCurrent"],
    },
    "net_income": {
        "default": ["NetIncomeLoss"],
        "IRM": ["ProfitLoss", "NetIncomeLoss"],
    },
    "operating_cash_flow": {
        "default": ["NetCashProvidedByUsedInOperatingActivities"],
    },

    "revenue": {
        "default": [
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "SalesRevenueNet",
        ]
    },
    "operating_income": {
        "default": ["OperatingIncomeLoss"],
    },
  
    "d_and_a": {
        "default": [
            "DepreciationDepletionAndAmortization",
            "DepreciationAndAmortization",
            "Depreciation",  # MSFT fallback
        ]
    },
        # Note: Google (GOOG) did not report a discrete D&A concept pre-2023
        # 2020-2022 will be None — acceptable gap, not a scraper bug
    

    "cash_and_equivalents": {
        "default": [
            "CashAndCashEquivalentsAtCarryingValue",
            "CashCashEquivalentsAndShortTermInvestments",
        ]
    },
}


# ---------------------------------------------------------------------------
# Core helpers
# ---------------------------------------------------------------------------


def fetch_company_facts(cik: str) -> dict:
    """
    Hit the EDGAR Company Facts endpoint and return the full JSON response.

    The CIK is zero-padded to 10 digits before the request is made — this is
    a hard requirement of the API URL format (e.g. "320193" becomes
    "CIK0000320193.json"). The response is a large JSON object containing
    every financial concept ever reported by this company across all filings.

    Raises requests.HTTPError if the request fails (e.g. invalid CIK = 404,
    missing User-Agent header = 403).
    """

    # CIK must be zero-padded to 10 digits
    cik_padded = cik.zfill(10)
    url = f"{EDGAR_BASE_URL}/CIK{cik_padded}.json"
    response = requests.get(url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    return response.json()


def get_concept_values(facts: dict, concept: str, unit: str = "USD") -> list[dict]:
    """
    Drill into the EDGAR facts JSON and return all reported data points for a
    single XBRL concept tag.

    The path inside the JSON is always:
      facts["facts"]["us-gaap"][concept]["units"][unit]

    Each item in the returned list is one filing entry, e.g.:
      {
        "end":    "2023-12-31",   # period end date
        "val":    96995000000,    # raw USD value
        "form":   "10-K",         # filing type (10-K = annual, 10-Q = quarterly)
        "fp":     "FY",           # fiscal period (FY = full year)
        "fy":     2023,           # fiscal year integer
        "filed":  "2023-11-03"    # date submitted to SEC
      }

    Returns an empty list (not an error) if the concept doesn't exist for this
    company — this is the expected signal that we should try the next fallback
    tag in CONCEPT_MAP.

    The unit parameter defaults to "USD". For share-count concepts you would
    pass "shares" instead, but we don't use those here.
    """
    try:
        return facts["facts"]["us-gaap"][concept]["units"][unit]
    except KeyError:
        return []


def latest_annual_value(facts: dict, concepts: list[str], fy: int, ticker: str) -> Optional[float]:
    """
    Given a list of fallback concept tags and a target fiscal year, return the
    annual reported value for the first tag that has data.

    The three filters applied to each entry ensure we only pick up real
    full-year annual filings:
      - form == "10-K"          only annual reports (not 10-Q quarterly)
      - fp   == "FY"            only full-year periods (not Q1/Q2/Q3/Q4)
      - fy   == fy              the fiscal year integer matches what we asked for
      - end starts with str(fy) period end date is in the right calendar year

    The last filter (end.startswith) is a safety net for fiscal years that
    technically fall in different calendar years — e.g. Apple's fiscal year
    ends in September so "FY2023" ends on "2023-09-30", which still starts
    with "2023". Without this filter you could pick up the wrong year's data
    if a company restated a prior filing.

    If multiple entries pass all filters (e.g. amended filings), we take the
    one with the latest end date. Returns None if no matching entry found
    across all fallback tags.
    """

    # If this ticker has a custom key in the concept dict, use that tag list.
    # Otherwise fall back to "default".
    tag_list = concepts.get(ticker, concepts["default"])

    for concept in tag_list:
        entries = get_concept_values(facts, concept)
        annual = [
            e
            for e in entries
            if e.get("form") == "10-K"
            and e.get("fp") == "FY"
            and e.get("end", "").startswith(str(fy))
        ]
        if annual:
            # Sort by period end date descending, take the latest
            annual.sort(key=lambda x: x["end"], reverse=True)
            return float(annual[0]["val"])

    return None
       


def sum_latest_annual(facts: dict, concepts: list[str], fy: int, ticker: str) -> Optional[float]:
    """
    Special handler for total_debt — tries to get a single aggregate value
    first, then falls back to summing split components.

    Why this exists:
      Some companies (e.g. MSFT) report "LongTermDebt" as a single line that
      already includes both current and non-current portions. Others report them
      separately as "LongTermDebtNoncurrent" and "LongTermDebtCurrent". If we
      used latest_annual_value() we'd only get one or the other, not the total.

    Logic:
      1. Try "LongTermDebt" as a single aggregate value. If found, return it.
      2. If not found, try "LongTermDebtNoncurrent" + "LongTermDebtCurrent"
         and sum whatever is available. Returns None only if both are missing.

    The same annual filing filters from latest_annual_value() are applied here
    (10-K, FY, matching fiscal year and end-date prefix).
    """
    tag_list = concepts.get(ticker, concepts["default"])


    if ticker == "DLR" or ticker == "MU" or ticker == "AVGO":
        total = None
        for concept in tag_list:
            entries = get_concept_values(facts, concept)
            matches = [
                e
                for e in entries
                if e.get("form") == "10-K"
                and e.get("fp") == "FY"
                and e.get("end", "").startswith(str(fy))
            ]

            # If we get a match, we sum it to the total
            if matches:
                matches.sort(key=lambda x: x["end"], reverse=True)
                total = (total or 0) + float(matches[0]["val"])

        return total        
    

    for concept in tag_list:
        entries = get_concept_values(facts, concept)
        match = [
            e for e in entries
            if e.get("form") == "10-K"
            and e.get("fp") == "FY"
            and e.get("end", "").startswith(str(fy))
        ]
        if match:
            return float(match[0]["val"])

    # fallback: sum Noncurrent + Current
    total = None
    for concept in tag_list:
        entries = get_concept_values(facts, concept)
        match = [
            e for e in entries
            if e.get("form") == "10-K"
            and e.get("fp") == "FY"
            and e.get("end", "").startswith(str(fy))
        ]
        if match:
            total = (total or 0) + float(match[0]["val"])
    return total


# ---------------------------------------------------------------------------
# Capex resolver
# ---------------------------------------------------------------------------
# Capex gets its own function because the CONCEPT_MAP["capex"] entry is a
# dict (not a plain list like other fields) to support REIT companies that
# split capital spend across multiple tags that must be SUMMED — not tried
# one-by-one. For all other companies the default list is used and we return
# the first tag that has data, exactly like latest_annual_value() does.
#
# To add a new REIT or company with split capex tags:
#   1. Add a ticker key to CONCEPT_MAP["capex"] with the list of tags to sum.
#   2. No other code change needed — get_capex() will pick it up automatically.
# ---------------------------------------------------------------------------


def get_capex(facts: dict, ticker: str, fy: int) -> Optional[float]:
    """
    Resolve capex for a given ticker and fiscal year.

    Two modes depending on whether the ticker has a dedicated entry in
    CONCEPT_MAP["capex"]:

    Ticker-specific mode (e.g. EQIX, DLR):
      These are REITs that split capital spend across several tags (real estate
      acquisitions, development costs, PP&E, etc.). Each tag represents a real
      and distinct category of capex, so we SUM all of them together to get the
      true total. We still take only the most recent 10-K FY entry per tag.

    Default mode (everyone else):
      Falls through to latest_annual_value() with the "default" tag list.
      Returns the first tag that has data — no summing.
    """
    capex_map = CONCEPT_MAP["capex"]

    # Will check if the ticker is Equinix or Digital Realty, which are the special cases (for now)
    if ticker in capex_map:
        # Get the dictionary
        concepts = capex_map[ticker]
        total = None
        for concept in concepts:
            entries = get_concept_values(facts, concept)
            matches = [
                e
                for e in entries
                if e.get("form") == "10-K"
                and e.get("fp") == "FY"
                and e.get("fy") == fy
                and e.get("end", "").startswith(str(fy))
            ]

            # If we get a match, we sum it to the total
            if matches:
                matches.sort(key=lambda x: x["end"], reverse=True)
                total = (total or 0) + float(matches[0]["val"])
        return total
    else:
        # Default path: simply return the default array
        return latest_annual_value(facts, capex_map, fy, ticker)


# ---------------------------------------------------------------------------
# Main scraper
# ---------------------------------------------------------------------------


def scrape_financials(
    ticker: str, cik: str, from_year: int, to_year: int
) -> List[FinancialData]:
    """
    Main entry point. Fetches all financial data for a company across a range
    of fiscal years and returns a list of FinancialData objects.

    How it works:
      1. Makes a single HTTP request to EDGAR to download ALL facts for this
         company (fetch_company_facts). This one request contains data for
         every year — we don't make separate requests per year.
      2. Extracts the company's legal name from the top-level JSON.
      3. Loops over each year in [from_year, to_year] and builds a
         FinancialData object by calling the helper functions for each field.
      4. Returns the full list — one FinancialData per year.

    Args:
      ticker    : Stock ticker symbol (e.g. "AAPL"). Used for labeling only —
                  EDGAR doesn't use tickers, it uses CIKs.
      cik       : SEC Central Index Key. Can be found by searching the company
                  at https://www.sec.gov/cgi-bin/browse-edgar. Pass with or
                  without leading zeros — the scraper pads it automatically.
      from_year : First fiscal year to retrieve (inclusive), e.g. 2020.
      to_year   : Last fiscal year to retrieve (inclusive), e.g. 2025. If the
                  company hasn't filed for a future year yet, those fields
                  will simply be None.

    Returns:
      List[FinancialData] — ordered from from_year to to_year. Each object
      has period set to "{year}-12-31". Note: this assumes a December fiscal
      year end. Companies with non-December fiscal years (e.g. Apple ends in
      September) will still have their data correctly matched because the XBRL
      fy field is used for filtering, not the period string.
    """

    # This will make the call to the api using the cik and return the full company facts JSON, which we can then parse for the relevant fields
    facts = fetch_company_facts(cik)
    company_name = facts.get("entityName", "Unknown Company")

    # Determine the period end date from net income (most reliably filed)
    period = "unknown"
    all_information = []
    

    for i in range(from_year, to_year + 1):
        # Filter entries for the specific fiscal year
        period = f"{i}-12-31"  # Assuming fiscal year ends on December 31
        financial_data = FinancialData(
            company_name=company_name,
            ticker=ticker,
            cik=cik,
            period=period,
            capex=get_capex(facts, ticker, i),
            operating_cash_flow=latest_annual_value(
                facts, CONCEPT_MAP["operating_cash_flow"], i, ticker
            ),
            revenue=latest_annual_value(facts, CONCEPT_MAP["revenue"], i, ticker),
            operating_income=latest_annual_value(
                facts, CONCEPT_MAP["operating_income"], i, ticker
            ),
            net_income=latest_annual_value(facts, CONCEPT_MAP["net_income"], i, ticker),
            d_and_a=latest_annual_value(facts, CONCEPT_MAP["d_and_a"], i, ticker),
            total_debt=sum_latest_annual(facts, CONCEPT_MAP["total_debt"], i, ticker),
            cash_and_equivalents=latest_annual_value(
                facts, CONCEPT_MAP["cash_and_equivalents"], i, ticker
            ),
            fiscal_year=i,
        )

        all_information.append(financial_data)
    return all_information


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Example: Apple Inc. — CIK 320193

    """
    Companies to add:

    Nvidia
    AMD
    Intel
    Broadcom
    Micron
    
    """

    # We would have our loop here for all of the CIK for the companies
    tickers = {
        # "AAPL": "320193",
        # "MSFT": "789019",
        # "GOOG": "1652044",
        # "AMZN": "0001018724",
        # "ORCL": "1341439",    # Oracle Corporation
        # "CRWV": "1769628",    # CoreWeave
        # "PLTR": "1321655",    # Palantir Technologies
        # "AI":   "1577526",    # C3.ai
        # "PATH": "1734722",    # UiPath
        # "ARM":  "1973239",    # ARM Holdings
        # "EQIX": "1101239",  # Equinix
        # "DLR": "1297996",  # Digital Realty Trust
        # "IRM": "1020569",  # Iron Mountain
        # "VRT": "1674101",  # Vertiv Holdings

        "NVDA": "0001045810",  # Nvidia Corporation
        "AMD": "00002488",      # Advanced Micro Devices
        "INTC": "000050863",   # Intel Corporation
        "AVGO": "0001730168", # Broadcom Inc.
        "MU": "0000723125",    # Micron Technology
    }

    '''
    Notes

    - Could not get Nvidia capex for 2020 and 2021. Insert manually
    - Broadcom has no net income for 2020, 2021, and 2025.
    - 
    '''


    '''
    Things to fix:

    - Intel does not fetch cash and equivalents    
    '''

    for ticker in tickers:
        print(ticker)

        result = scrape_financials(
            ticker=ticker, cik=tickers[ticker], from_year=2020, to_year=2025
        )

        for data in result:
            print(f"Company: {data.company_name} (CIK: {data.cik})")
            print(f"Period: {data.period}")
            print(f"CapEx: {data.capex}")
            print(f"Operating Cash Flow: {data.operating_cash_flow}")
            print(f"Revenue: {data.revenue}")
            print(f"Operating Income: {data.operating_income}")
            print(f"Net Income: {data.net_income}")
            print(f"Depreciation & Amortization: {data.d_and_a}")
            print(f"Total Debt: {data.total_debt}")
            print(f"Cash & Equivalents: {data.cash_and_equivalents}")
            print(f"Fiscal Year: {data.fiscal_year}")
