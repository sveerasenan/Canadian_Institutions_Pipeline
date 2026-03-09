import httpx
from config import USER_AGENT
from processing.enrichment import _candidate_website_urls, _fetch_best_effort, _html_signal
from urllib.parse import urlparse

legacy_url = 'https://fortgarryhorse.ca/index.php?option=com_jreviews'

print("Testing legacy Fort Garry URL canonicalization")
print("Input URL:", legacy_url)
print()

parsed = urlparse(legacy_url)
needs_canonicalization = bool(parsed.query or "index.php" in parsed.path.lower())
print(f"needs_canonicalization: {needs_canonicalization}")
print(f"  parsed.query: '{parsed.query}'")
print(f"  parsed.path: '{parsed.path}'")
print()

candidates = _candidate_website_urls(legacy_url)
print(f"Candidate URLs ({len(candidates)}):")
for c in candidates:
    print(f"  - {c}")
print()

headers = {
    'User-Agent': USER_AGENT,
    'Accept': 'text/html,application/xhtml+xml',
    'Accept-Language': 'en-CA,en;q=0.9',
}

with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    best_url = ""
    best_html = None
    best_score = -1
    
    for candidate_url in candidates:
        print(f"Fetching: {candidate_url}")
        html = _fetch_best_effort(candidate_url, client, None)
        if not html:
            print("  Failed to fetch")
            continue
        
        text_len, anchors = _html_signal(html)
        score = text_len + (anchors * 30)
        print(f"  text_len={text_len}, anchors={anchors}, score={score}")
        
        # Check for key contact info
        has_gord = "Gord" in html and "Crossley" in html
        has_38cb = "38cbgrecruiting" in html
        print(f"  Has 'Gord Crossley': {has_gord}")
        print(f"  Has '38cbgrecruiting': {has_38cb}")
        
        if score > best_score:
            best_score = score
            best_url = candidate_url
            best_html = html
            print(f"  *** NEW BEST ***")
        print()
    
    print("="*60)
    print(f"WINNER: {best_url}")
    print(f"Score: {best_score}")
    if best_html:
        has_gord = "Gord" in best_html and "Crossley" in best_html
        has_38cb = "38cbgrecruiting" in best_html
        print(f"Has contact info: Gord={has_gord}, Email={has_38cb}")
