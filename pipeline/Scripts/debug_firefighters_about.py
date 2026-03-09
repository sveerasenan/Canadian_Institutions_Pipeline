import httpx
from config import USER_AGENT
from processing.enrichment import _fetch_best_effort, _find_subpage_url, _ABOUT_HINTS, _extract_all_contacts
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
    
    # Try to find about page
    soup = BeautifulSoup(homepage_html, "html.parser")
    about_url = _find_subpage_url(soup, url, _ABOUT_HINTS, homepage_html)
    
    if about_url:
        print(f"Found about page: {about_url}")
        about_html = _fetch_best_effort(about_url, client, None)
        
        if about_html:
            print(f"About page fetched: {len(about_html)} bytes\n")
            
            # Check for Mike Lisowick
            if "Mike" in about_html and "Lisowick" in about_html:
                print("✓ About page contains Mike Lisowick")
                idx = about_html.find("Mike")
                print(f"\nContext around Mike:")
                print(about_html[max(0,idx-150):idx+200])
                print("\n" + "="*60)
                
                # Try extracting contacts
                text = BeautifulSoup(about_html, "html.parser").get_text(separator="\n")
                contacts = _extract_all_contacts(text)
                print(f"\nExtracted {len(contacts)} contacts:")
                for first, last, desig in contacts:
                    print(f"  - {first} {last}, {desig}")
                    
            else:
                print("✗ About page does NOT contain Mike Lisowick")
    else:
        print("No about page found")
        print("\nChecking _ABOUT_HINTS:", _ABOUT_HINTS)
        print("\nAll navigation links:")
        for a in soup.find_all("a", href=True):
            text = a.get_text(separator=" ", strip=True)
            href = a.get("href", "")
            if text:
                print(f"  {text}: {href}")
