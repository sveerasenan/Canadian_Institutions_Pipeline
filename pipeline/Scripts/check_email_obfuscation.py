"""Check HTML source for email obfuscation."""

import httpx
from bs4 import BeautifulSoup

# Fetch the website
client = httpx.Client(timeout=20, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})
response = client.get('https://www.jhcwc.org/')

# Check for email protection patterns
print("=== Checking for email obfuscation patterns ===\n")

# Pattern 1: [email protected] text
if "[email" in response.text.lower():
    print("Found [email protected] pattern (typical email protection)")
    
    # Find context around it
    lines = response.text.split("\n")
    for i, line in enumerate(lines):
        if "[email" in line.lower():
            print(f"  Line {i}: {line.strip()[:200]}")

# Pattern 2: CloudFlare email protection (data-cfemail)
if "data-cfemail" in response.text:
    print("\nFound CloudFlare email protection (data-cfemail)")
    import re
    cfemail_matches = re.findall(r'data-cfemail="([^"]+)"', response.text)
    print(f"  Encoded emails: {cfemail_matches[:5]}")

# Pattern 3: Check for JavaScript email construction
if "mailto:" in response.text:
    print("\nFound mailto: links")
    soup = BeautifulSoup(response.text, "html.parser")
    for a in soup.find_all("a", href=True):
        if "mailto:" in a["href"]:
            print(f"  {a['href']}")

# Pattern 4: Look for the specific email line
soup = BeautifulSoup(response.text, "html.parser")
text = soup.get_text(separator="\n", strip=True)
lines = text.split("\n")
for i, line in enumerate(lines):
    if "Email:" in line:
        print(f"\n=== Context around 'Email:' label ===")
        for j in range(max(0, i-2), min(len(lines), i+5)):
            print(f"  [{j}] {lines[j]}")

client.close()
