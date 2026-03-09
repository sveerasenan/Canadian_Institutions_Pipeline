"""Test if jhcwc.org homepage can be fetched and has email."""

from processing.enrichment import _can_fetch, _fetch_best_effort, _extract_emails_from_pages
import httpx

client = httpx.Client(timeout=20, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})

url = 'https://www.jhcwc.org/'

print(f"Testing: {url}\n")

# Check robots.txt
can_fetch = _can_fetch(url)
print(f"Can fetch (robots.txt): {can_fetch}")

# Try to fetch
html = _fetch_best_effort(url, client, None)
print(f"HTML fetched: {html is not None}")
if html:
    print(f"HTML length: {len(html)} chars")
    print(f"Has data-cfemail: {'data-cfemail' in html}")
    
    # Test email extraction
    emails = _extract_emails_from_pages([html])
    print(f"\nEmails extracted: {emails}")
else:
    print("Failed to fetch HTML")

client.close()
