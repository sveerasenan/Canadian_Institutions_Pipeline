import httpx
from bs4 import BeautifulSoup
from config import USER_AGENT
from processing.enrichment import _fetch_best_effort, _extract_emails_from_pages, _extract_facebook, _extract_social_links, _extract_all_contacts

url = "https://nilesfilmmuseum.org/#RecordPlace:record:6703674552483840"
client = httpx.Client(headers={
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-CA,en;q=0.9",
}, follow_redirects=True, timeout=20)

html = _fetch_best_effort(url, client)
client.close()
print("html_none", html is None)
if not html:
    raise SystemExit(0)

text = BeautifulSoup(html, "html.parser").get_text("\n")
print("html_len", len(html))
print("text_len", len(text))
print("emails", _extract_emails_from_pages([html]))
print("facebook", _extract_facebook(html) or _extract_facebook(text))
print("social", _extract_social_links([html]))
print("contacts", _extract_all_contacts(text)[:10])
print("snippet")
print(text[:3500])
