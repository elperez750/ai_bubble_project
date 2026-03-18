import requests

headers = {
    "User-Agent": "ai_bubble_project elperez750@gmail.com",
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}

r = requests.get("https://data.sec.gov/api/xbrl/companyfacts/CIK0001101239.json", headers=headers, timeout=20)
facts = r.json().get("facts", {}).get("us-gaap", {})

keywords = ["payment", "capital", "acqui", "propertypla", "develop"]
matches = [k for k in facts.keys() if any(kw in k.lower() for kw in keywords)]

print("All capex-related tags filed by Equinix:\n")
for tag in sorted(matches):
    # Show how many 10-K FY entries exist for this tag
    entries = facts[tag].get("units", {}).get("USD", [])
    annual = [e for e in entries if e.get("form") == "10-K" and e.get("fp") == "FY"]
    if annual:
        annual.sort(key=lambda x: x["end"], reverse=True)
        print(f"  {tag}")
        for e in annual[:4]:
            print(f"    FY{e.get('fy')}  end={e.get('end')}  val={e.get('val'):,.0f}")