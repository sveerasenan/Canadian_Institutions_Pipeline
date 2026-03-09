"""Quick script to verify correct OSM relation IDs for Canadian provinces."""
import httpx

CANDIDATES = {
    "Manitoba":        622218,
    "Ontario":         68841,
    "Quebec":          61549,
    "Alberta":         391186,
    "British Columbia":391187,
}

for prov, rel_id in CANDIDATES.items():
    area_id = rel_id + 3_600_000_000
    query = f"""[out:json][timeout:30];
area(id:{area_id})->.a;
(node["tourism"="museum"](area.a););
out count;
"""
    try:
        r = httpx.post(
            "https://overpass-api.de/api/interpreter",
            data={"data": query},
            timeout=40,
        )
        data = r.json()
        count = data.get("elements", [{}])[0].get("tags", {}).get("total", "?")
        print(f"{prov:25s} rel={rel_id}  area={area_id}  museums={count}  HTTP={r.status_code}")
    except Exception as e:
        print(f"{prov:25s} ERROR: {e}")
