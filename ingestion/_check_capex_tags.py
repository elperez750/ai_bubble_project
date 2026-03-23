import requests

headers = {
    "User-Agent": "ai_bubble_project elperez750@gmail.com",
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov"
}

companies = {
    'NVDA': '0001045810',  # Nvidia Corporation
}

keywords = ["payment", "capital", "acqui", "propertypla"]

for ticker, cik in companies.items():
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    r = requests.get(url, headers=headers, timeout=20)
    facts = r.json().get("facts", {}).get("us-gaap", {})
    matches = [k for k in facts.keys() if any(kw in k.lower() for kw in keywords)]
    print(f"\n{ticker}:")
    for m in sorted(matches):
        print(f"  {m}")