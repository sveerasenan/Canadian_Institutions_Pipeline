import httpx
from config import USER_AGENT
from processing.enrichment import _fetch_best_effort

headers = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-CA,en;q=0.9",
}

urls_to_test = [
    "https://www.fortgarryhorse.ca/",
    "https://fortgarryhorse.ca/",
]

with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    for url in urls_to_test:
        print(f"\n{'='*60}")
        print(f"Testing: {url}")
        print('='*60)
        
        html = _fetch_best_effort(url, client, None)
        if html:
            print(f"Fetched: {len(html)} bytes")
            
            # Check for contact info
            has_gord = "Gord" in html and "Crossley" in html
            has_email = "38cbgrecruiting" in html
            has_museum_email = "Museum.Director@fortgarryhorse.ca" in html
            
            print(f"Has 'Gord Crossley': {has_gord}")
            print(f"Has '38cbgrecruiting': {has_email}")
            print(f"Has 'Museum.Director': {has_museum_email}")
            
            if has_gord:
                idx = html.find("Gord")
                print(f"\nContext around Gord:")
                print(html[max(0, idx-100):idx+200])
        else:
            print("Failed to fetch")
