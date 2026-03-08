from edgar_scraper import fetch_company_facts, get_concept_values



facts = fetch_company_facts("1652044")

for concept in facts["facts"]["us-gaap"].keys():
    if "depreciation" in concept.lower() or "amortization" in concept.lower():
        entries = facts["facts"]["us-gaap"][concept]["units"].get("USD", [])
        annual = [e for e in entries
                  if e.get("fp") == "FY"
                  and e.get("form") == "10-K"
                  and e.get("end", "").startswith("2020")]
        if annual:
            print(f"{concept}: {annual[0]['val']:,}")