"""Verify all Canadian province relation IDs with full (node+way+relation) count."""
import httpx, time

ALL_CANDIDATES = {
    "Alberta":                    391186,
    "British Columbia":           391187,
    "Manitoba":                   622218,
    "New Brunswick":              715819,
    "Newfoundland and Labrador":  716625,
    "Northwest Territories":      391184,
    "Nova Scotia":                715820,
    "Nunavut":                    2185343,
    "Ontario":                    68841,
    "Prince Edward Island":       721082,
    "Quebec":                     61549,
    "Saskatchewan":               391188,
    "Yukon":                      391183,
}

for prov, rel_id in ALL_CANDIDATES.items():
    area_id = rel_id + 3_600_000_000
    # Include all element types
    query = f"""[out:json][timeout:30];
area(id:{area_id})->.a;
(
  node["tourism"="museum"](area.a);
  way["tourism"="museum"](area.a);
  relation["tourism"="museum"](area.a);
);
out count;
"""
    try:
        r = httpx.post(
            "https://overpass-api.de/api/interpreter",
            data={"data": query},
            timeout=35,
        )
        if r.status_code == 200:
            data = r.json()
            els = data.get("elements", [])
            total = els[0].get("tags", {}).get("total", "?") if els else "0"
            print(f"{prov:35s} rel={rel_id:<10}  museums={total}")
        else:
            print(f"{prov:35s} rel={rel_id:<10}  HTTP={r.status_code}")
        time.sleep(1)
    except Exception as e:
        print(f"{prov:35s} ERROR: {e}")
