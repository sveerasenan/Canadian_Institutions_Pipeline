"""Test enrichment for jhcwc.org website."""

import logging
from models import Institution
from processing.enrichment import enrich_institution
import httpx

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s  %(levelname)-8s %(name)s  %(message)s",
    datefmt="%H:%M:%S",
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
print("Testing https://www.jhcwc.org/")
print("="*70 + "\n")

print("Before enrichment:")
print(f"  Website: {inst.website_url}")
print(f"  Email:   {inst.direct_email or '(none)'}")
print(f"  Phone:   {inst.phone_number or '(none)'}")
print(f"  Facebook: {inst.facebook_url or '(none)'}")
print(f"  Status:  {inst.status or '(none)'}")
print()

# Enrich
client = httpx.Client(timeout=20, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})
enrich_institution(inst, client, province="Manitoba")
client.close()

print("\n" + "="*70)
print("After enrichment:")
print("="*70 + "\n")

print(f"  Website: {inst.website_url}")
print(f"  Email:   {inst.direct_email or '(none)'}")
print(f"  Phone:   {inst.phone_number or '(none)'}")
print(f"  Facebook: {inst.facebook_url or '(none)'}")
print(f"  Status:  {inst.status or '(none)'}")
print(f"  Contact: {inst.contact_first_name} {inst.contact_last_name}")
print(f"  Designation: {inst.designation or '(none)'}")
print()

# Check for issues
issues = []
if not inst.direct_email:
    issues.append("Email not extracted")
if not inst.phone_number:
    issues.append("Phone not extracted")
if not inst.facebook_url:
    issues.append("Facebook URL not extracted")

if issues:
    print("ISSUES FOUND:")
    for issue in issues:
        print(f"  - {issue}")
else:
    print("All data extracted successfully!")
