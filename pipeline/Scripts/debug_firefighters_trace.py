import httpx
from models import Institution
from processing.enrichment import enrich_institution, _extract_all_contacts
from config import USER_AGENT
from bs4 import BeautifulSoup

inst = Institution(
    museum_name='Fire Fighters Museum',
    category='Museums',
    website_url='https://wpgfiremuseum.ca'
)
headers = {
    'User-Agent': USER_AGENT,
    'Accept': 'text/html,application/xhtml+xml',
    'Accept-Language': 'en-CA,en;q=0.9',
}

print("BEFORE enrichment:")
print(f"  website_url: {inst.website_url}")
print(f"  Contact: {inst.contact_first_name} {inst.contact_last_name} {inst.designation}\n")

# Monkey patch to add debug output
original_extract = _extract_all_contacts

def debug_extract(text):
    result = original_extract(text)
    if result:
        print(f"\n_extract_all_contacts found {len(result)} contacts:")
        for first, last, desig in result[:5]:  # Show first 5
            print(f"  - {first} {last}, {desig}")
    return result

import processing.enrichment
processing.enrichment._extract_all_contacts = debug_extract

with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    enrich_institution(inst, client, province='Manitoba')

print("\nAFTER enrichment:")
print(f"  website_url: {inst.website_url}")
print(f"  direct_email: {inst.direct_email}")
print(f"  phone: {inst.phone_number} {inst.phone_extension}")
print(f"  facebook: {inst.facebook_url}")
print(f"  Contact: {inst.contact_first_name} {inst.contact_last_name} {inst.designation}")
print(f"  status: {inst.status}")
