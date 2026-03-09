#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_enrich_single.py – Debug enrichment for a single institution.

Usage:
    python test_enrich_single.py

Runs the full enrichment pipeline against a selected test institution
and prints every intermediate extraction result so you can see exactly what
the crawler finds (or fails to find) at each step.

To change which institution to test, modify the SELECTED_TEST variable:
    SELECTED_TEST = "fort_garry"  # Fort Garry Horse Museum & Archives
    SELECTED_TEST = "niles_film"  # Niles Film Museum
"""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

# Set UTF-8 encoding for Windows console
if sys.platform == 'win32':
    import os
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    else:
        # Fallback for older Python
        import codecs
        sys.stdout = codecs.getwriter('utf-8')(sys.stdout.buffer, 'strict')

# ── Ensure project root is on path ─────────────────────────────────────────
sys.path.insert(0, str(Path(__file__).parent))

import httpx
from bs4 import BeautifulSoup

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("test_enrich_single")

# ── Import the pieces we want to test ──────────────────────────────────────
from models import Institution
from processing.enrichment import (
    _CONTACT_HINTS,
    _ABOUT_HINTS,
    _PHONE_RE,
    _FACEBOOK_RE,
    _RenderedSession,
    _can_fetch,
    _fetch,
    _fetch_best_effort,
    _fetch_rendered,
    _needs_js_render_fallback,
    _html_signal,
    _find_subpage_url,
    _extract_emails,
    _extract_emails_from_pages,
    _extract_phones,
    _extract_facebook,
    _extract_social_links,
    _extract_address,
    _extract_about,
    _extract_keywords,
    _extract_all_contacts,
    _is_generic_email,
    enrich_institution,
)
from config import USER_AGENT

# ── Divider helper ──────────────────────────────────────────────────────────
def _section(title: str) -> None:
    print(f"\n{'─' * 70}")
    print(f"  {title}")
    print(f"{'─' * 70}")


# ── Test datasets ───────────────────────────────────────────────────────────
# Change this to select which institution to test: "fort_garry", "niles_film", "st_james", "hart_cam", "plum_coulee"
SELECTED_TEST = "plum_coulee"

TEST_DATASETS = {
    "fort_garry": {
        "name": "Fort Garry Horse Museum & Archives",
        "category": "Museums",
        "website": "https://fortgarryhorse.ca/wp/",
        "province": "Manitoba",
    },
    "niles_film": {
        "name": "Niles Film Museum",
        "category": "Museums", 
        "website": "https://nilesfilmmuseum.org/",
        "province": "Manitoba",
    },
    "st_james": {
        "name": "Historical Museum of Saint James-Assiniboia",
        "category": "Museums",
        "website": "https://stjamesmuseum.com",
        "province": "Manitoba",
    },
    "hart_cam": {
        "name": "Hart-Cam Museum",
        "category": "Museums",
        "website": "https://hartcammuseum.ca",
        "province": "Manitoba",
    },
    "plum_coulee": {
        "name": "Plum Coulee Prairie View Elevator Museum",
        "category": "Museums",
        "website": "",  # No website - should discover from Travel Manitoba
        "province": "Manitoba",
    },
}

# ── Institution under test ──────────────────────────────────────────────────
test_data = TEST_DATASETS[SELECTED_TEST]
INSTITUTION = Institution(
    museum_name=test_data["name"],
    category=test_data["category"],
    website_url=test_data["website"],
)
PROVINCE = test_data["province"]
USE_RENDERED_DEBUG_FETCH = True

_section("Institution")
print(f"  Name       : {INSTITUTION.museum_name}")
print(f"  Website    : {INSTITUTION.website_url}")
print(f"  Category   : {INSTITUTION.category}")
print(f"  Province   : {PROVINCE}")
print(f"  Fetch mode : {'rendered (Playwright fallback enabled)' if USE_RENDERED_DEBUG_FETCH else 'raw HTTP only'}")


# ── HTTP client ─────────────────────────────────────────────────────────────
headers = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-CA,en;q=0.9",
}
client = httpx.Client(headers=headers, follow_redirects=True, timeout=20)

# ── Playwright rendered session (if enabled) ────────────────────────────────
rendered_session = None
if USE_RENDERED_DEBUG_FETCH:
    rendered_session = _RenderedSession()
    print(f"  Playwright     : {'Available' if rendered_session._available else 'Not Available (will use HTTP only)'}")


def _debug_fetch(url: str) -> str | None:
    """Enhanced debug version that shows HTTP vs Playwright decision."""
    if not USE_RENDERED_DEBUG_FETCH:
        return _fetch(url, client)
    
    # Try HTTP first
    http_html = _fetch(url, client)
    print(f"\n  [Debug] HTTP fetch result:")
    
    if http_html is None:
        print(f"    HTTP returned None - will try Playwright...")
        rendered_html = _fetch_rendered(url, rendered_session)
        if rendered_html:
            text_len, anchor_count = _html_signal(rendered_html)
            print(f"    Playwright SUCCESS: {len(rendered_html):,} bytes, {text_len} chars text, {anchor_count} links")
            print(f"    First 500 chars: {rendered_html[:500]!r}")
        else:
            print(f"    Playwright also returned None")
        return rendered_html
    
    # HTTP succeeded - check if we need JS rendering
    text_len, anchor_count = _html_signal(http_html)
    needs_js = _needs_js_render_fallback(http_html)
    print(f"    HTTP: {len(http_html):,} bytes, {text_len} chars text, {anchor_count} links")
    print(f"    Needs JS rendering? {needs_js} (text<200 or links==0)")
    print(f"    First 500 chars: {http_html[:500]!r}")
    
    if not needs_js:
        return http_html
    
    # Try Playwright for better content
    print(f"    Trying Playwright for JS-rendered content...")
    rendered_html = _fetch_rendered(url, rendered_session)
    if not rendered_html:
        print(f"    Playwright failed - using HTTP version")
        return http_html
    
    rendered_text_len, rendered_anchors = _html_signal(rendered_html)
    print(f"    Playwright: {len(rendered_html):,} bytes, {rendered_text_len} chars text, {rendered_anchors} links")
    print(f"    First 500 chars: {rendered_html[:500]!r}")
    
    # Choose better version
    if (rendered_text_len > text_len + 100) or (rendered_anchors > anchor_count):
        print(f"    Using Playwright version (better content)")
        return rendered_html
    else:
        print(f"    Using HTTP version (Playwright didn't improve)")
        return http_html

# ── Step 1: robots.txt ──────────────────────────────────────────────────────
homepage_url = INSTITUTION.website_url

# If no website URL, skip to Step 6 (enrich_institution will try Travel Manitoba discovery)
if not homepage_url or homepage_url.strip() == "":
    print("\n" + "="*70)
    print("  No website URL provided - skipping Steps 1-5")
    print("  Jumping to Step 6 (Full enrichment with Travel Manitoba discovery)")
    print("="*70 + "\n")
    
    # Skip to Step 6
    _section("Step 6 – Full enrich_institution() result")
    inst = Institution(
        museum_name=INSTITUTION.museum_name,
        category=INSTITUTION.category,
        website_url=INSTITUTION.website_url,
    )
    enrich_institution(inst, client, province=PROVINCE, rendered_session=rendered_session)

    print(f"  contact_first_name : {inst.contact_first_name!r}")
    print(f"  contact_last_name  : {inst.contact_last_name!r}")
    print(f"  designation        : {inst.designation!r}")
    print(f"  direct_email       : {inst.direct_email!r}")
    print(f"  phone_number       : {inst.phone_number!r}")
    print(f"  phone_extension    : {inst.phone_extension!r}")
    print(f"  facebook_url       : {inst.facebook_url!r}")
    print(f"  status             : {inst.status!r}")
    print(f"  comments           : {inst.comments!r}")
    print(f"  website_url (after): {inst.website_url!r}")
    print()
    print("  ── website_text sent to LLM ──")
    print(inst.website_text)

    if rendered_session:
        rendered_session.close()
    client.close()
    print(f"\n{'═' * 70}")
    print("  Test complete.")
    print(f"{'═' * 70}\n")
    sys.exit(0)

_section("Step 1 – robots.txt check")
allowed = _can_fetch(homepage_url)
print(f"  can_fetch({homepage_url!r}) = {allowed}")


# ── Step 2: Fetch homepage ──────────────────────────────────────────────────
_section("Step 2 – Fetch homepage")
homepage_html = _debug_fetch(homepage_url)
if homepage_html is None:
    print("  FAILED – homepage returned None. Cannot continue.")
    sys.exit(1)
print(f"  OK – {len(homepage_html):,} bytes received")

# Analyze HTML content
text_len, anchor_count = _html_signal(homepage_html)
soup_home = BeautifulSoup(homepage_html, "html.parser")
plain_text = soup_home.get_text(separator="\n", strip=True)
print(f"  Content analysis: {text_len} chars visible text, {anchor_count} links")
print(f"  First 1000 chars of visible text:")
print(f"    {plain_text[:1000]}")

# Check for Facebook in homepage raw HTML (not just <a> href)
fb_in_html = _FACEBOOK_RE.findall(homepage_html)
print(f"  Facebook URLs in raw homepage HTML : {fb_in_html}")


# ── Step 3: Subpage discovery ───────────────────────────────────────────────
_section("Step 3 – Subpage discovery")

contact_url = _find_subpage_url(soup_home, homepage_url, _CONTACT_HINTS, homepage_html)
about_url   = _find_subpage_url(soup_home, homepage_url, _ABOUT_HINTS, homepage_html)
print(f"  Contact page hint matches : {_CONTACT_HINTS}")
print(f"  → contact_url             : {contact_url}")
print(f"  About page hint matches   : {_ABOUT_HINTS}")
print(f"  → about_url               : {about_url}")

# Show ALL links found on homepage for manual inspection
print("\n  All <a href> links on homepage:")
for a in soup_home.find_all("a", href=True):
    href = a["href"]
    text = a.get_text(strip=True)[:60]
    print(f"    [{text}]  →  {href}")


# ── Step 4: Fetch contact/about pages ──────────────────────────────────────
pages_html: list[str] = [homepage_html]
page_urls: list[str]  = [homepage_url]

if contact_url:
    _section(f"Step 4a – Fetch contact page: {contact_url}")
    html = _debug_fetch(contact_url)
    if html:
        print(f"  OK – {len(html):,} bytes")
        pages_html.append(html)
        page_urls.append(contact_url)

        # Show raw plain-text of contact page
        contact_text = BeautifulSoup(html, "html.parser").get_text(separator="\n")
        print("\n  ── Plain text of contact page (first 2000 chars) ──")
        print(contact_text[:2000])

        # Phone regex test directly on contact page text
        print("\n  ── Phone regex matches on contact page ──")
        for m in _PHONE_RE.finditer(contact_text):
            print(f"    match={m.group(0)!r}  num={m.group(2)!r}  ext={m.group(3)!r}")

        # Facebook search in contact page HTML
        fb_contact = _FACEBOOK_RE.findall(html)
        print(f"\n  Facebook URLs in raw contact page HTML: {fb_contact}")

        # All <a> hrefs on contact page
        soup_c = BeautifulSoup(html, "html.parser")
        print("\n  All <a href> links on contact page:")
        for a in soup_c.find_all("a", href=True):
            href = a["href"]
            text = a.get_text(strip=True)[:60]
            print(f"    [{text}]  →  {href}")
    else:
        print("  FAILED – contact page returned None")
else:
    print("  Step 4a – No contact page URL found (hint scan missed it)")

if about_url and about_url != contact_url:
    _section(f"Step 4b – Fetch about page: {about_url}")
    html = _debug_fetch(about_url)
    if html:
        print(f"  OK – {len(html):,} bytes")
        pages_html.append(html)
        page_urls.append(about_url)
    else:
        print("  FAILED – about page returned None")


# ── Step 5: Aggregated extraction ──────────────────────────────────────────
_section("Step 5 – Combined text extraction")
combined_text = "\n".join(
    BeautifulSoup(h, "html.parser").get_text(separator="\n")
    for h in pages_html
)
print(f"  Combined plain-text length: {len(combined_text):,} chars")

_section("Step 5a – Email extraction")
emails = _extract_emails_from_pages(pages_html)   # includes mailto: hrefs
print(f"  All emails found     : {emails}")
generic  = [e for e in emails if _is_generic_email(e)]
personal = [e for e in emails if not _is_generic_email(e)]
print(f"  Generic emails       : {generic}")
print(f"  Personal emails      : {personal}")

_section("Step 5b – Phone extraction")
phones = _extract_phones(combined_text)
print(f"  Phones found         : {phones}")

# Also run raw regex against combined text to expose any near-misses
print("\n  Raw _PHONE_RE matches across combined text:")
for m in _PHONE_RE.finditer(combined_text):
    print(f"    match={m.group(0)!r}  num={m.group(2)!r}  ext={m.group(3)!r}")

_section("Step 5c – Contact person extraction")
contacts = _extract_all_contacts(combined_text)
print(f"  Contacts found: {contacts}")

# Show lines that contain any designation keyword so we can see what's present
print("\n  Lines containing designation keywords:")
from processing.enrichment import _DESIGNATION_KEYWORDS
desig_set = {d.lower() for d in _DESIGNATION_KEYWORDS}
for i, line in enumerate(combined_text.splitlines()):
    low = line.lower()
    if any(d in low for d in desig_set):
        print(f"    L{i:04d}: {line.strip()!r}")

# Show adjacent-pair candidates that contain designation keywords
print("\n  Adjacent-line pairs containing designation keywords:")
raw_lines = [l.strip() for l in combined_text.splitlines()]
for i in range(len(raw_lines) - 1):
    combined_pair = raw_lines[i] + " " + raw_lines[i + 1]
    low = combined_pair.lower()
    if any(d in low for d in desig_set):
        print(f"    pair {i},{i+1}: {combined_pair!r}")

_section("Step 5d – Facebook / social extraction")
social = _extract_social_links(pages_html)
print(f"  _extract_social_links result : {social}")
fb_text = _extract_facebook(combined_text)
print(f"  _extract_facebook (text)     : {fb_text!r}")

_section("Step 5e – Address extraction")
addr = _extract_address(combined_text)
print(f"  Address: {addr!r}")

_section("Step 5f – About/keywords extraction")
about = _extract_about(pages_html)
print(f"  About: {about[:200]!r}")
kw = _extract_keywords(pages_html, INSTITUTION.museum_name, INSTITUTION.category)
print(f"  Keywords: {kw!r}")


# ── Step 6: Full enrich_institution ────────────────────────────────────────
_section("Step 6 – Full enrich_institution() result")
inst = Institution(
    museum_name=INSTITUTION.museum_name,
    category=INSTITUTION.category,
    website_url=INSTITUTION.website_url,
)
enrich_institution(inst, client, province=PROVINCE, rendered_session=rendered_session)

print(f"  contact_first_name : {inst.contact_first_name!r}")
print(f"  contact_last_name  : {inst.contact_last_name!r}")
print(f"  designation        : {inst.designation!r}")
print(f"  direct_email       : {inst.direct_email!r}")
print(f"  phone_number       : {inst.phone_number!r}")
print(f"  phone_extension    : {inst.phone_extension!r}")
print(f"  facebook_url       : {inst.facebook_url!r}")
print(f"  status             : {inst.status!r}")
print(f"  comments           : {inst.comments!r}")
print()
print("  ── website_text sent to LLM ──")
print(inst.website_text)

if rendered_session:
    rendered_session.close()
client.close()
print(f"\n{'═' * 70}")
print("  Test complete.")
print(f"{'═' * 70}\n")
