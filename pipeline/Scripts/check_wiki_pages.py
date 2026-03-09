"""Check which provinces have dedicated Wikipedia museum list pages."""
import httpx, time

PROVINCE_PAGES = {
    "Alberta":                    "List_of_museums_in_Alberta",
    "British Columbia":           "List_of_museums_in_British_Columbia",
    "Manitoba":                   "List_of_museums_in_Manitoba",
    "New Brunswick":              "List_of_museums_in_New_Brunswick",
    "Newfoundland and Labrador":  "List_of_museums_in_Newfoundland_and_Labrador",
    "Northwest Territories":      "List_of_museums_in_the_Northwest_Territories",
    "Nova Scotia":                "List_of_museums_in_Nova_Scotia",
    "Nunavut":                    "List_of_museums_in_Nunavut",
    "Ontario":                    "List_of_museums_in_Ontario",
    "Prince Edward Island":       "List_of_museums_in_Prince_Edward_Island",
    "Quebec":                     "List_of_museums_in_Quebec",
    "Saskatchewan":               "List_of_museums_in_Saskatchewan",
    "Yukon":                      "List_of_museums_in_Yukon",
}

headers = {"User-Agent": "CanadianInstitutionsPipeline/1.0 (check script)"}
with httpx.Client(headers=headers, follow_redirects=True) as client:
    for prov, page in PROVINCE_PAGES.items():
        url = f"https://en.wikipedia.org/wiki/{page}"
        try:
            r = client.head(url, timeout=10)
            status = r.status_code
            final_url = str(r.url)
            redirected = "REDIRECT" if final_url != url else ""
            print(f"{prov:35s}  {status}  {redirected}")
        except Exception as e:
            print(f"{prov:35s}  ERROR: {e}")
        time.sleep(0.3)
