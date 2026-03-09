"""Test name-based area lookup vs hardcoded IDs, and verify BC/Manitoba."""
import httpx, time

TESTS = [
    ("Manitoba",         "area[\"name\"~\"^Manitoba$\"][\"admin_level\"=\"4\"]"),
    ("British Columbia", "area[\"name\"~\"^British Columbia$\"][\"admin_level\"=\"4\"]"),
    ("Nova Scotia",      "area[\"name\"~\"^Nova Scotia$\"][\"admin_level\"=\"4\"]"),
    ("Saskatchewan",     "area[\"name\"~\"^Saskatchewan$\"][\"admin_level\"=\"4\"]"),
]

for prov, area_selector in TESTS:
    query = f"""[out:json][timeout:60];
{area_selector}->.a;
(
  node["tourism"="museum"](area.a);
  way["tourism"="museum"](area.a);
  relation["tourism"="museum"](area.a);
);
out count;
"""
    try:
        r = httpx.post("https://overpass-api.de/api/interpreter", data={"data": query}, timeout=70)
        if r.status_code == 200:
            els = r.json().get("elements", [])
            total = els[0].get("tags", {}).get("total", "?") if els else "0"
            print(f"{prov:30s}  museums={total}")
        else:
            print(f"{prov:30s}  HTTP={r.status_code}  {r.text[:120]}")
        time.sleep(3)
    except Exception as e:
        print(f"{prov}  ERROR: {e}")
