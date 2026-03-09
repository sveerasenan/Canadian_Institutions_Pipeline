"""Check what's available on jhcwc.org website."""

import httpx
from bs4 import BeautifulSoup
import re

# Fetch the website
client = httpx.Client(timeout=20, follow_redirects=True, headers={'User-Agent': 'Mozilla/5.0'})
response = client.get('https://www.jhcwc.org/')

print(f"Status: {response.status_code}")
print(f"URL: {response.url}")
print()

soup = BeautifulSoup(response.text, "html.parser")
text = soup.get_text(separator="\n", strip=True)

# Search for email addresses
email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
emails = re.findall(email_pattern, text, re.IGNORECASE)
print(f"Emails found in text: {emails}")

# Search for emails in HTML
emails_html = re.findall(email_pattern, response.text, re.IGNORECASE)
print(f"Emails found in HTML: {emails_html}")

# Search for phone numbers
phone_pattern = r'\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}'
phones = re.findall(phone_pattern, text)
print(f"Phones found in text: {phones}")

# Check for contact page links
contact_links = []
for a in soup.find_all("a", href=True):
    href = a["href"].lower()
    text_lower = a.get_text(strip=True).lower()
    if "contact" in href or "contact" in text_lower:
        contact_links.append((a.get_text(strip=True), a["href"]))

print(f"\nContact page links: {contact_links}")

# Check for mailto links
mailto_links = []
for a in soup.find_all("a", href=True):
    href = a["href"]
    if href.startswith("mailto:"):
        mailto_links.append(href)

print(f"Mailto links: {mailto_links}")

# Look for specific phone/email patterns in visible text
print("\n--- Searching for contact info in visible text ---")
lines = text.split("\n")
for i, line in enumerate(lines):
    if "@" in line or "204" in line or "phone" in line.lower() or "email" in line.lower():
        print(f"Line {i}: {line[:100]}")

client.close()
