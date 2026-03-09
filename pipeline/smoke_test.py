"""Quick smoke test for the fix."""
import logging
import sys
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="%(levelname)-8s %(name)s  %(message)s")

from api.overpass import fetch_institutions
from api.wikipedia import fetch_wikipedia_museums

print("=== Overpass: Manitoba Museums ===")
results = fetch_institutions("Manitoba", ["Museums"], use_cache=False)
print(f"  --> {len(results)} records")
for r in results[:5]:
    print(f"     {r.tags.get('name')}")

print()
print("=== Wikipedia: Manitoba Museums ===")
wiki = fetch_wikipedia_museums(province="Manitoba")
print(f"  --> {len(wiki)} records")
for r in wiki[:5]:
    print(f"     {r.tags.get('name')}")
