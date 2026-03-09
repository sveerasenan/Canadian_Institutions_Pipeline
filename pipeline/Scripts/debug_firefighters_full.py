import httpx
from config import USER_AGENT
from processing.enrichment import _fetch_best_effort, _find_subpage_url, _CONTACT_HINTS
from bs4 import BeautifulSoup

url = "https://wpgfiremuseum.ca"
headers = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-CA,en;q=0.9",
}

with httpx.Client(headers=headers, follow_redirects=True, timeout=20) as client:
    print("Fetching homepage:", url)
    homepage_html = _fetch_best_effort(url, client, None)
    
    if not homepage_html:
        print("Failed to fetch homepage")
        exit(1)
    
    print(f"Homepage fetched: {len(homepage_html)} bytes\n")
    
    # Check homepage for Mike
    if "Mike" in homepage_html and "Lisowick" in homepage_html:
        print("✓ Homepage contains Mike Lisowick")
    else:
        print("✗ Homepage does NOT contain Mike Lisowick")
    
    # Try to find contact page
    soup = BeautifulSoup(homepage_html, "html.parser")
    contact_url = _find_subpage_url(soup, url, _CONTACT_HINTS, homepage_html)
    
    if contact_url:
        print(f"\nFound contact page: {contact_url}")
        contact_html = _fetch_best_effort(contact_url, client, None)
        
        if contact_html:
            print(f"Contact page fetched: {len(contact_html)} bytes")
            
            if "Mike" in contact_html and "Lisowick" in contact_html:
                print("✓ Contact page contains Mike Lisowick")
                idx = contact_html.find("Mike")
                print(f"  Context: ...{contact_html[max(0,idx-100):idx+150]}...")
            else:
                print("✗ Contact page does NOT contain Mike Lisowick")
    else:
        print("\nNo contact page found")
        
    # Check all links
    print("\n--- All navigation links: ---")
    for a in soup.find_all("a", href=True):
        text = a.get_text(separator=" ", strip=True)
        href = a.get("href", "")
        if text and not href.startswith(("http://", "https://", "mailto:", "tel:")):
            print(f"  {text}: {href}")
