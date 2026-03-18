import requests

headers = {
    "User-Agent": "ai_bubble_project elperez750@gmail.com",
    "Accept-Encoding": "gzip, deflate",
    "Host": "data.sec.gov",
}

# Get huge JSON for all of DR
r = requests.get("https://data.sec.gov/api/xbrl/companyfacts/CIK0001297996.json", headers=headers, timeout=20)

# We get facts or an empy dict if something went wrong
# We then get us-gaap that is inside facts
facts = r.json().get("facts", {}).get("us-gaap", {})


# Debt related keywords
keywords = ["debt", "notes", "mortgage", "borrow", "credit", "loan"]
matches = [k for k in facts.keys() if any(kw in k.lower() for kw in keywords)]

print("All debt-related tags filed by Digital Realty:\n")
for tag in sorted(matches):
    entries = facts[tag].get("units", {}).get("USD", [])
    annual = [e for e in entries if e.get("form") == "10-K" and e.get("fp") == "FY"]
    if annual:
        annual.sort(key=lambda x: x["end"], reverse=True)
        print(f"  {tag}")
        for e in annual[:4]:
            print(f"    FY{e.get('fy')}  end={e.get('end')}  val={e.get('val'):,.0f}")