import requests

headers = {
    "User-Agent": "ai_bubble_project elperez750@gmail.com",
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}

r = requests.get("https://data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json", headers=headers, timeout=20)
facts = r.json().get("facts", {}).get("us-gaap", {})

keywords = ["debt", "liability", "acqui", "property", "equipment", "intangible"]
matches = [k for k in facts.keys() if any(kw in k.lower() for kw in keywords)]

print("All capex-related tags filed by Nvidia (10-K only):\n")
for tag in sorted(matches):
    entries = facts[tag].get("units", {}).get("USD", [])
    annual = [
        e for e in entries
        if e.get("form") == "10-K"
        and e.get("fp") == "FY"
        and e.get("end", "") >= "2019-01-01"  # only recent years
    ]
    if annual:
        annual.sort(key=lambda x: x["end"], reverse=True)
        print(f"  {tag}")
        for e in annual[:5]:
            print(f"    end={e.get('end')}  fy={e.get('fy')}  val={e.get('val'):,.0f}")