"""Debug enrichment for jhcwc.org with detailed logging."""

import logging
from models import Institution
from processing.enrichment import enrich_institution
import httpx

logging.basicConfig(
    level=logging.DEBUG,
    format="%(levelname)-8s %(name)s: %(message)s",
)

# Create test institution
inst = Institution(
    museum_name="Jewish Heritage Centre of Western Canada",
    category="Museums",
    website_url="https://www.jhcwc.org/",
    latitude=49.8951,
    longitude=-97.1384,
)

print("\n" + "="*70)
print("Detailed debugging for https://www.jhcwc.org/")
print("="*70 + "\n")

# Enrich
client = httpx.Client(timeout=20, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})
enrich_institution(inst, client, province="Manitoba")
client.close()

print("\n" + "="*70)
print("Results:")
print("="*70)
print(f"  Email:   {inst.direct_email or '(none)'}")
print(f"  Phone:   {inst.phone_number or '(none)'}")
print(f"  Facebook: {inst.facebook_url or '(none)'}")
