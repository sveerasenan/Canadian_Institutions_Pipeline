"""Quick test to verify Manitoba institutions without websites get Travel Manitoba discovery."""

import logging
from models import Institution
from processing.enrichment import enrich_all

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s %(message)s",
    datefmt="%H:%M:%S",
)

# Test institutions similar to what would come from API
test_institutions = [
    Institution(
        museum_name="Plum Coulee Prairie View Elevator Museum",
        category="Museums",
        website_url="",  # No website from API
        latitude=49.190161,
        longitude=-97.7616244,
    ),
    Institution(
        museum_name="Souris Railway Museum",
        category="Museums",
        website_url="",  # No website from API
        latitude=49.620,
        longitude=-100.259,
    ),
    Institution(
        museum_name="Test Museum With Website",
        category="Museums",
        website_url="https://example.com",
        latitude=49.8951,
        longitude=-97.1384,
    ),
]

print("\n" + "="*70)
print("Testing Manitoba Travel Manitoba Discovery")
print("="*70 + "\n")

print("Before enrichment:")
for inst in test_institutions:
    print(f"  {inst.museum_name}")
    print(f"    Website: {inst.website_url or '(none)'}")
    print(f"    Email:   {inst.direct_email or '(none)'}")
    print(f"    Phone:   {inst.phone_number or '(none)'}")
    print()

# Run enrichment
enrich_all(test_institutions, province="Manitoba", disable_playwright=True)

print("\n" + "="*70)
print("After enrichment:")
print("="*70 + "\n")

for inst in test_institutions:
    print(f"  {inst.museum_name}")
    print(f"    Website: {inst.website_url or '(none)'}")
    print(f"    Email:   {inst.direct_email or '(none)'}")
    print(f"    Phone:   {inst.phone_number or '(none)'}")
    print(f"    Facebook: {inst.facebook_url or '(none)'}")
    print()

# Check results
plum_coulee = test_institutions[0]
souris = test_institutions[1]

success_count = 0
if plum_coulee.website_url or plum_coulee.direct_email or plum_coulee.phone_number:
    print("[SUCCESS] Plum Coulee museum was enriched via Travel Manitoba!")
    success_count += 1
else:
    print("[FAILED] Plum Coulee museum was not enriched")

if souris.website_url or souris.direct_email or souris.phone_number or souris.facebook_url:
    print("[SUCCESS] Souris Railway Museum was enriched via Travel Manitoba!")
    success_count += 1
else:
    print("[FAILED] Souris Railway Museum was not enriched")

print(f"\n{success_count}/2 museums successfully enriched")
