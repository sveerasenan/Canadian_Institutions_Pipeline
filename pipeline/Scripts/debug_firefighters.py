import httpx
from config import USER_AGENT
from processing.enrichment import _candidate_website_urls, _fetch_best_effort, _html_signal

url = "https://wpgfiremuseum.ca"
headers = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-CA,en;q=0.9",
}

print("Testing candidate URLs for:", url)
candidates = _candidate_website_urls(url)
print("Candidates:", candidates)
print()

with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    for candidate in candidates:
        print(f"\nFetching: {candidate}")
        html = _fetch_best_effort(candidate, client, None)
        if html:
            text_len, anchors = _html_signal(html)
            score = text_len + (anchors * 30)
            print(f"  Text length: {text_len}, Anchors: {anchors}, Score: {score}")
            
            # Check for contact info
            if "Mike" in html:
                print("  ✓ Found: Mike")
            else:
                print("  ✗ Missing: Mike")
                
            if "Lisowick" in html:
                print("  ✓ Found: Lisowick")
            else:
                print("  ✗ Missing: Lisowick")
                
            if "Chief" in html:
                print("  ✓ Found: Chief")
                
            # Show a snippet around "Chief" or "Mike"
            if "Mike" in html:
                idx = html.find("Mike")
                print(f"  Context around Mike: ...{html[max(0,idx-50):idx+100]}...")
            elif "Chief" in html:
                idx = html.find("Chief")
                print(f"  Context around Chief: ...{html[max(0,idx-50):idx+100]}...")
        else:
            print("  Failed to fetch")
