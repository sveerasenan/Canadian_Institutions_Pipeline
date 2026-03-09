import httpx
from models import Institution
from processing.enrichment import enrich_institution
from config import USER_AGENT

print("="*60)
print("TEST 1: Fire Fighters Museum (clean URL, should not canonicalize)")
print("="*60)

inst1 = Institution(
    museum_name='Fire Fighters Museum',
    category='Museums',
    website_url='https://wpgfiremuseum.ca'
)
headers = {
    'User-Agent': USER_AGENT,
    'Accept': 'text/html,application/xhtml+xml',
    'Accept-Language': 'en-CA,en;q=0.9',
}
with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    enrich_institution(inst1, client, province='Manitoba')

print('website_url:', inst1.website_url)
print('direct_email:', inst1.direct_email)
print('phone:', inst1.phone_number, inst1.phone_extension)
print('facebook:', inst1.facebook_url)
print('contact:', inst1.contact_first_name, inst1.contact_last_name, inst1.designation)
print('status:', inst1.status)

print("\n" + "="*60)
print("TEST 2: Fort Garry (legacy URL with query, should canonicalize)")
print("="*60)

inst2 = Institution(
    museum_name='Fort Garry Horse Museum & Archives',
    category='Museums',
    website_url='https://fortgarryhorse.ca/index.php?option=com_jreviews'
)
with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    enrich_institution(inst2, client, province='Manitoba')

print('website_url:', inst2.website_url)
print('direct_email:', inst2.direct_email)
print('phone:', inst2.phone_number, inst2.phone_extension)
print('facebook:', inst2.facebook_url)
print('contact:', inst2.contact_first_name, inst2.contact_last_name, inst2.designation)
print('status:', inst2.status)

print("\n" + "="*60)
print("TEST 3: Fort Garry (no website URL, should discover from Wikipedia)")
print("="*60)

inst3 = Institution(
    museum_name='Fort Garry Horse Museum & Archives',
    category='Museums',
    website_url=''
)
with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    enrich_institution(inst3, client, province='Manitoba')

print('website_url:', inst3.website_url)
print('direct_email:', inst3.direct_email)
print('phone:', inst3.phone_number, inst3.phone_extension)
print('contact:', inst3.contact_first_name, inst3.contact_last_name, inst3.designation)
print('status:', inst3.status)
